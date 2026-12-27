"""Universal AI client auto-connector & configuration generator for Gemini PC Workspace Pro."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any


SERVER_KEY = "pc-workspace"
TOML_KEY = "pc_workspace"


def get_runtime_state(base_dir: Path | str) -> dict[str, Any]:
    base = Path(base_dir).resolve()
    secret_file = base / ".mcp_secret"
    secret = secret_file.read_text(encoding="ascii", errors="ignore").strip() if secret_file.exists() else ""

    ngrok_file = base / ".ngrok_domain"
    cf_token_file = base / ".tunnel_token"
    cf_host_file = base / ".tunnel_hostname"
    url_file = base / "current_tunnel_url.txt"

    if ngrok_file.exists():
        mode = "ngrok"
        dom = ngrok_file.read_text(encoding="utf-8", errors="ignore").strip()
        public_base = f"https://{dom}" if dom else "http://127.0.0.1:8000"
    elif cf_token_file.exists():
        mode = "cf_named"
        dom = cf_host_file.read_text(encoding="utf-8", errors="ignore").strip() if cf_host_file.exists() else ""
        public_base = f"https://{dom}" if dom else "http://127.0.0.1:8000"
    else:
        mode = "cf_quick"
        public_base = "http://127.0.0.1:8000"
        if url_file.exists():
            raw_url = url_file.read_text(encoding="utf-8", errors="ignore").strip()
            if raw_url.startswith("https://"):
                parts = raw_url.split("/", 3)
                if len(parts) >= 3:
                    public_base = f"{parts[0]}//{parts[2]}"

    local_base = "http://127.0.0.1:8000"
    sec_seg = f"/{secret}" if secret else ""

    return {
        "base_dir": str(base),
        "secret": secret,
        "tunnel_mode": mode,
        "public_base": public_base,
        "local_base": local_base,
        "mcp_url": f"{public_base}{sec_seg}/mcp",
        "sse_url": f"{public_base}{sec_seg}/sse",
        "oauth_mcp_url": f"{public_base}/mcp",
        "openapi_url": f"{public_base}{sec_seg}/openapi.json",
        "local_mcp_url": f"{local_base}{sec_seg}/mcp",
        "local_sse_url": f"{local_base}{sec_seg}/sse",
        "local_openapi_url": f"{local_base}{sec_seg}/openapi.json",
        "python_exe": sys.executable or "python",
        "server_py": str(base / "server.py"),
    }


def _backup_file(path: Path) -> None:
    if path.exists():
        bak = path.with_name(path.name + ".bak")
        if not bak.exists():
            shutil.copy2(path, bak)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup_file(path)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _client_specs(home: Path, appdata: Path) -> list[dict[str, Any]]:
    return [
        {
            "id": "opencode",
            "name": "OpenCode",
            "category": "coding_agent",
            "config_path": home / ".config" / "opencode" / "opencode.json",
            "detect_paths": [home / ".config" / "opencode", appdata / "ai.opencode.desktop"],
            "format": "json_root_key",
            "root_key": "mcp",
            "entry_name": SERVER_KEY,
            "entry_mode": "opencode_remote",
            "note": "รองรับทุกโมเดลใน OpenCode (Freebuff, DeepSeek, GLM, Gemini, Ollama, Qwen)",
        },
        {
            "id": "freebuff",
            "name": "Freebuff (CLI & Desktop)",
            "category": "coding_agent",
            "config_path": home / ".agents" / "mcp.json",
            "detect_paths": [home / ".freebuff", appdata / "Freebuff", home / ".agents"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "url",
            "note": "ใช้งานกับ Freebuff / DeepSeek / Beam / Step / Solar ฟรี",
        },
        {
            "id": "codex",
            "name": "OpenAI Codex (App & CLI)",
            "category": "coding_agent",
            "config_path": home / ".codex" / "config.toml",
            "detect_paths": [home / ".codex"],
            "format": "toml_mcp_servers",
            "entry_name": TOML_KEY,
            "note": "เชื่อมผ่าน ~/.codex/config.toml (Streamable HTTP)",
        },
        {
            "id": "claude_code",
            "name": "Claude Code (CLI)",
            "category": "coding_agent",
            "config_path": home / ".claude.json",
            "detect_paths": [home / ".claude", home / ".claude.json"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "http_type_url",
            "note": "เชื่อมตรงเข้า Claude Code ผ่าน ~/.claude.json",
        },
        {
            "id": "claude_desktop",
            "name": "Claude Desktop",
            "category": "desktop_chat",
            "config_path": appdata / "Claude" / "claude_desktop_config.json",
            "detect_paths": [appdata / "Claude"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "stdio",
            "note": "เชื่อม Claude Desktop แบบ local stdio (ทำงานได้แม้ออฟไลน์)",
        },
        {
            "id": "antigravity",
            "name": "Google Antigravity IDE",
            "category": "ide",
            "config_path": home / ".gemini" / "antigravity" / "mcp_config.json",
            "detect_paths": [home / ".gemini" / "antigravity"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "stdio",
            "note": "เชื่อมเข้า Antigravity IDE ผ่าน mcp_config.json",
        },
        {
            "id": "gemini_cli",
            "name": "Gemini CLI",
            "category": "coding_agent",
            "config_path": home / ".gemini" / "settings.json",
            "detect_paths": [home / ".gemini"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "httpUrl",
            "note": "เชื่อม Gemini CLI ผ่าน ~/.gemini/settings.json",
        },
        {
            "id": "cursor",
            "name": "Cursor IDE",
            "category": "ide",
            "config_path": home / ".cursor" / "mcp.json",
            "detect_paths": [home / ".cursor", appdata / "Cursor"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "url",
            "note": "เชื่อม Cursor AI IDE ผ่าน ~/.cursor/mcp.json",
        },
        {
            "id": "windsurf",
            "name": "Windsurf (Codeium)",
            "category": "ide",
            "config_path": home / ".codeium" / "windsurf" / "mcp_config.json",
            "detect_paths": [home / ".codeium" / "windsurf", appdata / "Windsurf"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "serverUrl",
            "note": "เชื่อม Windsurf IDE ผ่าน serverUrl",
        },
        {
            "id": "vscode",
            "name": "VS Code (Copilot MCP)",
            "category": "ide",
            "config_path": appdata / "Code" / "User" / "mcp.json",
            "detect_paths": [appdata / "Code"],
            "format": "json_root_key",
            "root_key": "servers",
            "entry_name": SERVER_KEY,
            "entry_mode": "http_type_url",
            "note": "เชื่อม VS Code GitHub Copilot Chat (User mcp.json)",
        },
        {
            "id": "cline",
            "name": "Cline (VS Code)",
            "category": "ide",
            "config_path": appdata / "Code" / "User" / "globalStorage" / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json",
            "detect_paths": [appdata / "Code" / "User" / "globalStorage" / "saoudrizwan.claude-dev"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "cline_streamable",
            "note": "ใช้ได้กับ DeepSeek / GLM / OpenRouter / Claude ใน Cline",
        },
        {
            "id": "roo_code",
            "name": "Roo Code (VS Code)",
            "category": "ide",
            "config_path": appdata / "Code" / "User" / "globalStorage" / "rooveterinaryinc.roo-cline" / "settings" / "mcp_settings.json",
            "detect_paths": [appdata / "Code" / "User" / "globalStorage" / "rooveterinaryinc.roo-cline"],
            "format": "json_root_key",
            "root_key": "mcpServers",
            "entry_name": SERVER_KEY,
            "entry_mode": "roo_streamable",
            "note": "ใช้ได้กับ DeepSeek / Z.ai / Gemini / Local LLM ใน Roo Code",
        },
        {
            "id": "hermes",
            "name": "Hermes Agent",
            "category": "coding_agent",
            "config_path": home / ".hermes" / "config.yaml",
            "detect_paths": [home / ".hermes"],
            "format": "yaml_hermes",
            "entry_name": SERVER_KEY,
            "note": "เชื่อม Hermes Agent ผ่าน ~/.hermes/config.yaml",
        },
    ]


def _build_json_entry(entry_mode: str, state: dict[str, Any]) -> dict[str, Any]:
    url = state["local_mcp_url"]
    if entry_mode == "opencode_remote":
        return {"type": "remote", "url": url, "enabled": True}
    if entry_mode == "http_type_url":
        return {"type": "http", "url": url}
    if entry_mode == "httpUrl":
        return {"httpUrl": url}
    if entry_mode == "serverUrl":
        return {"serverUrl": url}
    if entry_mode == "cline_streamable":
        return {"type": "streamableHttp", "url": url, "disabled": False}
    if entry_mode == "roo_streamable":
        return {"type": "streamable-http", "url": url, "disabled": False}
    if entry_mode == "stdio":
        return {"command": state["python_exe"], "args": [state["server_py"], "--stdio"]}
    return {"url": url}


def _toml_section_bounds(text: str, section_name: str) -> tuple[int, int] | None:
    pattern = re.compile(rf"(?m)^\[{re.escape(section_name)}\]\s*$")
    m = pattern.search(text)
    if not m:
        return None
    start = m.start()
    next_sec = re.compile(r"(?m)^\[[^\]]+\]\s*$").search(text, m.end())
    end = next_sec.start() if next_sec else len(text)
    return start, end


def _is_client_connected(spec: dict[str, Any], state: dict[str, Any]) -> bool:
    p: Path = spec["config_path"]
    if not p.exists():
        return False
    fmt = spec["format"]
    try:
        if fmt == "json_root_key":
            data = _read_json(p)
            section = data.get(spec["root_key"], {})
            if not isinstance(section, dict):
                return False
            if spec["entry_name"] in section:
                return True
            if spec["id"] == "opencode" and isinstance(section.get("servers"), dict):
                return spec["entry_name"] in section["servers"]
            return False
        if fmt == "toml_mcp_servers":
            txt = p.read_text(encoding="utf-8", errors="ignore")
            return _toml_section_bounds(txt, f"mcp_servers.{spec['entry_name']}") is not None
        if fmt == "yaml_hermes":
            txt = p.read_text(encoding="utf-8", errors="ignore")
            return bool(re.search(rf"(?m)^\s+{re.escape(spec['entry_name'])}:\s*$", txt))
    except Exception:
        return False
    return False


def connect_client(client_id: str, base_dir: Path | str, home_dir: Path | None = None, appdata_dir: Path | None = None) -> dict[str, Any]:
    home = (home_dir or Path.home()).resolve()
    appdata = (appdata_dir or Path(os.getenv("APPDATA", home / "AppData" / "Roaming"))).resolve()
    state = get_runtime_state(base_dir)
    specs = {s["id"]: s for s in _client_specs(home, appdata)}
    if client_id not in specs:
        return {"ok": False, "id": client_id, "message": f"Unknown client: {client_id}"}

    spec = specs[client_id]
    p: Path = spec["config_path"]
    fmt = spec["format"]

    if fmt == "json_root_key":
        data = _read_json(p)
        rk = spec["root_key"]
        if not isinstance(data.get(rk), dict):
            data[rk] = {}
        target_dict = data[rk]
        if spec["id"] == "opencode" and isinstance(target_dict.get("servers"), dict):
            target_dict = target_dict["servers"]
        target_dict[spec["entry_name"]] = _build_json_entry(spec["entry_mode"], state)
        _write_json(p, data)
    elif fmt == "toml_mcp_servers":
        p.parent.mkdir(parents=True, exist_ok=True)
        txt = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""
        sec = f"mcp_servers.{spec['entry_name']}"
        block = f"[{sec}]\nurl = \"{state['local_mcp_url']}\"\nenabled = true\n"
        bounds = _toml_section_bounds(txt, sec)
        _backup_file(p)
        if bounds:
            new_txt = txt[:bounds[0]] + block + "\n" + txt[bounds[1]:].lstrip("\r\n")
        else:
            sep = "" if (not txt or txt.endswith("\n")) else "\n"
            tail_sep = "\n" if txt else ""
            new_txt = txt + sep + tail_sep + block
        p.write_text(new_txt, encoding="utf-8")
    elif fmt == "yaml_hermes":
        p.parent.mkdir(parents=True, exist_ok=True)
        txt = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else "mcp_servers:\n"
        _backup_file(p)
        py_escaped = state["python_exe"].replace("\\", "\\\\")
        srv_escaped = state["server_py"].replace("\\", "\\\\")
        entry_block = (
            f"  {spec['entry_name']}:\n"
            f"    command: \"{py_escaped}\"\n"
            f"    args: [\"{srv_escaped}\", \"--stdio\"]\n"
            f"    timeout: 60\n"
            f"    connect_timeout: 20\n"
        )
        # Remove old pc-workspace sub-block if already present
        lines = txt.splitlines(keepends=True)
        filtered: list[str] = []
        skip_indent: int | None = None
        for ln in lines:
            stripped = ln.lstrip(" ")
            indent = len(ln) - len(stripped)
            if skip_indent is not None:
                if stripped.strip() == "" or indent > skip_indent:
                    continue
                skip_indent = None
            if re.match(rf"^\s+{re.escape(spec['entry_name'])}:\s*$", ln):
                skip_indent = indent
                continue
            filtered.append(ln)
        clean_txt = "".join(filtered)
        m = re.search(r"(?m)^(\s*)mcp_servers:\s*$", clean_txt)
        if m:
            base_indent = m.group(1)
            child_indent = base_indent + "  "
            entry_block = (
                f"{child_indent}{spec['entry_name']}:\n"
                f"{child_indent}  command: \"{py_escaped}\"\n"
                f"{child_indent}  args: [\"{srv_escaped}\", \"--stdio\"]\n"
                f"{child_indent}  timeout: 60\n"
                f"{child_indent}  connect_timeout: 20\n"
            )
            insert_at = m.end()
            clean_txt = clean_txt[:insert_at] + "\n" + entry_block + clean_txt[insert_at:].lstrip("\r\n")
        else:
            sep = "" if clean_txt.endswith("\n") else "\n"
            clean_txt = clean_txt + sep + "mcp_servers:\n" + entry_block
        p.write_text(clean_txt, encoding="utf-8")

    return {"ok": True, "id": client_id, "name": spec["name"], "config_path": str(p), "message": f"เชื่อมต่อ {spec['name']} สำเร็จแล้ว"}


def disconnect_client(client_id: str, base_dir: Path | str, home_dir: Path | None = None, appdata_dir: Path | None = None) -> dict[str, Any]:
    home = (home_dir or Path.home()).resolve()
    appdata = (appdata_dir or Path(os.getenv("APPDATA", home / "AppData" / "Roaming"))).resolve()
    specs = {s["id"]: s for s in _client_specs(home, appdata)}
    if client_id not in specs:
        return {"ok": False, "id": client_id, "message": f"Unknown client: {client_id}"}

    spec = specs[client_id]
    p: Path = spec["config_path"]
    if not p.exists():
        return {"ok": True, "id": client_id, "message": f"{spec['name']} ยังไม่ได้เชื่อมต่อ"}

    fmt = spec["format"]
    if fmt == "json_root_key":
        data = _read_json(p)
        rk = spec["root_key"]
        if isinstance(data.get(rk), dict):
            changed = False
            if spec["entry_name"] in data[rk]:
                del data[rk][spec["entry_name"]]
                changed = True
            if spec["id"] == "opencode" and isinstance(data[rk].get("servers"), dict) and spec["entry_name"] in data[rk]["servers"]:
                del data[rk]["servers"][spec["entry_name"]]
                changed = True
            if changed:
                _write_json(p, data)
    elif fmt == "toml_mcp_servers":
        txt = p.read_text(encoding="utf-8", errors="ignore")
        bounds = _toml_section_bounds(txt, f"mcp_servers.{spec['entry_name']}")
        if bounds:
            _backup_file(p)
            new_txt = txt[:bounds[0]].rstrip() + "\n\n" + txt[bounds[1]:].lstrip("\r\n")
            p.write_text(new_txt.strip() + "\n", encoding="utf-8")
    elif fmt == "yaml_hermes":
        txt = p.read_text(encoding="utf-8", errors="ignore")
        _backup_file(p)
        lines = txt.splitlines(keepends=True)
        filtered: list[str] = []
        skip_indent: int | None = None
        for ln in lines:
            stripped = ln.lstrip(" ")
            indent = len(ln) - len(stripped)
            if skip_indent is not None:
                if stripped.strip() == "" or indent > skip_indent:
                    continue
                skip_indent = None
            if re.match(rf"^\s+{re.escape(spec['entry_name'])}:\s*$", ln):
                skip_indent = indent
                continue
            filtered.append(ln)
        p.write_text("".join(filtered), encoding="utf-8")

    return {"ok": True, "id": client_id, "name": spec["name"], "message": f"ตัดการเชื่อมต่อ {spec['name']} แล้ว"}


def list_clients_status(base_dir: Path | str, home_dir: Path | None = None, appdata_dir: Path | None = None) -> dict[str, Any]:
    home = (home_dir or Path.home()).resolve()
    appdata = (appdata_dir or Path(os.getenv("APPDATA", home / "AppData" / "Roaming"))).resolve()
    state = get_runtime_state(base_dir)

    local_clients = []
    for spec in _client_specs(home, appdata):
        detected = any(dp.exists() for dp in spec["detect_paths"])
        connected = _is_client_connected(spec, state)
        local_clients.append({
            "id": spec["id"],
            "name": spec["name"],
            "category": spec["category"],
            "config_path": str(spec["config_path"]),
            "detected": detected,
            "connected": connected,
            "note": spec["note"],
        })

    cloud_guides = [
        {
            "id": "gemini_web",
            "name": "Google Gemini (Web)",
            "badge": "Streamable HTTP",
            "url": state["mcp_url"],
            "open_url": "https://gemini.google.com",
            "steps": "Settings / Tools > Connectors > + Custom > วาง MCP URL แล้วเชื่อมต่อได้ทันที",
        },
        {
            "id": "chatgpt_mcp",
            "name": "ChatGPT (Web — Connectors / Developer Mode)",
            "badge": "MCP + search/fetch Ready",
            "url": state["mcp_url"],
            "open_url": "https://chatgpt.com/#settings/Connectors",
            "steps": "Settings > Connectors > Advanced (Developer Mode) > Create > วาง URL เลือก Authentication: No authentication (หรือใช้ OAuth URL + PIN คือรหัส .mcp_secret)",
        },
        {
            "id": "chatgpt_gpt",
            "name": "ChatGPT (Custom GPT Actions / OpenAPI)",
            "badge": "OpenAPI 3.1",
            "url": state["openapi_url"],
            "open_url": "https://chatgpt.com/gpts/editor",
            "steps": "สร้าง Custom GPT > Configure > Create new action > Import from URL > วาง OpenAPI URL นี้",
        },
        {
            "id": "claude_web",
            "name": "Claude.ai (Web Custom Connectors)",
            "badge": "Streamable HTTP + OAuth 2.1",
            "url": state["mcp_url"],
            "open_url": "https://claude.ai/settings/connectors",
            "steps": "Settings > Connectors > Add custom connector > วาง MCP URL (หรือใช้ /mcp + OAuth โดย PIN คือ .mcp_secret)",
        },
        {
            "id": "deepseek_ecosystem",
            "name": "DeepSeek (V3 / V4 / R1 via Agents & GUIs)",
            "badge": "Freebuff / Cherry Studio / Open WebUI",
            "url": state["sse_url"],
            "open_url": "https://chat.deepseek.com",
            "steps": "ใช้โมเดล DeepSeek ควบคุม PC ได้ทันทีผ่าน Freebuff / OpenCode / Hermes (กดเชื่อม 1 คลิกด้านล่าง) หรือวาง SSE/MCP URL ใน Cherry Studio, Chatbox, Cline, Open WebUI (OpenAPI)",
        },
        {
            "id": "zai_glm",
            "name": "Z.ai (GLM-4 / GLM-5 / ZCode)",
            "badge": "Streamable HTTP + Bearer",
            "url": state["mcp_url"],
            "open_url": "https://chat.z.ai",
            "steps": "ใช้ร่วมกับ Z.ai / GLM ใน OpenCode, Claude Code, Cline หรือคำสั่ง: claude mcp add --transport http pc-workspace " + state["mcp_url"],
        },
        {
            "id": "universal_sse",
            "name": "Cherry Studio / AnythingLLM / Chatbox / Dify / n8n",
            "badge": "SSE / Streamable HTTP / OpenAPI",
            "url": state["sse_url"],
            "open_url": "",
            "steps": f"รองรับทั้ง Streamable HTTP ({state['mcp_url']}), Legacy SSE ({state['sse_url']}), และ OpenAPI ({state['openapi_url']})",
        },
    ]

    return {"state": state, "local_clients": local_clients, "cloud_guides": cloud_guides}


def connect_all_detected(base_dir: Path | str, home_dir: Path | None = None, appdata_dir: Path | None = None) -> list[dict[str, Any]]:
    status = list_clients_status(base_dir, home_dir=home_dir, appdata_dir=appdata_dir)
    results = []
    for c in status["local_clients"]:
        if c["detected"]:
            results.append(connect_client(c["id"], base_dir, home_dir=home_dir, appdata_dir=appdata_dir))
    return results


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    base = Path(__file__).resolve().parent
    if "--connect-detected" in sys.argv:
        res = connect_all_detected(base)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(list_clients_status(base), ensure_ascii=False, indent=2))
