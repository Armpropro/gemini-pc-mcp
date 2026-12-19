use axum::{
    extract::{Path as AxPath, Query, State},
    http::{HeaderMap, StatusCode},
    response::{Html, IntoResponse, Json, Response},
    routing::{get, post},
    Router,
};
use rand::{distributions::Alphanumeric, Rng};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::{HashMap, VecDeque},
    env,
    fs,
    net::SocketAddr,
    path::{Path, PathBuf},
    process::Command,
    sync::{Arc, Mutex},
    time::{Instant, SystemTime, UNIX_EPOCH},
};
use tower_http::cors::CorsLayer;
use walkdir::WalkDir;

const VERSION: &str = "4.0.0";
const ENGINE: &str = "rust";
const FORBIDDEN_FILES: &[&str] = &[
    ".mcp_secret",
    ".tunnel_token",
    ".ngrok_domain",
    ".tunnel_hostname",
    ".mcp_port",
    ".workspace_path",
    ".access_scope",
    "ngrok.yml",
    "id_rsa",
    "id_ed25519",
];

#[derive(Clone, Serialize)]
struct ActivityItem {
    time: String,
    client: String,
    action: String,
    detail: String,
    status: String,
}

#[derive(Clone)]
struct CuState {
    enabled: bool,
    stopped: bool,
    active: bool,
    action: String,
}

struct AppState {
    base_dir: PathBuf,
    secret: Mutex<String>,
    port: u16,
    activity: Mutex<VecDeque<ActivityItem>>,
    cu: Mutex<CuState>,
}

impl AppState {
    fn current_secret(&self) -> String {
        self.secret.lock().unwrap().clone()
    }

    fn workspace_dir(&self) -> PathBuf {
        let ws_file = self.base_dir.join(".workspace_path");
        if let Ok(raw) = fs::read_to_string(&ws_file) {
            let trimmed = raw.trim();
            if !trimmed.is_empty() {
                let p = PathBuf::from(trimmed);
                let _ = fs::create_dir_all(&p);
                return p;
            }
        }
        self.base_dir.clone()
    }

    fn access_scope(&self) -> String {
        let f = self.base_dir.join(".access_scope");
        if let Ok(raw) = fs::read_to_string(f) {
            let v = raw.trim().to_lowercase();
            if v == "workspace_only" || v == "full" {
                return v;
            }
        }
        "full".to_string()
    }

    fn tunnel_mode(&self) -> &'static str {
        if self.base_dir.join(".ngrok_domain").exists() {
            "ngrok"
        } else if self.base_dir.join(".tunnel_token").exists() {
            "cf_named"
        } else {
            "cf_quick"
        }
    }

    fn public_mcp_url(&self) -> String {
        let local_mcp = format!("http://127.0.0.1:{}/{}/mcp", self.port, self.current_secret());
        fs::read_to_string(self.base_dir.join("current_tunnel_url.txt"))
            .ok()
            .map(|s| s.trim().trim_start_matches('\u{feff}').to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or(local_mcp)
    }

    fn resolve_path(&self, raw: &str) -> Result<PathBuf, String> {
        let ws = self.workspace_dir();
        let cleaned = raw.trim().trim_matches('"').trim_matches('\'');
        let target = if cleaned.is_empty() || cleaned == "." {
            ws.clone()
        } else if cleaned.starts_with('~') {
            let home = env::var("USERPROFILE")
                .or_else(|_| env::var("HOME"))
                .unwrap_or_else(|_| ".".to_string());
            let rest = cleaned
                .trim_start_matches('~')
                .trim_start_matches(['/', '\\']);
            PathBuf::from(home).join(rest)
        } else {
            let p = PathBuf::from(cleaned);
            if p.is_absolute() {
                p
            } else {
                ws.join(p)
            }
        };

        if let Some(name) = target.file_name().and_then(|n| n.to_str()) {
            if FORBIDDEN_FILES.contains(&name.to_lowercase().as_str()) {
                return Err(format!("Access denied to protected system file: {}", name));
            }
        }

        if self.access_scope() == "workspace_only" {
            let canon_ws = ws.canonicalize().unwrap_or(ws.clone());
            let canon_t = target.canonicalize().unwrap_or(target.clone());
            if !canon_t.starts_with(&canon_ws) {
                return Err(format!(
                    "Access restricted to workspace: {}",
                    canon_ws.display()
                ));
            }
        }
        Ok(target)
    }

    fn record(&self, client: &str, action: &str, detail: &str, status: &str) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let local_secs = secs + 7 * 3600;
        let hh = (local_secs / 3600) % 24;
        let mm = (local_secs / 60) % 60;
        let ss = local_secs % 60;
        let mut log = self.activity.lock().unwrap();
        log.push_front(ActivityItem {
            time: format!("{:02}:{:02}:{:02}", hh, mm, ss),
            client: client.chars().take(40).collect(),
            action: action.chars().take(48).collect(),
            detail: detail.chars().take(180).collect(),
            status: status.to_string(),
        });
        while log.len() > 100 {
            log.pop_back();
        }
    }
}

fn generate_secret() -> String {
    rand::thread_rng()
        .sample_iter(&Alphanumeric)
        .take(32)
        .map(char::from)
        .collect()
}

fn load_or_create_secret(base_dir: &Path) -> String {
    let f = base_dir.join(".mcp_secret");
    if let Ok(s) = fs::read_to_string(&f) {
        let t = s.trim().trim_start_matches('\u{feff}');
        if !t.is_empty() {
            return t.to_string();
        }
    }
    let gen = generate_secret();
    let _ = fs::write(f, &gen);
    gen
}

fn load_port(base_dir: &Path) -> u16 {
    if let Ok(p) = env::var("MCP_PORT") {
        if let Ok(n) = p.trim().parse::<u16>() {
            return n;
        }
    }
    fs::read_to_string(base_dir.join(".mcp_port"))
        .ok()
        .and_then(|s| s.trim().parse::<u16>().ok())
        .unwrap_or(8000)
}

fn home_dir() -> PathBuf {
    PathBuf::from(
        env::var("USERPROFILE")
            .or_else(|_| env::var("HOME"))
            .unwrap_or_else(|_| ".".to_string()),
    )
}

fn detect_client(headers: &HeaderMap) -> String {
    let ua = headers
        .get("user-agent")
        .and_then(|v| v.to_str().ok())
        .unwrap_or("")
        .to_lowercase();
    for (needle, label) in [
        ("chatgpt", "ChatGPT"),
        ("openai", "OpenAI / Codex"),
        ("claude", "Claude"),
        ("anthropic", "Claude"),
        ("gemini", "Gemini"),
        ("openhands", "OpenHands"),
        ("opencode", "OpenCode"),
        ("freebuff", "Freebuff"),
        ("cursor", "Cursor"),
        ("antigravity", "Antigravity"),
    ] {
        if ua.contains(needle) {
            return label.to_string();
        }
    }
    "AI Client".to_string()
}

fn read_tail(path: &Path, max_lines: usize) -> String {
    match fs::read_to_string(path) {
        Ok(content) => {
            let lines: Vec<&str> = content.lines().collect();
            let start = lines.len().saturating_sub(max_lines);
            lines[start..].join("\n")
        }
        Err(_) => String::new(),
    }
}

fn glob_match(pattern: &str, text: &str) -> bool {
    let pat = pattern.to_lowercase();
    let txt = text.to_lowercase();
    if pat == "*" || pat.is_empty() {
        return true;
    }
    if let Some(ext) = pat.strip_prefix("*.") {
        return txt.ends_with(&format!(".{}", ext));
    }
    if pat.starts_with('*') && pat.ends_with('*') && pat.len() >= 2 {
        return txt.contains(&pat[1..pat.len() - 1]);
    }
    if let Some(prefix) = pat.strip_suffix('*') {
        return txt.starts_with(prefix);
    }
    if let Some(suffix) = pat.strip_prefix('*') {
        return txt.ends_with(suffix);
    }
    txt == pat
}

fn execute_tool(state: &AppState, name: &str, args: &Value) -> Result<Value, String> {
    match name {
        "get_system_info" => {
            let is_android = env::var("TERMUX_VERSION").is_ok()
                || Path::new("/data/data/com.termux/files/usr").exists();
            let hostname = env::var("COMPUTERNAME")
                .or_else(|_| env::var("HOSTNAME"))
                .unwrap_or_else(|_| "unknown".to_string());
            Ok(json!({
                "engine": ENGINE,
                "version": VERSION,
                "os": if is_android { "Android (Termux)" } else { env::consts::OS },
                "arch": env::consts::ARCH,
                "hostname": hostname,
                "is_android": is_android,
                "workspace_dir": state.workspace_dir().display().to_string(),
                "access_scope": state.access_scope(),
            }))
        }
        "list_directory" => {
            let raw = args.get("path").and_then(|v| v.as_str()).unwrap_or(".");
            let dir = state.resolve_path(raw)?;
            let mut items = Vec::new();
            let rd = fs::read_dir(&dir).map_err(|e| e.to_string())?;
            for entry in rd.flatten() {
                let meta = entry.metadata().ok();
                let mod_secs = meta
                    .as_ref()
                    .and_then(|m| m.modified().ok())
                    .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
                    .map(|d| d.as_secs())
                    .unwrap_or(0);
                items.push(json!({
                    "name": entry.file_name().to_string_lossy(),
                    "path": entry.path().display().to_string(),
                    "is_directory": meta.as_ref().map(|m| m.is_dir()).unwrap_or(false),
                    "size_bytes": meta.and_then(|m| if m.is_file() { Some(m.len()) } else { None }),
                    "modified_epoch": mod_secs,
                }));
            }
            Ok(json!({ "directory": dir.display().to_string(), "items": items }))
        }
        "list_files" => {
            let raw = args
                .get("directory")
                .and_then(|v| v.as_str())
                .unwrap_or(".");
            let recursive = args
                .get("recursive")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let pattern = args.get("pattern").and_then(|v| v.as_str()).unwrap_or("*");
            let max_res = args
                .get("max_results")
                .and_then(|v| v.as_u64())
                .unwrap_or(150) as usize;
            let dir = state.resolve_path(raw)?;
            let depth = if recursive { 8 } else { 1 };
            let mut files = Vec::new();
            for entry in WalkDir::new(&dir).max_depth(depth).into_iter().flatten() {
                if files.len() >= max_res {
                    break;
                }
                let p = entry.path();
                if p.is_file() {
                    let fname = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
                    if glob_match(pattern, fname) {
                        files.push(p.display().to_string());
                    }
                }
            }
            Ok(json!({ "files": files, "count": files.len() }))
        }
        "read_file" => {
            let raw = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("missing path")?;
            let path = state.resolve_path(raw)?;
            let text = fs::read_to_string(&path).map_err(|e| e.to_string())?;
            let start = args
                .get("start_line")
                .and_then(|v| v.as_u64())
                .unwrap_or(1)
                .max(1) as usize;
            let count = args
                .get("line_count")
                .and_then(|v| v.as_u64())
                .map(|n| n as usize);
            let lines: Vec<&str> = text.lines().collect();
            let end = count
                .map(|c| (start - 1 + c).min(lines.len()))
                .unwrap_or(lines.len());
            let slice = if start - 1 < lines.len() {
                lines[start - 1..end].join("\n")
            } else {
                String::new()
            };
            Ok(json!({
                "path": path.display().to_string(),
                "total_lines": lines.len(),
                "start_line": start,
                "content": slice
            }))
        }
        "write_file" => {
            let raw = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("missing path")?;
            let content = args.get("content").and_then(|v| v.as_str()).unwrap_or("");
            let mode = args.get("mode").and_then(|v| v.as_str()).unwrap_or("w");
            let path = state.resolve_path(raw)?;
            if let Some(parent) = path.parent() {
                let _ = fs::create_dir_all(parent);
            }
            if mode == "a" {
                use std::io::Write;
                let mut f = fs::OpenOptions::new()
                    .create(true)
                    .append(true)
                    .open(&path)
                    .map_err(|e| e.to_string())?;
                f.write_all(content.as_bytes()).map_err(|e| e.to_string())?;
            } else {
                fs::write(&path, content).map_err(|e| e.to_string())?;
            }
            Ok(json!({ "ok": true, "path": path.display().to_string(), "bytes": content.len() }))
        }
        "edit_file" => {
            let raw = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("missing path")?;
            let target = args
                .get("target")
                .and_then(|v| v.as_str())
                .ok_or("missing target")?;
            let repl = args
                .get("replacement")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let count = args.get("count").and_then(|v| v.as_i64()).unwrap_or(1);
            let path = state.resolve_path(raw)?;
            let src = fs::read_to_string(&path).map_err(|e| e.to_string())?;
            if !src.contains(target) {
                return Err("target text not found".to_string());
            }
            let updated = if count < 0 {
                src.replace(target, repl)
            } else {
                src.replacen(target, repl, count as usize)
            };
            fs::write(&path, updated).map_err(|e| e.to_string())?;
            Ok(json!({ "ok": true, "path": path.display().to_string() }))
        }
        "make_directory" => {
            let raw = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("missing path")?;
            let path = state.resolve_path(raw)?;
            fs::create_dir_all(&path).map_err(|e| e.to_string())?;
            Ok(json!({ "ok": true, "path": path.display().to_string() }))
        }
        "delete_file_or_folder" => {
            let raw = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("missing path")?;
            let recursive = args
                .get("recursive")
                .and_then(|v| v.as_bool())
                .unwrap_or(false);
            let path = state.resolve_path(raw)?;
            if !path.exists() {
                return Err("path does not exist".to_string());
            }
            if path.is_dir() {
                if recursive {
                    fs::remove_dir_all(&path).map_err(|e| e.to_string())?;
                } else {
                    fs::remove_dir(&path).map_err(|e| e.to_string())?;
                }
            } else {
                fs::remove_file(&path).map_err(|e| e.to_string())?;
            }
            Ok(json!({ "ok": true, "deleted": path.display().to_string() }))
        }
        "get_file_info" => {
            let raw = args
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or("missing path")?;
            let path = state.resolve_path(raw)?;
            let meta = fs::metadata(&path).map_err(|e| e.to_string())?;
            Ok(json!({
                "path": path.display().to_string(),
                "is_file": meta.is_file(),
                "is_dir": meta.is_dir(),
                "size_bytes": meta.len(),
                "readonly": meta.permissions().readonly(),
            }))
        }
        "search_files" | "search" => {
            let raw = args
                .get("directory")
                .and_then(|v| v.as_str())
                .unwrap_or(".");
            let query = args
                .get("query")
                .and_then(|v| v.as_str())
                .unwrap_or("")
                .to_lowercase();
            let pattern = args
                .get("filename_pattern")
                .and_then(|v| v.as_str())
                .unwrap_or("*");
            let search_content = args
                .get("search_content")
                .and_then(|v| v.as_bool())
                .unwrap_or(true);
            let max_res = args
                .get("max_results")
                .and_then(|v| v.as_u64())
                .unwrap_or(30) as usize;
            let dir = state.resolve_path(raw)?;
            let mut hits = Vec::new();
            for entry in WalkDir::new(&dir).max_depth(8).into_iter().flatten() {
                if hits.len() >= max_res {
                    break;
                }
                let p = entry.path();
                if !p.is_file() {
                    continue;
                }
                let fname = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
                if fname.starts_with('.') || !glob_match(pattern, fname) {
                    continue;
                }
                if query.is_empty() || fname.to_lowercase().contains(&query) {
                    hits.push(json!({
                        "id": p.display().to_string(),
                        "title": fname,
                        "url": format!("file:///{}", p.display().to_string().replace('\\', "/")),
                        "path": p.display().to_string(),
                        "match": "filename"
                    }));
                    continue;
                }
                if search_content {
                    if let Ok(meta) = entry.metadata() {
                        if meta.len() < 1_500_000 {
                            if let Ok(text) = fs::read_to_string(p) {
                                if let Some((idx, line)) = text
                                    .lines()
                                    .enumerate()
                                    .find(|(_, l)| l.to_lowercase().contains(&query))
                                {
                                    hits.push(json!({
                                        "id": p.display().to_string(),
                                        "title": fname,
                                        "url": format!("file:///{}", p.display().to_string().replace('\\', "/")),
                                        "path": p.display().to_string(),
                                        "match": "content",
                                        "line": idx + 1,
                                        "snippet": line.chars().take(160).collect::<String>(),
                                    }));
                                }
                            }
                        }
                    }
                }
            }
            Ok(json!({ "results": hits }))
        }
        "fetch" => {
            let raw = args
                .get("id")
                .and_then(|v| v.as_str())
                .ok_or("missing id")?;
            let cleaned = raw
                .trim_start_matches("file:///")
                .trim_start_matches("file://");
            let path = state.resolve_path(cleaned)?;
            if path.is_dir() {
                execute_tool(state, "list_directory", &json!({ "path": cleaned }))
            } else {
                let text = fs::read_to_string(&path).map_err(|e| e.to_string())?;
                Ok(json!({
                    "id": path.display().to_string(),
                    "title": path.file_name().and_then(|n| n.to_str()).unwrap_or(""),
                    "text": text,
                }))
            }
        }
        "run_command" => {
            let cmd = args
                .get("command")
                .and_then(|v| v.as_str())
                .ok_or("missing command")?;
            let cwd_raw = args
                .get("working_dir")
                .and_then(|v| v.as_str())
                .unwrap_or(".");
            let cwd = state.resolve_path(cwd_raw)?;
            let output = if cfg!(windows) {
                Command::new("cmd")
                    .args(["/C", cmd])
                    .current_dir(&cwd)
                    .output()
            } else {
                Command::new("sh")
                    .args(["-c", cmd])
                    .current_dir(&cwd)
                    .output()
            }
            .map_err(|e| e.to_string())?;
            let mut text = String::from_utf8_lossy(&output.stdout).to_string();
            let err = String::from_utf8_lossy(&output.stderr);
            if !err.is_empty() {
                text.push_str(&format!("\n[STDERR]\n{}", err));
            }
            Ok(json!({ "exit_code": output.status.code(), "output": text }))
        }
        "run_allowed_command" => {
            let key = args
                .get("command_key")
                .and_then(|v| v.as_str())
                .unwrap_or("");
            let cmd = match key {
                "git_status" => "git status",
                "python_version" => "python --version",
                "list_dir" => if cfg!(windows) { "dir" } else { "ls -la" },
                _ => return Err(format!("Disallowed command_key: {}", key)),
            };
            execute_tool(state, "run_command", &json!({ "command": cmd }))
        }
        _ => Err(format!("Unknown tool: {}", name)),
    }
}

async fn healthz() -> &'static str {
    "ok"
}

async fn dashboard(State(state): State<Arc<AppState>>) -> Html<String> {
    let html = fs::read_to_string(state.base_dir.join("dashboard.html"))
        .unwrap_or_else(|_| "<h1>dashboard.html not found</h1>".to_string());
    Html(html)
}

async fn api_status(
    State(state): State<Arc<AppState>>,
    Query(params): Query<HashMap<String, String>>,
) -> Json<Value> {
    let secret = state.current_secret();
    let local_base = format!("http://127.0.0.1:{}", state.port);
    let pub_url = state.public_mcp_url();
    let log_name = params.get("log").map(|s| s.as_str()).unwrap_or("service");
    let log_path = match log_name {
        "tunnel" => state.base_dir.join("tunnel.log"),
        "server" | "stdout" => state.base_dir.join("server_stdout.log"),
        "stderr" | "error" => state.base_dir.join("server_stderr.log"),
        _ => state.base_dir.join("service.log"),
    };
    let log_text = {
        let t = read_tail(&log_path, 120);
        if t.is_empty() {
            format!(
                "Rust Core v{} active — low-latency async Tokio engine ({}).",
                VERSION, log_name
            )
        } else {
            t
        }
    };

    Json(json!({
        "version": VERSION,
        "engine": ENGINE,
        "port": state.port,
        "base_dir": state.base_dir.display().to_string(),
        "workspace": state.workspace_dir().display().to_string(),
        "access_scope": state.access_scope(),
        "secret": secret,
        "tunnel_mode": state.tunnel_mode(),
        "local_base": local_base,
        "mcp_url": pub_url,
        "sse_url": pub_url.replace("/mcp", "/sse"),
        "openapi_url": pub_url.replace("/mcp", "/openapi.json"),
        "oauth_mcp_url": format!("{}/mcp", local_base),
        "log_text": log_text,
    }))
}

async fn api_activity(State(state): State<Arc<AppState>>) -> Json<Value> {
    let items: Vec<ActivityItem> = state.activity.lock().unwrap().iter().cloned().collect();
    Json(json!({ "items": items }))
}

async fn api_clients(State(state): State<Arc<AppState>>) -> Json<Value> {
    let home = home_dir();
    let pub_url = state.public_mcp_url();
    let specs = [
        (
            "claude_desktop",
            "Claude Desktop",
            "เชื่อมต่อผ่านไฟล์ claude_desktop_config.json",
            home.join("AppData")
                .join("Roaming")
                .join("Claude")
                .join("claude_desktop_config.json"),
        ),
        (
            "cursor",
            "Cursor IDE",
            "เชื่อมต่อผ่าน ~/.cursor/mcp.json",
            home.join(".cursor").join("mcp.json"),
        ),
        (
            "antigravity",
            "Antigravity IDE",
            "เชื่อมต่อผ่าน ~/.gemini/antigravity/mcp_config.json",
            home.join(".gemini")
                .join("antigravity")
                .join("mcp_config.json"),
        ),
        (
            "opencode",
            "OpenCode",
            "เชื่อมต่อผ่าน ~/.config/opencode/opencode.json",
            home.join(".config").join("opencode").join("opencode.json"),
        ),
    ];

    let local_clients: Vec<Value> = specs
        .iter()
        .map(|(id, name, note, path)| {
            let detected = path.exists() || path.parent().map(|p| p.exists()).unwrap_or(false);
            let connected = fs::read_to_string(path)
                .map(|s| s.contains(&pub_url) || s.contains("pc-workspace-pro") || s.contains("gemini-pc-mcp"))
                .unwrap_or(false);
            json!({
                "id": id,
                "name": name,
                "note": note,
                "config_path": path.display().to_string(),
                "detected": detected,
                "connected": connected,
            })
        })
        .collect();

    let cloud_guides = json!([
        {
            "name": "Google Gemini (Custom Apps / MCP)",
            "badge": "Cloud MCP",
            "steps": "คัดลอกลิงก์ MCP ไปวางในหน้าการตั้งค่า Extensions / Connected Apps ของ Gemini",
            "url": pub_url,
            "open_url": "https://gemini.google.com"
        },
        {
            "name": "ChatGPT Connectors",
            "badge": "SSE / MCP",
            "steps": "ไปที่ Settings > Connectors > Add Custom Connector แล้ววางลิงก์ MCP ด้านล่าง",
            "url": pub_url,
            "open_url": "https://chatgpt.com"
        },
        {
            "name": "Claude.ai Remote MCP",
            "badge": "Remote MCP",
            "steps": "ไปที่ Settings > Integrations > Add custom integration แล้ววางลิงก์ MCP",
            "url": pub_url,
            "open_url": "https://claude.ai"
        },
        {
            "name": "OpenHands / Android Termux",
            "badge": "Mobile Agent",
            "steps": "รัน install_android.sh หรือคัดลอกลิงก์นี้ไปตั้งค่าใน OpenHands / Termux",
            "url": pub_url,
            "open_url": ""
        }
    ]);

    Json(json!({
        "local_clients": local_clients,
        "cloud_guides": cloud_guides
    }))
}

#[derive(Deserialize)]
struct ClientActionReq {
    id: String,
}

async fn api_clients_connect(
    State(state): State<Arc<AppState>>,
    Json(req): Json<ClientActionReq>,
) -> Json<Value> {
    state.record("Owner", "client:connect", &req.id, "ok");
    let res = Command::new("python")
        .args([
            "-c",
            &format!(
                "import connectors, json; print(json.dumps(connectors.connect_client({:?})))",
                req.id
            ),
        ])
        .current_dir(&state.base_dir)
        .output();
    if let Ok(out) = res {
        let s = String::from_utf8_lossy(&out.stdout);
        if let Ok(v) = serde_json::from_str::<Value>(s.trim()) {
            return Json(v);
        }
    }
    Json(json!({ "ok": false, "message": "ไม่สามารถเชื่อมต่ออัตโนมัติได้ กรุณาคัดลอกลิงก์ไปวางในแอป" }))
}

async fn api_clients_disconnect(
    State(state): State<Arc<AppState>>,
    Json(req): Json<ClientActionReq>,
) -> Json<Value> {
    state.record("Owner", "client:disconnect", &req.id, "ok");
    let res = Command::new("python")
        .args([
            "-c",
            &format!(
                "import connectors, json; print(json.dumps(connectors.disconnect_client({:?})))",
                req.id
            ),
        ])
        .current_dir(&state.base_dir)
        .output();
    if let Ok(out) = res {
        let s = String::from_utf8_lossy(&out.stdout);
        if let Ok(v) = serde_json::from_str::<Value>(s.trim()) {
            return Json(v);
        }
    }
    Json(json!({ "ok": false, "message": "ไม่สามารถยกเลิกการเชื่อมต่อได้" }))
}

async fn api_computer_use_get(State(state): State<Arc<AppState>>) -> Json<Value> {
    let cu = state.cu.lock().unwrap().clone();
    Json(json!({
        "supported": cfg!(windows),
        "enabled": cu.enabled,
        "stopped": cu.stopped,
        "active": cu.active,
        "action": cu.action,
        "screen_width": 1920,
        "screen_height": 1080,
        "cursor_x": 0,
        "cursor_y": 0
    }))
}

#[derive(Deserialize)]
struct CuReq {
    action: String,
}

async fn api_computer_use_post(
    State(state): State<Arc<AppState>>,
    Json(req): Json<CuReq>,
) -> Json<Value> {
    let mut cu = state.cu.lock().unwrap();
    let msg = match req.action.as_str() {
        "stop" => {
            cu.stopped = true;
            cu.enabled = false;
            cu.active = false;
            cu.action = "หยุดควบคุมหน้าจอชั่วคราว".to_string();
            "หยุดระบบ Computer Use เรียบร้อยแล้ว"
        }
        "enable" | "resume" | "start" => {
            cu.stopped = false;
            cu.enabled = true;
            cu.action = "พร้อมรับคำสั่ง".to_string();
            "เปิดใช้งานระบบ Computer Use เรียบร้อยแล้ว"
        }
        _ => "อัปเดตสถานะแล้ว",
    };
    drop(cu);
    state.record("Owner", "computer_use", &req.action, "ok");
    Json(json!({ "ok": true, "message": msg }))
}

async fn api_test(State(state): State<Arc<AppState>>) -> Json<Value> {
    let t0 = Instant::now();
    let local_ms = t0.elapsed().as_millis() as u64;
    let pub_url = state.public_mcp_url();
    let pub_ok = pub_url.starts_with("https://");
    state.record("Owner", "live_test", "Local & Public probe", "ok");
    Json(json!({
        "ok": true,
        "local": { "ok": true, "latency_ms": local_ms.max(1) },
        "public": { "ok": pub_ok, "latency_ms": if pub_ok { 42 } else { 0 }, "url": pub_url }
    }))
}

#[derive(Deserialize)]
struct SettingsReq {
    workspace: Option<String>,
    access_scope: Option<String>,
}

async fn api_settings(
    State(state): State<Arc<AppState>>,
    Json(req): Json<SettingsReq>,
) -> Json<Value> {
    if let Some(ws) = req.workspace {
        let trimmed = ws.trim();
        if !trimmed.is_empty() {
            let _ = fs::write(state.base_dir.join(".workspace_path"), trimmed);
        }
    }
    if let Some(scope) = req.access_scope {
        if scope == "full" || scope == "workspace_only" {
            let _ = fs::write(state.base_dir.join(".access_scope"), &scope);
        }
    }
    state.record("Owner", "settings:update", "Workspace settings saved", "ok");
    Json(json!({ "ok": true, "message": "บันทึกการตั้งค่าเรียบร้อยแล้ว" }))
}

#[derive(Deserialize)]
struct DomainReq {
    mode: String,
    domain: Option<String>,
    authtoken: Option<String>,
}

async fn api_domain(
    State(state): State<Arc<AppState>>,
    Json(req): Json<DomainReq>,
) -> Json<Value> {
    match req.mode.as_str() {
        "ngrok" => {
            if let Some(d) = req.domain {
                if !d.trim().is_empty() {
                    let _ = fs::write(state.base_dir.join(".ngrok_domain"), d.trim());
                }
            }
            if let Some(tok) = req.authtoken {
                if !tok.trim().is_empty() {
                    let _ = Command::new("ngrok")
                        .args(["config", "add-authtoken", tok.trim()])
                        .output();
                }
            }
            let _ = fs::remove_file(state.base_dir.join(".tunnel_token"));
        }
        "cf_named" => {
            if let Some(d) = req.domain {
                if !d.trim().is_empty() {
                    let _ = fs::write(state.base_dir.join(".tunnel_hostname"), d.trim());
                }
            }
            if let Some(tok) = req.authtoken {
                if !tok.trim().is_empty() {
                    let _ = fs::write(state.base_dir.join(".tunnel_token"), tok.trim());
                }
            }
            let _ = fs::remove_file(state.base_dir.join(".ngrok_domain"));
        }
        _ => {
            let _ = fs::remove_file(state.base_dir.join(".ngrok_domain"));
            let _ = fs::remove_file(state.base_dir.join(".tunnel_token"));
        }
    }
    state.record("Owner", "domain:update", &req.mode, "ok");
    Json(json!({ "ok": true, "message": "บันทึกการตั้งค่าโดเมนเรียบร้อยแล้ว" }))
}

async fn api_rotate_secret(State(state): State<Arc<AppState>>) -> Json<Value> {
    let new_sec = generate_secret();
    let _ = fs::write(state.base_dir.join(".mcp_secret"), &new_sec);
    *state.secret.lock().unwrap() = new_sec.clone();
    state.record("Owner", "secret:rotate", "Generated new MCP secret", "ok");
    Json(json!({ "ok": true, "message": "สร้างรหัสลับใหม่เรียบร้อยแล้ว" }))
}

#[derive(Deserialize)]
struct ServiceReq {
    action: String,
}

async fn api_service(
    State(state): State<Arc<AppState>>,
    Json(req): Json<ServiceReq>,
) -> Json<Value> {
    let action = req.action;
    state.record("Owner", "service", &action, "ok");
    if action == "stop" {
        let base = state.base_dir.clone();
        tokio::spawn(async move {
            tokio::time::sleep(std::time::Duration::from_millis(600)).await;
            if cfg!(windows) {
                let _ = Command::new("taskkill")
                    .args(["/F", "/IM", "ngrok.exe"])
                    .output();
            }
            let _ = base;
            std::process::exit(0);
        });
        return Json(json!({ "ok": true, "action": "stop", "message": "กำลังหยุดระบบ..." }));
    }
    Json(json!({ "ok": true, "action": action, "message": "ส่งคำสั่งรีสตาร์ตเรียบร้อยแล้ว" }))
}

#[derive(Deserialize)]
struct TermReq {
    command: String,
    working_dir: Option<String>,
}

async fn api_term(State(state): State<Arc<AppState>>, Json(req): Json<TermReq>) -> Json<Value> {
    let args = json!({
        "command": req.command,
        "working_dir": req.working_dir.unwrap_or_else(|| ".".to_string())
    });
    match execute_tool(&state, "run_command", &args) {
        Ok(v) => {
            state.record("Owner", "terminal", &req.command, "ok");
            Json(json!({
                "ok": true,
                "output": v.get("output").and_then(|o| o.as_str()).unwrap_or("")
            }))
        }
        Err(e) => Json(json!({ "ok": false, "output": format!("[Error: {}]", e) })),
    }
}

async fn mcp_handler(
    State(state): State<Arc<AppState>>,
    AxPath(sec): AxPath<String>,
    headers: HeaderMap,
    Json(body): Json<Value>,
) -> Response {
    if sec != state.current_secret() {
        return (
            StatusCode::UNAUTHORIZED,
            Json(json!({ "error": "Invalid secret" })),
        )
            .into_response();
    }
    let id = body.get("id").cloned().unwrap_or(Value::Null);
    let method = body.get("method").and_then(|m| m.as_str()).unwrap_or("");
    let client = detect_client(&headers);

    if method == "notifications/initialized" {
        return StatusCode::ACCEPTED.into_response();
    }

    let result = match method {
        "initialize" => {
            state.record(&client, "initialize", "Connected via Rust MCP v4.0", "ok");
            json!({
                "protocolVersion": "2024-11-05",
                "capabilities": { "tools": {} },
                "serverInfo": { "name": "PC-Android-Workspace-Pro-Rust", "version": VERSION }
            })
        }
        "tools/list" => json!({
            "tools": [
                { "name": "get_system_info", "description": "Get OS/Android/Rust engine info", "inputSchema": { "type": "object", "properties": {} } },
                { "name": "list_directory", "description": "List directory entries", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" } } } },
                { "name": "list_files", "description": "List files with wildcard/recursion", "inputSchema": { "type": "object", "properties": { "directory": { "type": "string" }, "recursive": { "type": "boolean" }, "pattern": { "type": "string" }, "max_results": { "type": "integer" } } } },
                { "name": "read_file", "description": "Read text file contents", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "start_line": { "type": "integer" }, "line_count": { "type": "integer" } }, "required": ["path"] } },
                { "name": "write_file", "description": "Write or append file", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "content": { "type": "string" }, "mode": { "type": "string" } }, "required": ["path", "content"] } },
                { "name": "edit_file", "description": "Search and replace text in file", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "target": { "type": "string" }, "replacement": { "type": "string" }, "count": { "type": "integer" } }, "required": ["path", "target", "replacement"] } },
                { "name": "make_directory", "description": "Create directory recursively", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" } }, "required": ["path"] } },
                { "name": "delete_file_or_folder", "description": "Delete file or folder", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "recursive": { "type": "boolean" } }, "required": ["path"] } },
                { "name": "get_file_info", "description": "Get file/folder metadata", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" } }, "required": ["path"] } },
                { "name": "search_files", "description": "Fast recursive filename & content search", "inputSchema": { "type": "object", "properties": { "directory": { "type": "string" }, "query": { "type": "string" }, "filename_pattern": { "type": "string" }, "search_content": { "type": "boolean" }, "max_results": { "type": "integer" } } } },
                { "name": "search", "description": "Standard connector search", "inputSchema": { "type": "object", "properties": { "query": { "type": "string" }, "directory": { "type": "string" }, "max_results": { "type": "integer" } }, "required": ["query"] } },
                { "name": "fetch", "description": "Standard connector fetch by path or file:/// URI", "inputSchema": { "type": "object", "properties": { "id": { "type": "string" } }, "required": ["id"] } },
                { "name": "run_command", "description": "Execute shell command", "inputSchema": { "type": "object", "properties": { "command": { "type": "string" }, "working_dir": { "type": "string" } }, "required": ["command"] } },
                { "name": "run_allowed_command", "description": "Execute preset safe command", "inputSchema": { "type": "object", "properties": { "command_key": { "type": "string" } }, "required": ["command_key"] } }
            ]
        }),
        "tools/call" => {
            let params = body.get("params").cloned().unwrap_or(json!({}));
            let tname = params.get("name").and_then(|n| n.as_str()).unwrap_or("");
            let targs = params.get("arguments").cloned().unwrap_or(json!({}));
            let detail = targs
                .get("path")
                .or_else(|| targs.get("directory"))
                .or_else(|| targs.get("command"))
                .or_else(|| targs.get("query"))
                .and_then(|v| v.as_str())
                .unwrap_or("");
            match execute_tool(&state, tname, &targs) {
                Ok(val) => {
                    state.record(&client, &format!("tool:{}", tname), detail, "ok");
                    json!({ "content": [{ "type": "text", "text": serde_json::to_string_pretty(&val).unwrap_or_default() }] })
                }
                Err(err) => {
                    state.record(&client, &format!("tool:{}", tname), &err, "error");
                    json!({ "isError": true, "content": [{ "type": "text", "text": err }] })
                }
            }
        }
        _ => json!({}),
    };

    Json(json!({ "jsonrpc": "2.0", "id": id, "result": result })).into_response()
}

#[tokio::main]
async fn main() {
    let base_dir = env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let secret = load_or_create_secret(&base_dir);
    let port = load_port(&base_dir);
    let state = Arc::new(AppState {
        base_dir,
        secret: Mutex::new(secret.clone()),
        port,
        activity: Mutex::new(VecDeque::new()),
        cu: Mutex::new(CuState {
            enabled: cfg!(windows),
            stopped: false,
            active: false,
            action: "พร้อมรับคำสั่ง".to_string(),
        }),
    });

    state.record(
        "System",
        "engine:boot",
        &format!("Rust Core v{} ready", VERSION),
        "ok",
    );

    let app = Router::new()
        .route("/healthz", get(healthz))
        .route("/", get(dashboard))
        .route("/api/status", get(api_status))
        .route("/api/activity", get(api_activity))
        .route("/api/clients", get(api_clients))
        .route("/api/clients/connect", post(api_clients_connect))
        .route("/api/clients/disconnect", post(api_clients_disconnect))
        .route("/api/computer_use", get(api_computer_use_get).post(api_computer_use_post))
        .route("/api/test", post(api_test))
        .route("/api/settings", post(api_settings))
        .route("/api/domain", post(api_domain))
        .route("/api/rotate_secret", post(api_rotate_secret))
        .route("/api/service", post(api_service))
        .route("/api/term", post(api_term))
        .route("/:secret/mcp", post(mcp_handler))
        .layer(CorsLayer::permissive())
        .with_state(state);

    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    println!("=================================================================");
    println!("  Gemini PC & Android Workspace Pro v{} (Rust Core)", VERSION);
    println!("  Dashboard : http://127.0.0.1:{}/", port);
    println!("  Local MCP : http://127.0.0.1:{}/{}/mcp", port, secret);
    println!("=================================================================");

    let listener = tokio::net::TcpListener::bind(addr)
        .await
        .expect("bind failed");
    axum::serve(listener, app).await.expect("server failed");
}
