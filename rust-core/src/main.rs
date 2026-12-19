use axum::{
    extract::{Path as AxPath, State},
    http::{HeaderMap, StatusCode},
    response::{Html, IntoResponse, Json, Response},
    routing::{get, post},
    Router,
};
use rand::{distributions::Alphanumeric, Rng};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::VecDeque,
    env,
    fs,
    net::SocketAddr,
    path::{Path, PathBuf},
    process::Command,
    sync::{Arc, Mutex},
    time::{SystemTime, UNIX_EPOCH},
};
use tower_http::cors::CorsLayer;
use walkdir::WalkDir;

const VERSION: &str = "4.0.0-rust";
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

struct AppState {
    base_dir: PathBuf,
    secret: String,
    port: u16,
    activity: Mutex<VecDeque<ActivityItem>>,
}

impl AppState {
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

    fn resolve_path(&self, raw: &str) -> Result<PathBuf, String> {
        let ws = self.workspace_dir();
        let cleaned = raw.trim().trim_matches('"').trim_matches('\'');
        let target = if cleaned.is_empty() || cleaned == "." {
            ws.clone()
        } else if cleaned.starts_with('~') {
            let home = env::var("USERPROFILE")
                .or_else(|_| env::var("HOME"))
                .unwrap_or_else(|_| ".".to_string());
            let rest = cleaned.trim_start_matches('~').trim_start_matches(['/', '\\']);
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
                return Err(format!("Access restricted to workspace: {}", canon_ws.display()));
            }
        }
        Ok(target)
    }

    fn record(&self, client: &str, action: &str, detail: &str, status: &str) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let hh = (secs / 3600) % 24;
        let mm = (secs / 60) % 60;
        let ss = secs % 60;
        let mut log = self.activity.lock().unwrap();
        log.push_front(ActivityItem {
            time: format!("{:02}:{:02}:{:02}", hh, mm, ss),
            client: client.chars().take(40).collect(),
            action: action.chars().take(48).collect(),
            detail: detail.chars().take(160).collect(),
            status: status.to_string(),
        });
        while log.len() > 80 {
            log.pop_back();
        }
    }
}

fn load_or_create_secret(base_dir: &Path) -> String {
    let f = base_dir.join(".mcp_secret");
    if let Ok(s) = fs::read_to_string(&f) {
        let t = s.trim();
        if !t.is_empty() {
            return t.to_string();
        }
    }
    let gen: String = rand::thread_rng()
        .sample_iter(&Alphanumeric)
        .take(32)
        .map(char::from)
        .collect();
    let _ = fs::write(f, &gen);
    gen
}

fn load_port(base_dir: &Path) -> u16 {
    fs::read_to_string(base_dir.join(".mcp_port"))
        .ok()
        .and_then(|s| s.trim().parse::<u16>().ok())
        .unwrap_or(8000)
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
    ] {
        if ua.contains(needle) {
            return label.to_string();
        }
    }
    "AI Client".to_string()
}

fn execute_tool(state: &AppState, name: &str, args: &Value) -> Result<Value, String> {
    match name {
        "get_system_info" => {
            let is_android = env::var("TERMUX_VERSION").is_ok()
                || Path::new("/data/data/com.termux/files/usr").exists();
            Ok(json!({
                "engine": "rust",
                "version": VERSION,
                "os": if is_android { "Android (Termux)" } else { env::consts::OS },
                "arch": env::consts::ARCH,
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
                items.push(json!({
                    "name": entry.file_name().to_string_lossy(),
                    "path": entry.path().display().to_string(),
                    "is_directory": meta.as_ref().map(|m| m.is_dir()).unwrap_or(false),
                    "size_bytes": meta.and_then(|m| if m.is_file() { Some(m.len()) } else { None }),
                }));
            }
            Ok(json!({ "items": items }))
        }
        "read_file" => {
            let raw = args.get("path").and_then(|v| v.as_str()).ok_or("missing path")?;
            let path = state.resolve_path(raw)?;
            let text = fs::read_to_string(&path).map_err(|e| e.to_string())?;
            let start = args.get("start_line").and_then(|v| v.as_u64()).unwrap_or(1).max(1) as usize;
            let count = args.get("line_count").and_then(|v| v.as_u64()).map(|n| n as usize);
            let lines: Vec<&str> = text.lines().collect();
            let end = count.map(|c| (start - 1 + c).min(lines.len())).unwrap_or(lines.len());
            let slice = if start - 1 < lines.len() {
                lines[start - 1..end].join("\n")
            } else {
                String::new()
            };
            Ok(json!({ "path": path.display().to_string(), "total_lines": lines.len(), "content": slice }))
        }
        "write_file" => {
            let raw = args.get("path").and_then(|v| v.as_str()).ok_or("missing path")?;
            let content = args.get("content").and_then(|v| v.as_str()).unwrap_or("");
            let path = state.resolve_path(raw)?;
            if let Some(parent) = path.parent() {
                let _ = fs::create_dir_all(parent);
            }
            fs::write(&path, content).map_err(|e| e.to_string())?;
            Ok(json!({ "ok": true, "path": path.display().to_string(), "bytes": content.len() }))
        }
        "edit_file" => {
            let raw = args.get("path").and_then(|v| v.as_str()).ok_or("missing path")?;
            let target = args.get("target").and_then(|v| v.as_str()).ok_or("missing target")?;
            let repl = args.get("replacement").and_then(|v| v.as_str()).unwrap_or("");
            let path = state.resolve_path(raw)?;
            let src = fs::read_to_string(&path).map_err(|e| e.to_string())?;
            if !src.contains(target) {
                return Err("target text not found".to_string());
            }
            let updated = src.replacen(target, repl, 1);
            fs::write(&path, updated).map_err(|e| e.to_string())?;
            Ok(json!({ "ok": true, "path": path.display().to_string() }))
        }
        "search_files" => {
            let raw = args.get("directory").and_then(|v| v.as_str()).unwrap_or(".");
            let query = args.get("query").and_then(|v| v.as_str()).unwrap_or("").to_lowercase();
            let dir = state.resolve_path(raw)?;
            let max_res = args.get("max_results").and_then(|v| v.as_u64()).unwrap_or(40) as usize;
            let mut hits = Vec::new();
            for entry in WalkDir::new(&dir).max_depth(8).into_iter().flatten() {
                if hits.len() >= max_res {
                    break;
                }
                let p = entry.path();
                if p.is_file() {
                    let fname = p.file_name().and_then(|n| n.to_str()).unwrap_or("").to_lowercase();
                    if query.is_empty() || fname.contains(&query) {
                        hits.push(json!({ "path": p.display().to_string(), "match": "filename" }));
                    }
                }
            }
            Ok(json!({ "results": hits }))
        }
        "run_command" => {
            let cmd = args.get("command").and_then(|v| v.as_str()).ok_or("missing command")?;
            let cwd_raw = args.get("working_dir").and_then(|v| v.as_str()).unwrap_or(".");
            let cwd = state.resolve_path(cwd_raw)?;
            let output = if cfg!(windows) {
                Command::new("cmd").args(["/C", cmd]).current_dir(&cwd).output()
            } else {
                Command::new("sh").args(["-c", cmd]).current_dir(&cwd).output()
            }
            .map_err(|e| e.to_string())?;
            let mut text = String::from_utf8_lossy(&output.stdout).to_string();
            let err = String::from_utf8_lossy(&output.stderr);
            if !err.is_empty() {
                text.push_str(&format!("\n[STDERR]\n{}", err));
            }
            Ok(json!({ "exit_code": output.status.code(), "output": text }))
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

async fn api_status(State(state): State<Arc<AppState>>) -> Json<Value> {
    let local_base = format!("http://127.0.0.1:{}", state.port);
    let mcp_url = format!("{}/{}/mcp", local_base, state.secret);
    let pub_url = fs::read_to_string(state.base_dir.join("current_tunnel_url.txt"))
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| mcp_url.clone());

    Json(json!({
        "version": VERSION,
        "engine": "rust",
        "port": state.port,
        "base_dir": state.base_dir.display().to_string(),
        "workspace": state.workspace_dir().display().to_string(),
        "access_scope": state.access_scope(),
        "secret": state.secret,
        "tunnel_mode": if state.base_dir.join(".ngrok_domain").exists() { "ngrok" } else if state.base_dir.join(".tunnel_token").exists() { "cf_named" } else { "cf_quick" },
        "local_base": local_base,
        "mcp_url": pub_url,
        "sse_url": pub_url.replace("/mcp", "/sse"),
        "openapi_url": pub_url.replace("/mcp", "/openapi.json"),
        "oauth_mcp_url": format!("{}/mcp", local_base),
        "log_text": "Rust Core v4.0.0 active — low-latency async Tokio engine.",
    }))
}

async fn api_activity(State(state): State<Arc<AppState>>) -> Json<Value> {
    let items: Vec<ActivityItem> = state.activity.lock().unwrap().iter().cloned().collect();
    Json(json!({ "items": items }))
}

#[derive(Deserialize)]
struct TermReq {
    command: String,
    working_dir: Option<String>,
}

async fn api_term(State(state): State<Arc<AppState>>, Json(req): Json<TermReq>) -> Json<Value> {
    let args = json!({ "command": req.command, "working_dir": req.working_dir.unwrap_or_else(|| ".".to_string()) });
    match execute_tool(&state, "run_command", &args) {
        Ok(v) => {
            state.record("Owner", "terminal", &req.command, "ok");
            Json(json!({ "ok": true, "output": v.get("output").and_then(|o| o.as_str()).unwrap_or("") }))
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
    if sec != state.secret {
        return (StatusCode::UNAUTHORIZED, Json(json!({ "error": "Invalid secret" }))).into_response();
    }
    let id = body.get("id").cloned().unwrap_or(Value::Null);
    let method = body.get("method").and_then(|m| m.as_str()).unwrap_or("");
    let client = detect_client(&headers);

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
                { "name": "read_file", "description": "Read text file contents", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "start_line": { "type": "integer" }, "line_count": { "type": "integer" } }, "required": ["path"] } },
                { "name": "write_file", "description": "Write or create file", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "content": { "type": "string" } }, "required": ["path", "content"] } },
                { "name": "edit_file", "description": "Search and replace text in file", "inputSchema": { "type": "object", "properties": { "path": { "type": "string" }, "target": { "type": "string" }, "replacement": { "type": "string" } }, "required": ["path", "target", "replacement"] } },
                { "name": "search_files", "description": "Fast recursive filename search", "inputSchema": { "type": "object", "properties": { "directory": { "type": "string" }, "query": { "type": "string" }, "max_results": { "type": "integer" } } } },
                { "name": "run_command", "description": "Execute shell command", "inputSchema": { "type": "object", "properties": { "command": { "type": "string" }, "working_dir": { "type": "string" } }, "required": ["command"] } }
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
        secret: secret.clone(),
        port,
        activity: Mutex::new(VecDeque::new()),
    });

    state.record("System", "engine:boot", &format!("Rust Core v{} ready", VERSION), "ok");

    let app = Router::new()
        .route("/healthz", get(healthz))
        .route("/", get(dashboard))
        .route("/api/status", get(api_status))
        .route("/api/activity", get(api_activity))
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

    let listener = tokio::net::TcpListener::bind(addr).await.expect("bind failed");
    axum::serve(listener, app).await.expect("server failed");
}
