import os
import sys
import base64
import urllib.request
import urllib.parse
from pathlib import Path
import subprocess
import datetime
import hashlib
import hmac
import html as html_lib
import json
import platform
import secrets
import shutil
import socket
import time

# ป้องกัน UnicodeEncodeError บน Windows เมื่อรันแบบ hidden background (cp1252/cp874)
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

try:
    from mcp.server.mcpserver.exceptions import ToolError
except Exception:
    ToolError = ValueError

# รองรับทั้ง mcp เวอร์ชัน 1.x และ 2.x
try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    try:
        from fastmcp import FastMCP
    except ImportError:
        from mcp.server import MCPServer
        class FastMCP(MCPServer):
            def __init__(self, name: str, host: str = "127.0.0.1", port: int = 8000, **kwargs):
                super().__init__(name=name)
                self._default_host = host
                self._default_port = port

            def run(self, transport: str = "stdio", **kwargs):
                if transport == "streamable-http":
                    kwargs.setdefault("host", self._default_host)
                    kwargs.setdefault("port", self._default_port)
                    try:
                        from mcp.server.transport_security import TransportSecuritySettings
                        kwargs.setdefault(
                            "transport_security",
                            TransportSecuritySettings(enable_dns_rebinding_protection=False),
                        )
                    except Exception:
                        pass
                return super().run(transport=transport, **kwargs)

# สร้างอินสแตนซ์ FastMCP
mcp = FastMCP("PC-Workspace-Pro", host="127.0.0.1", port=8000)

# กำหนดโฟลเดอร์ทำงานหลัก (ค่าเริ่มต้นคือโฟลเดอร์ของโปรเจกต์ หรืออ่านจาก .workspace_path)
APP_BASE_DIR = Path(__file__).resolve().parent
DEFAULT_WORKSPACE = APP_BASE_DIR
WORKSPACE_FILE = APP_BASE_DIR / ".workspace_path"
SCOPE_FILE = APP_BASE_DIR / ".access_scope"

def _get_workspace_dir() -> Path:
    env_ws = os.getenv("MCP_WORKSPACE", "").strip()
    if env_ws:
        p = Path(env_ws).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p
    if WORKSPACE_FILE.exists():
        raw = WORKSPACE_FILE.read_text(encoding="utf-8", errors="ignore").strip()
        if raw:
            p = Path(os.path.expanduser(raw)).resolve()
            p.mkdir(parents=True, exist_ok=True)
            return p
    DEFAULT_WORKSPACE.mkdir(parents=True, exist_ok=True)
    return DEFAULT_WORKSPACE.resolve()

def _get_access_scope() -> str:
    if SCOPE_FILE.exists():
        val = SCOPE_FILE.read_text(encoding="ascii", errors="ignore").strip().lower()
        if val in ("full", "workspace_only"):
            return val
    return "full"

WORKSPACE_DIR = _get_workspace_dir()

ACTIVITY_LOG: list[dict] = []

def _record_activity(client_label: str, action: str, detail: str = "", status: str = "ok") -> None:
    entry = {
        "time": datetime.datetime.now().strftime("%H:%M:%S"),
        "client": (client_label or "AI Client")[:40],
        "action": (action or "")[:48],
        "detail": (detail or "")[:160],
        "status": status,
    }
    ACTIVITY_LOG.append(entry)
    if len(ACTIVITY_LOG) > 60:
        del ACTIVITY_LOG[:len(ACTIVITY_LOG) - 60]

# รายชื่อไฟล์ลับความปลอดภัยสูงของตัวรันเซิร์ฟเวอร์ที่ห้ามแก้ไขหรือลบผ่าน MCP
FORBIDDEN_FILENAMES = {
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
    ".netrc",
    ".npmrc",
}

def resolve_path(input_path: str = "") -> Path:
    """แปลง input_path ทั้งแบบ Relative และ Absolute ให้เป็น Path บนระบบที่สมบูรณ์"""
    ws = _get_workspace_dir()
    if not input_path or input_path.strip() in (".", ""):
        return ws

    clean_path = input_path.strip().strip("'\"")
    if clean_path.startswith("~"):
        target = Path(os.path.expanduser(clean_path)).resolve()
    else:
        p = Path(clean_path)
        if not p.is_absolute():
            target = (ws / p).resolve()
        else:
            target = p.resolve()

    if target.name.lower() in FORBIDDEN_FILENAMES:
        raise ToolError(f"ไม่อนุญาตให้เข้าถึงไฟล์กุญแจลับของระบบ: {target.name}")

    if _get_access_scope() == "workspace_only":
        if target != ws and ws not in target.parents:
            raise ToolError(f"โหมดความปลอดภัยจำกัดเฉพาะโฟลเดอร์ Workspace ({ws}) เท่านั้น")

    return target

# ===========================================================================
# TOOLS: การจัดการและเข้าถึงไฟล์ (File Operations)
# ===========================================================================

@mcp.tool()
def list_directory(path: str = ".") -> list[dict]:
    """แสดงรายชื่อไฟล์และโฟลเดอร์ทั้งหมดในไดเรกทอรีที่ระบุ พร้อมขนาดและเวลาแก้ไขล่าสุด
    path: ไดเรกทอรีที่ต้องการดู เช่น '.' (workspace), 'C:\\Users\\YourName\\Desktop', หรือ '~/'
    """
    dir_path = resolve_path(path)
    if not dir_path.exists():
        raise FileNotFoundError(f"ไม่พบไดเรกทอรี: {dir_path}")
    if not dir_path.is_dir():
        raise NotADirectoryError(f"พาธนี้ไม่ใช่โฟลเดอร์: {dir_path}")

    items = []
    try:
        for entry in os.scandir(dir_path):
            if entry.name.lower() in FORBIDDEN_FILENAMES:
                continue
            try:
                stat = entry.stat()
                mod_time = datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                items.append({
                    "name": entry.name,
                    "path": str(Path(entry.path).resolve()),
                    "is_directory": entry.is_dir(),
                    "size_bytes": stat.st_size if entry.is_file() else None,
                    "modified": mod_time,
                })
            except Exception as e:
                items.append({
                    "name": entry.name,
                    "path": str(Path(entry.path).resolve()),
                    "is_directory": entry.is_dir(),
                    "error": str(e)
                })
    except PermissionError:
        raise PermissionError(f"ไม่มีสิทธิ์เข้าถึงโฟลเดอร์: {dir_path}")

    # เรียงให้โฟลเดอร์ขึ้นก่อน แล้วตามด้วยชื่อไฟล์
    items.sort(key=lambda x: (not x.get("is_directory", False), x.get("name", "").lower()))
    return items

@mcp.tool()
def list_files(directory: str = ".", recursive: bool = False, pattern: str = "*", max_results: int = 150) -> list[str]:
    """ค้นหาและแสดงรายชื่อไฟล์ตามเงื่อนไข (รองรับ Recursive และ Wildcard เช่น *.py, *.txt)
    directory: ไดเรกทอรีเริ่มต้น (ค่าเริ่มต้นคือ '.')
    recursive: ค้นหาในโฟลเดอร์ย่อยทั้งหมดหรือไม่
    pattern: รูปแบบชื่อไฟล์ เช่น '*.py', '*.json', '*'
    max_results: จำนวนผลลัพธ์สูงสุดที่ต้องการ
    """
    target_dir = resolve_path(directory)
    if not target_dir.exists() or not target_dir.is_dir():
        raise NotADirectoryError(f"ไม่พบโฟลเดอร์: {target_dir}")

    results = []
    iterator = target_dir.rglob(pattern) if recursive else target_dir.glob(pattern)
    for p in iterator:
        if p.name.lower() in FORBIDDEN_FILENAMES:
            continue
        if p.is_file():
            results.append(str(p.resolve()))
            if len(results) >= max_results:
                break
    return results

@mcp.tool()
def read_file(path: str, start_line: int = 1, line_count: int = None, encoding: str = "utf-8") -> str:
    """อ่านเนื้อหาไฟล์ข้อความ (รองรับทั้งไฟล์โค้ด, เอกสาร, config) พร้อมตัวเลือกระบุช่วงบรรทัด
    path: พาธของไฟล์ (สัมพัทธ์หรือเต็ม) เช่น 'main.py' หรือ 'C:\\Users\\YourName\\Desktop\\notes.txt'
    start_line: บรรทัดเริ่มต้นที่ต้องการอ่าน (1-indexed)
    line_count: จำนวนบรรทัดที่ต้องการอ่าน (หากไม่ระบุจะอ่านจนจบไฟล์)
    """
    file_path = resolve_path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"ไม่พบไฟล์: {file_path}")
    if not file_path.is_file():
        raise ValueError(f"พาธนี้เป็นโฟลเดอร์ ไม่ใช่ไฟล์: {file_path}")

    try:
        content = file_path.read_text(encoding=encoding, errors="replace")
    except Exception as e:
        raise RuntimeError(f"ไม่สามารถอ่านไฟล์ {file_path}: {e}")

    lines = content.splitlines(keepends=True)
    total_lines = len(lines)

    if start_line > 1 or line_count is not None:
        idx_start = max(0, start_line - 1)
        idx_end = idx_start + line_count if line_count is not None else total_lines
        selected_lines = lines[idx_start:idx_end]
        header = f"--- [File: {file_path.name} | Lines {idx_start+1}-{min(idx_end, total_lines)} of {total_lines}] ---\n"
        return header + "".join(selected_lines)

    return content

@mcp.tool()
def write_file(path: str, content: str, mode: str = "w") -> str:
    """สร้างหรือเขียนทับไฟล์ในเครื่อง (รองรับทั้งข้อความปกติ, โค้ดโปรแกรม, และ Base64 สำหรับรูปภาพ/ไบนารี)
    path: พาธของไฟล์ที่จะเขียน เช่น 'src/app.py' หรือ 'C:\\Users\\YourName\\Documents\\todo.md'
    content: เนื้อหาข้อความที่จะบันทึก (หรือ prefix ด้วย [BASE64]:, [APPEND_BASE64]:, data:image/...;base64,...)
    mode: 'w' สำหรับเขียนใหม่/เขียนทับ, 'a' สำหรับเขียนต่อท้าย (append)
    """
    target = resolve_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    # 1. รองรับการต่อไฟล์ไบนารีทีละส่วน (Chunked Base64 Append)
    if content.startswith("[APPEND_BASE64]:"):
        b64_str = content[len("[APPEND_BASE64]:"):].strip()
        raw_bytes = base64.b64decode(b64_str)
        with open(target, "ab") as f:
            f.write(raw_bytes)
        return f"เพิ่มข้อมูลไบนารีลงในไฟล์ {target} สำเร็จ (+{len(raw_bytes)} bytes, ขนาดรวม {target.stat().st_size} bytes)"

    # 2. รองรับการบันทึกไฟล์ไบนารี/รูปภาพผ่าน Prefix [BASE64]:
    if content.startswith("[BASE64]:"):
        b64_str = content[len("[BASE64]:"):].strip()
        raw_bytes = base64.b64decode(b64_str)
        target.write_bytes(raw_bytes)
        return f"บันทึกไฟล์ไบนารี {target} สำเร็จ (ขนาด {len(raw_bytes)} bytes)"

    # 3. รองรับรูปแบบมาตรฐาน data:image/...;base64,...
    if content.startswith("data:") and ";base64," in content[:120]:
        b64_str = content.split(";base64,", 1)[1].strip()
        raw_bytes = base64.b64decode(b64_str)
        target.write_bytes(raw_bytes)
        return f"บันทึกไฟล์รูปภาพ/ไบนารี {target} สำเร็จ (ขนาด {len(raw_bytes)} bytes)"

    # 4. บันทึกไฟล์ข้อความปกติ (UTF-8)
    if mode == "a":
        with open(target, "a", encoding="utf-8") as f:
            f.write(content)
        return f"เขียนข้อมูลต่อท้ายไฟล์ {target} สำเร็จ (ขนาดไฟล์รวม {target.stat().st_size} bytes)"
    else:
        target.write_text(content, encoding="utf-8")
        return f"บันทึกไฟล์ {target} สำเร็จ ({len(content)} ตัวอักษร, {target.stat().st_size} bytes)"

@mcp.tool()
def edit_file(path: str, target: str, replacement: str, count: int = 1) -> str:
    """ค้นหาและแก้ไขแทนที่ข้อความบางส่วนในไฟล์ (เหมาะสำหรับการแก้ไขโค้ดโดยไม่ต้องเขียนไฟล์ใหม่ทั้งไฟล์)
    path: พาธของไฟล์ที่ต้องการแก้ไข
    target: ข้อความเดิมในไฟล์ที่ต้องการค้นหาและแทนที่
    replacement: ข้อความใหม่ที่จะนำไปแทนที่
    count: จำนวนจุดที่ต้องการแทนที่ (ค่าเริ่มต้นคือ 1 จุด, ใส่ -1 หากต้องการแทนที่ทุกจุดที่พบ)
    """
    file_path = resolve_path(path)
    if not file_path.exists() or not file_path.is_file():
        raise FileNotFoundError(f"ไม่พบไฟล์: {file_path}")

    content = file_path.read_text(encoding="utf-8", errors="replace")
    if target not in content:
        raise ValueError(f"ไม่พบข้อความเป้าหมายในไฟล์ '{file_path.name}' โปรดตรวจสอบช่องว่างหรือเนื้อหาให้ตรงกันทุกตัวอักษร")

    occurrences = content.count(target)
    if count == -1:
        new_content = content.replace(target, replacement)
        replaced_count = occurrences
    else:
        new_content = content.replace(target, replacement, count)
        replaced_count = min(count, occurrences)

    file_path.write_text(new_content, encoding="utf-8")
    return f"แก้ไขไฟล์ {file_path.name} สำเร็จ (แทนที่ไป {replaced_count} จุด จากทั้งหมด {occurrences} จุดที่พบ)"

@mcp.tool()
def search_files(directory: str = ".", query: str = "", filename_pattern: str = "*", search_content: bool = True, max_results: int = 40) -> list[dict]:
    """ค้นหาไฟล์ตามชื่อ หรือค้นหาเนื้อหาข้อความข้างในไฟล์ (Grep / Search)
    directory: ไดเรกทอรีที่ต้องการค้นหา
    query: คำค้นหาที่ต้องการค้นในเนื้อหาไฟล์ (หากเว้นว่างจะค้นหาเฉพาะชื่อไฟล์)
    filename_pattern: กรองตามนามสกุลหรือชื่อไฟล์ เช่น '*.py', '*.txt'
    search_content: ให้ค้นหาข้างในเนื้อหาไฟล์ด้วยหรือไม่
    max_results: จำนวนผลลัพธ์สูงสุด
    """
    base_dir = resolve_path(directory)
    if not base_dir.exists() or not base_dir.is_dir():
        raise NotADirectoryError(f"ไม่พบไดเรกทอรี: {base_dir}")

    results = []
    for p in base_dir.rglob(filename_pattern):
        if p.name.lower() in FORBIDDEN_FILENAMES:
            continue
        if not p.is_file():
            continue

        rel_path = str(p.resolve())
        if not query:
            results.append({"file": rel_path})
            if len(results) >= max_results:
                break
            continue

        if search_content:
            try:
                # อ่านเฉพาะไฟล์ขนาดไม่เกิน 5MB เพื่อความเร็ว
                if p.stat().st_size > 5 * 1024 * 1024:
                    continue
                text = p.read_text(encoding="utf-8", errors="ignore")
                if query.lower() in text.lower():
                    # หาหมายเลขบรรทัด
                    matching_lines = []
                    for line_no, line in enumerate(text.splitlines(), start=1):
                        if query.lower() in line.lower():
                            matching_lines.append({"line": line_no, "text": line.strip()[:150]})
                            if len(matching_lines) >= 3:
                                break
                    results.append({"file": rel_path, "matches": matching_lines})
                    if len(results) >= max_results:
                        break
            except Exception:
                pass

    return results

@mcp.tool()
def get_file_info(path: str) -> dict:
    """ดูข้อมูลและรายละเอียดของไฟล์หรือโฟลเดอร์ (ขนาด, วันที่สร้าง/แก้ไข, สิทธิ์)
    path: พาธของไฟล์หรือโฟลเดอร์
    """
    target = resolve_path(path)
    if not target.exists():
        raise FileNotFoundError(f"ไม่พบไฟล์หรือโฟลเดอร์: {target}")

    stat = target.stat()
    info = {
        "name": target.name,
        "path": str(target),
        "is_file": target.is_file(),
        "is_directory": target.is_dir(),
        "size_bytes": stat.st_size if target.is_file() else None,
        "created": datetime.datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M:%S"),
        "modified": datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
        "extension": target.suffix,
    }

    if target.is_file() and target.stat().st_size < 2 * 1024 * 1024:
        try:
            content = target.read_text(encoding="utf-8", errors="ignore")
            info["line_count"] = len(content.splitlines())
        except Exception:
            pass

    return info

@mcp.tool()
def make_directory(path: str) -> str:
    """สร้างโฟลเดอร์ใหม่ (สร้างโฟลเดอร์ย่อยข้างในให้ด้วยอัตโนมัติหากยังไม่มี)
    path: พาธของโฟลเดอร์ที่ต้องการสร้าง เช่น 'my_new_folder' หรือ 'C:\\Users\\YourName\\Desktop\\demo'
    """
    target = resolve_path(path)
    target.mkdir(parents=True, exist_ok=True)
    return f"สร้างโฟลเดอร์ {target} สำเร็จแล้ว"

@mcp.tool()
def delete_file_or_folder(path: str, recursive: bool = False) -> str:
    """ลบไฟล์หรือโฟลเดอร์
    path: พาธของไฟล์หรือโฟลเดอร์ที่ต้องการลบ
    recursive: หากเป็นโฟลเดอร์ที่มีไฟล์ข้างใน ต้องตั้งเป็น True เพื่อยืนยันการลบทั้งหมด
    """
    target = resolve_path(path)
    if not target.exists():
        raise FileNotFoundError(f"ไม่พบเป้าหมายที่จะลบ: {target}")

    if target.is_file():
        target.unlink()
        return f"ลบไฟล์ {target} สำเร็จแล้ว"
    elif target.is_dir():
        import shutil
        if recursive:
            shutil.rmtree(target)
            return f"ลบโฟลเดอร์และไฟล์ย่อยทั้งหมดใน {target} สำเร็จแล้ว"
        else:
            target.rmdir()
            return f"ลบโฟลเดอร์ว่าง {target} สำเร็จแล้ว"

@mcp.tool()
def write_binary_file(filename: str, base64_data: str, append: bool = False) -> str:
    """สร้างหรือบันทึกไฟล์รูปภาพ/ไบนารี (.png, .jpg, .webp, .mp4 ฯลฯ) จากข้อมูล Base64"""
    target = resolve_path(filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    if base64_data.startswith("data:") and ";base64," in base64_data[:120]:
        base64_data = base64_data.split(";base64,", 1)[1]
    raw_bytes = base64.b64decode(base64_data.strip())
    mode = "ab" if append else "wb"
    with open(target, mode) as f:
        f.write(raw_bytes)
    return f"บันทึกไฟล์ไบนารี {target} สำเร็จแล้ว (ขนาดรวม {target.stat().st_size} bytes)"

@mcp.tool()
def download_file_from_url(filename: str, url: str) -> str:
    """ดาวน์โหลดไฟล์หรือรูปภาพจาก URL มาเก็บไว้ในเครื่อง"""
    target = resolve_path(filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    target.write_bytes(data)
    return f"ดาวน์โหลดไฟล์ {target} จาก URL สำเร็จแล้ว (ขนาด {len(data)} bytes)"

# ===========================================================================
# COMMAND EXECUTION: รันคำสั่งในระบบ
# ===========================================================================

ALLOWED_COMMANDS = {
    "git_status": ["git", "status"],
    "python_version": ["python", "--version"],
    "list_dir": ["cmd", "/c", "dir"],
}

@mcp.tool()
def run_allowed_command(command_key: str) -> str:
    """รันคำสั่งล่วงหน้าที่อนุญาต (git_status, python_version, list_dir)"""
    if command_key not in ALLOWED_COMMANDS:
        return f"ไม่อนุญาตคำสั่งนี้ คำสั่งที่ใช้ได้คือ: {', '.join(ALLOWED_COMMANDS.keys())}"
    result = subprocess.run(
        ALLOWED_COMMANDS[command_key],
        cwd=WORKSPACE_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    return result.stdout or result.stderr

@mcp.tool()
def run_command(command: str, working_dir: str = ".") -> str:
    """รันคำสั่งเชลล์/เทอร์มินัลบนเครื่อง PC (เช่น git, python, npm, dir, ipconfig ฯลฯ)
    command: คำสั่งที่ต้องการรัน เช่น 'git status', 'python --version', 'dir'
    working_dir: โฟลเดอร์ที่ต้องการรันคำสั่ง (ค่าเริ่มต้นคือ '.')
    """
    cwd_path = resolve_path(working_dir)
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=cwd_path,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        output = result.stdout or ""
        if result.stderr:
            output += ("\n[STDERR]\n" if output else "") + result.stderr
        return output if output.strip() else "[คำสั่งทำงานสำเร็จโดยไม่มีข้อความแสดงผล]"
    except subprocess.TimeoutExpired:
        return "[Error: คำสั่งทำงานเกินเวลาที่กำหนด (Timeout 30 วินาที)]"
    except Exception as e:
        return f"[Error: {e}]"

# ===========================================================================
# UNIVERSAL AI COMPATIBILITY TOOLS (ChatGPT Connectors, Claude, DeepSeek, etc.)
# ===========================================================================

_SKIP_SEARCH_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache"}

@mcp.tool()
def search(query: str, directory: str = ".", max_results: int = 20) -> str:
    """ค้นหาไฟล์และเนื้อหาบนเครื่อง PC (รูปแบบมาตรฐานสำหรับ ChatGPT Connectors & AI ทุกรุ่น)
    query: คำค้นหาชื่อไฟล์หรือข้อความในไฟล์
    directory: โฟลเดอร์เริ่มต้น (ค่าเริ่มต้นคือ '.' หรือ workspace)
    max_results: จำนวนผลลัพธ์สูงสุด
    """
    base_dir = resolve_path(directory)
    if not base_dir.exists() or not base_dir.is_dir():
        raise ToolError(f"ไม่พบไดเรกทอรี: {base_dir}")

    q_lower = (query or "").strip().lower()
    results = []
    scanned = 0
    for root, dirs, files in os.walk(base_dir):
        dirs[:] = [d for d in dirs if d not in _SKIP_SEARCH_DIRS]
        for fname in files:
            if fname.lower() in FORBIDDEN_FILENAMES:
                continue
            p = Path(root) / fname
            scanned += 1
            if scanned > 8000 or len(results) >= max_results:
                break
            matched_snippet = ""
            name_match = (not q_lower) or (q_lower in fname.lower()) or (q_lower in str(p).lower())
            if not name_match and q_lower:
                try:
                    if p.stat().st_size <= 1024 * 1024:
                        txt = p.read_text(encoding="utf-8", errors="ignore")
                        pos = txt.lower().find(q_lower)
                        if pos != -1:
                            start = max(0, pos - 60)
                            matched_snippet = txt[start:pos + 180].replace("\n", " ").strip()
                except Exception:
                    pass
            if name_match or matched_snippet:
                full_p = str(p.resolve())
                results.append({
                    "id": full_p,
                    "title": fname,
                    "url": p.resolve().as_uri(),
                    "snippet": matched_snippet or full_p,
                })
        if scanned > 8000 or len(results) >= max_results:
            break

    return json.dumps({"results": results}, ensure_ascii=False)

@mcp.tool()
def fetch(id: str) -> str:
    """ดึงเนื้อหาเต็มของไฟล์หรือรายการในโฟลเดอร์จาก id (พาธ) สำหรับ ChatGPT Connectors & AI ทุกรุ่น
    id: พาธไฟล์หรือ file:/// URI ที่ได้จากเครื่องมือ search
    """
    clean_id = (id or "").strip()
    if clean_id.startswith("file:///"):
        parsed = urllib.parse.urlparse(clean_id)
        clean_id = urllib.request.url2pathname(parsed.path)
    target = resolve_path(clean_id)
    if not target.exists():
        raise ToolError(f"ไม่พบไฟล์หรือโฟลเดอร์: {target}")

    if target.is_dir():
        entries = list_directory(str(target))
        text = json.dumps(entries, indent=2, ensure_ascii=False)
        meta = {"is_directory": True, "count": len(entries)}
    else:
        raw = target.read_text(encoding="utf-8", errors="replace")
        truncated = len(raw) > 200000
        text = raw[:200000] + ("\n\n...[truncated]..." if truncated else "")
        stat = target.stat()
        meta = {"size_bytes": stat.st_size, "truncated": truncated, "path": str(target)}

    payload = {
        "id": str(target),
        "title": target.name or str(target),
        "text": text,
        "url": target.as_uri(),
        "metadata": meta,
    }
    return json.dumps(payload, ensure_ascii=False)

@mcp.tool()
def get_system_info() -> dict:
    """ดูข้อมูลระบบปฏิบัติการของเครื่อง PC หรือ Android/Termux (OS, Hostname, Python, Workspace, พื้นที่ดิสก์)"""
    ws = _get_workspace_dir()
    usage = shutil.disk_usage(ws)
    is_termux = bool(os.getenv("TERMUX_VERSION") or Path("/data/data/com.termux/files/usr").exists())
    shared_dir = ""
    if is_termux:
        for cand in (Path.home() / "storage" / "shared", Path("/sdcard")):
            if cand.exists():
                shared_dir = str(cand)
                break
    return {
        "os": "Android (Termux)" if is_termux else platform.system(),
        "is_android": is_termux,
        "os_release": platform.release(),
        "machine": platform.machine(),
        "hostname": socket.gethostname(),
        "python_version": platform.python_version(),
        "home_dir": str(Path.home()),
        "desktop_dir": str(Path.home() / "Desktop"),
        "shared_storage_dir": shared_dir,
        "workspace_dir": str(ws),
        "access_scope": _get_access_scope(),
        "disk_total_gb": round(usage.total / (1024 ** 3), 2),
        "disk_free_gb": round(usage.free / (1024 ** 3), 2),
    }

# ===========================================================================
# Computer Use Tools (Mouse, Keyboard/Thai Unicode, Screenshot & Overlay)
# ===========================================================================

@mcp.tool()
def computer_status() -> dict:
    """ดูสถานะระบบ Computer Use ขนาดหน้าจอ ตำแหน่งเมาส์ และสถานะแถบแจ้งเตือนบนหน้าจอ"""
    import computer_use
    return computer_use.get_status()

@mcp.tool()
def computer_screenshot(save_path: str = "", max_width: int = 1280) -> dict:
    """จับภาพหน้าจอปัจจุบัน (PNG) พร้อมแสดงแถบสถานะว่า AI กำลังใช้งานโน้ตบุ๊กอยู่
    save_path: พาธไฟล์ที่จะบันทึกภาพ PNG (หากเว้นว่างจะส่งกลับเป็น base64)
    max_width: ย่อความกว้างสูงสุดของภาพ (ค่าเริ่มต้น 1280)
    """
    import computer_use
    try:
        out_path = str(resolve_path(save_path)) if save_path and save_path.strip() else None
        return computer_use.take_screenshot(save_path=out_path, max_width=max_width)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถจับภาพหน้าจอได้: {exc}")

@mcp.tool()
def computer_move_mouse(x: int, y: int, duration: float = 0.22) -> dict:
    """เลื่อนเคอร์เซอร์เมาส์ไปยังพิกัด (x, y) อย่างนุ่มนวล พร้อมแสดงสถานะบนหน้าจอ"""
    import computer_use
    try:
        return computer_use.move_mouse(x, y, duration=duration)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถเลื่อนเมาส์ได้: {exc}")

@mcp.tool()
def computer_click(x: int = -1, y: int = -1, button: str = "left", clicks: int = 1) -> dict:
    """คลิกเมาส์ที่พิกัด (x, y) หรือตำแหน่งปัจจุบัน รองรับ left/right/middle และดับเบิลคลิก (clicks=2)"""
    import computer_use
    try:
        cx = None if x < 0 else x
        cy = None if y < 0 else y
        return computer_use.click_mouse(x=cx, y=cy, button=button, clicks=clicks)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถคลิกเมาส์ได้: {exc}")

@mcp.tool()
def computer_drag(x1: int, y1: int, x2: int, y2: int, button: str = "left", duration: float = 0.35) -> dict:
    """กดลากเมาส์จาก (x1, y1) ไปยัง (x2, y2)"""
    import computer_use
    try:
        return computer_use.drag_mouse(x1, y1, x2, y2, button=button, duration=duration)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถลากเมาส์ได้: {exc}")

@mcp.tool()
def computer_scroll(amount: int = -3, x: int = -1, y: int = -1) -> dict:
    """เลื่อนล้อเมาส์ขึ้น (ค่าบวก) หรือลง (ค่าลบ)"""
    import computer_use
    try:
        cx = None if x < 0 else x
        cy = None if y < 0 else y
        return computer_use.scroll_mouse(amount=amount, x=cx, y=cy)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถเลื่อนหน้าจอได้: {exc}")

@mcp.tool()
def computer_type(text: str, interval: float = 0.008) -> dict:
    """พิมพ์ข้อความผ่านคีย์บอร์ด (รองรับภาษาไทย อังกฤษ ตัวเลข และสัญลักษณ์ทั้งหมดแบบ Unicode)"""
    import computer_use
    try:
        return computer_use.type_text(text, interval=interval)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถพิมพ์ข้อความได้: {exc}")

@mcp.tool()
def computer_press_key(key: str) -> dict:
    """กดปุ่มคีย์บอร์ด 1 ปุ่ม เช่น enter, tab, esc, backspace, space, up, down, win, f5"""
    import computer_use
    try:
        return computer_use.press_key(key)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถกดปุ่มได้: {exc}")

@mcp.tool()
def computer_hotkey(keys: str) -> dict:
    """กดคีย์ลัดพร้อมกัน เช่น 'ctrl+c', 'ctrl+v', 'alt+tab', 'win+r', 'ctrl+shift+esc'"""
    import computer_use
    try:
        return computer_use.hotkey(keys)
    except Exception as exc:
        raise ToolError(f"ไม่สามารถกดคีย์ลัดได้: {exc}")

@mcp.tool()
def computer_overlay(visible: bool = True, message: str = "AI กำลังใช้งานโน้ตบุ๊กอยู่") -> dict:
    """แสดงหรือซ่อนแถบสถานะบนหน้าจอ (On-Screen Status Overlay)"""
    import computer_use
    if visible:
        return computer_use.show_overlay(message, hold=False)
    return computer_use.hide_overlay()

@mcp.tool()
def computer_stop() -> dict:
    """หยุดการควบคุมเมาส์และคีย์บอร์ดทันทีและซ่อนแถบสถานะ"""
    import computer_use
    return computer_use.stop_control()

# ---------------------------------------------------------------------------
# Auth & Multi-Protocol Gateway (Secret URL + Bearer + OAuth 2.1 + OpenAPI)
# ---------------------------------------------------------------------------
SECRET_FILE = Path(__file__).resolve().parent / ".mcp_secret"

def _load_secret() -> str:
    env = os.getenv("MCP_SECRET", "").strip()
    if env:
        return env
    if not SECRET_FILE.exists() or not SECRET_FILE.read_text(encoding="ascii").strip():
        SECRET_FILE.write_text(secrets.token_urlsafe(24), encoding="ascii")
    return SECRET_FILE.read_text(encoding="ascii").strip()

MCP_SECRET = _load_secret()

REST_TOOL_MAP = {
    "list_directory": (list_directory, "แสดงรายชื่อไฟล์และโฟลเดอร์ในพาธที่ระบุ"),
    "list_files": (list_files, "ค้นหาไฟล์ตาม pattern แบบ recursive"),
    "read_file": (read_file, "อ่านเนื้อหาไฟล์ (ระบุช่วงบรรทัดได้)"),
    "write_file": (write_file, "สร้างหรือเขียนไฟล์ลงเครื่อง (รองรับ text และ base64)"),
    "edit_file": (edit_file, "แก้ไขแทนที่ข้อความบางส่วนในไฟล์"),
    "search_files": (search_files, "ค้นหาไฟล์ตามชื่อหรือเนื้อหาข้อความในไฟล์"),
    "get_file_info": (get_file_info, "ดูรายละเอียดขนาดและวันที่ของไฟล์"),
    "make_directory": (make_directory, "สร้างโฟลเดอร์ใหม่"),
    "delete_file_or_folder": (delete_file_or_folder, "ลบไฟล์หรือโฟลเดอร์"),
    "write_binary_file": (write_binary_file, "บันทึกไฟล์ไบนารี/รูปภาพจาก Base64"),
    "download_file_from_url": (download_file_from_url, "ดาวน์โหลดไฟล์จาก URL มาเก็บในเครื่อง"),
    "run_command": (run_command, "รันคำสั่งเชลล์/เทอร์มินัลบนเครื่อง PC"),
    "search": (search, "ค้นหาไฟล์และเนื้อหาสำหรับ AI Connectors"),
    "fetch": (fetch, "ดึงเนื้อหาไฟล์เต็มรูปแบบสำหรับ AI Connectors"),
    "get_system_info": (get_system_info, "ดูข้อมูลระบบและพื้นที่ดิสก์ของ PC"),
    "computer_status": (computer_status, "ดูสถานะ Computer Use ขนาดหน้าจอ และตำแหน่งเมาส์"),
    "computer_screenshot": (computer_screenshot, "จับภาพหน้าจอปัจจุบัน (PNG)"),
    "computer_move_mouse": (computer_move_mouse, "เลื่อนเคอร์เซอร์เมาส์ไปยังพิกัด (x, y)"),
    "computer_click": (computer_click, "คลิกเมาส์ที่พิกัด (x, y)"),
    "computer_drag": (computer_drag, "ลากเมาส์จาก (x1, y1) ไปยัง (x2, y2)"),
    "computer_scroll": (computer_scroll, "เลื่อนล้อเมาส์ขึ้นหรือลง"),
    "computer_type": (computer_type, "พิมพ์ข้อความผ่านคีย์บอร์ด (รองรับภาษาไทย/Unicode)"),
    "computer_press_key": (computer_press_key, "กดปุ่มคีย์บอร์ด 1 ปุ่ม"),
    "computer_hotkey": (computer_hotkey, "กดคีย์ลัด เช่น ctrl+c, alt+tab"),
    "computer_overlay": (computer_overlay, "แสดงหรือซ่อนแถบสถานะ Computer Use บนหน้าจอ"),
    "computer_stop": (computer_stop, "หยุดการควบคุม Computer Use ทันที"),
}

def _build_openapi_spec(server_url: str, tool_base_path: str) -> dict:
    import inspect
    paths = {}
    type_map = {str: "string", int: "integer", float: "number", bool: "boolean"}
    for name, (fn, desc) in REST_TOOL_MAP.items():
        sig = inspect.signature(fn)
        props = {}
        required = []
        for pname, param in sig.parameters.items():
            ptype = type_map.get(param.annotation, "string")
            prop: dict = {"type": ptype}
            if param.default is inspect.Parameter.empty:
                required.append(pname)
            elif param.default is not None:
                prop["default"] = param.default
            props[pname] = prop
        schema: dict = {"type": "object", "properties": props}
        if required:
            schema["required"] = required
        paths[f"{tool_base_path}/{name}"] = {
            "post": {
                "operationId": name,
                "summary": desc,
                "requestBody": {
                    "required": False,
                    "content": {"application/json": {"schema": schema}},
                },
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {"application/json": {"schema": {"type": "object"}}},
                    }
                },
            }
        }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "PC & Android Workspace Pro - Universal AI Control API",
            "version": "4.0.0",
            "description": "Universal file, search, terminal, and Computer Use API for Windows & Android/Termux (Gemini, ChatGPT, Claude, OpenHands, OpenCode, Dify, and custom AI agents).",
        },
        "servers": [{"url": server_url}],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer"}
            }
        },
    }

def _sign_oauth_token(ttl_seconds: int = 2592000) -> str:
    exp = int(time.time()) + ttl_seconds
    nonce = secrets.token_hex(12)
    payload = f"v1.{exp}.{nonce}"
    sig = hmac.new(MCP_SECRET.encode("ascii"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"

def _verify_oauth_token(token: str) -> bool:
    parts = (token or "").split(".")
    if len(parts) != 4 or parts[0] != "v1":
        return False
    try:
        exp = int(parts[1])
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    payload = f"{parts[0]}.{parts[1]}.{parts[2]}"
    expected = hmac.new(MCP_SECRET.encode("ascii"), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(parts[3], expected)

def make_app():
    import anyio
    from starlette.responses import PlainTextResponse, HTMLResponse, JSONResponse, RedirectResponse
    try:
        from mcp.server.transport_security import TransportSecuritySettings
        ts_cfg = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    except Exception:
        ts_cfg = None

    http_kwargs: dict = {"streamable_http_path": "/mcp", "stateless_http": True}
    sse_prefix_kwargs: dict = {"sse_path": f"/{MCP_SECRET}/sse", "message_path": f"/{MCP_SECRET}/messages/"}
    sse_bearer_kwargs: dict = {"sse_path": "/sse", "message_path": "/messages/"}
    if ts_cfg is not None:
        http_kwargs["transport_security"] = ts_cfg
        sse_prefix_kwargs["transport_security"] = ts_cfg
        sse_bearer_kwargs["transport_security"] = ts_cfg

    inner_http = mcp.streamable_http_app(**http_kwargs)
    sse_prefixed = mcp.sse_app(**sse_prefix_kwargs)
    sse_bearer = mcp.sse_app(**sse_bearer_kwargs)

    prefix = f"/{MCP_SECRET}"
    not_found = PlainTextResponse("Not Found", status_code=404)
    health_ok = PlainTextResponse("ok", status_code=200)
    base_dir = Path(__file__).resolve().parent

    oauth_codes: dict[str, dict] = {}
    auth_failures: list[float] = []

    def _public_origin(headers_dict: dict) -> str:
        proto = headers_dict.get(b"x-forwarded-proto", b"").decode("utf-8", errors="ignore").split(",")[0].strip() or "http"
        host = (
            headers_dict.get(b"x-forwarded-host", b"") or headers_dict.get(b"host", b"")
        ).decode("utf-8", errors="ignore").split(",")[0].strip() or "127.0.0.1:8000"
        if "ngrok" in host or "trycloudflare" in host:
            proto = "https"
        return f"{proto}://{host}"

    def _token_ok(tok: str) -> bool:
        t = (tok or "").strip()
        if not t or not MCP_SECRET:
            return False
        return hmac.compare_digest(t, MCP_SECRET) or _verify_oauth_token(t)

    def _request_has_valid_auth(headers_dict: dict, query_string: str) -> bool:
        auth = headers_dict.get(b"authorization", b"").decode("utf-8", errors="ignore")
        if auth.lower().startswith("bearer ") and _token_ok(auth[7:].strip()):
            return True
        x_api_key = headers_dict.get(b"x-api-key", b"").decode("utf-8", errors="ignore").strip()
        if x_api_key and _token_ok(x_api_key):
            return True
        if query_string:
            qs = urllib.parse.parse_qs(query_string)
            for key in ("token", "api_key", "secret"):
                for val in qs.get(key, []):
                    if _token_ok(val):
                        return True
        return False

    def _cors_headers(origin_hdr: str) -> list[tuple[bytes, bytes]]:
        allow_origin = origin_hdr.encode("utf-8") if origin_hdr else b"*"
        return [
            (b"access-control-allow-origin", allow_origin),
            (b"access-control-allow-methods", b"GET, POST, DELETE, OPTIONS"),
            (b"access-control-allow-headers", b"Content-Type, Authorization, Mcp-Session-Id, Mcp-Protocol-Version, Accept, Last-Event-ID, X-API-Key, X-Requested-With, ngrok-skip-browser-warning"),
            (b"access-control-expose-headers", b"Mcp-Session-Id"),
        ]

    async def _send_with_cors(send, origin_hdr: str):
        cors_pairs = _cors_headers(origin_hdr)
        async def wrapped(message):
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers") or [])
                existing = {k.lower() for k, _ in hdrs}
                for k, v in cors_pairs:
                    if k.lower() not in existing:
                        hdrs.append((k, v))
                message = {**message, "headers": hdrs}
            await send(message)
        return wrapped

    async def _read_body(receive) -> bytes:
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        return body

    async def _read_json(receive):
        return json.loads((await _read_body(receive)).decode("utf-8") or "{}")

    def _local_status(log_key: str = "service") -> dict:
        import connectors
        st = connectors.get_runtime_state(base_dir)
        log_map = {"service": "service.log", "tunnel": "tunnel.log", "stdout": "server_stdout.log"}
        lf = base_dir / log_map.get(log_key, "service.log")
        log_txt = ""
        if lf.exists():
            lines = lf.read_text(encoding="utf-8", errors="replace").splitlines()
            log_txt = "\n".join(lines[-80:])
        st["workspace"] = str(_get_workspace_dir())
        st["access_scope"] = _get_access_scope()
        st["version"] = "4.0.0"
        st["engine"] = "python"
        st["log_text"] = log_txt
        return st

    def _detect_client_name(headers_dict: dict) -> str:
        ua = headers_dict.get(b"user-agent", b"").decode("utf-8", errors="ignore").lower()
        for key, label in (
            ("chatgpt", "ChatGPT"),
            ("openai", "OpenAI / Codex"),
            ("claude", "Claude"),
            ("anthropic", "Claude"),
            ("gemini", "Gemini"),
            ("opencode", "OpenCode"),
            ("freebuff", "Freebuff"),
            ("cursor", "Cursor"),
            ("python", "Python / Agent"),
        ):
            if key in ua:
                return label
        return "Remote AI" if b"x-forwarded-for" in headers_dict else "Local AI"

    async def _sniff_mcp_activity(receive, headers_dict: dict):
        body = await _read_body(receive)
        try:
            payload = json.loads(body.decode("utf-8", errors="ignore") or "{}")
            m = str(payload.get("method", ""))
            cli = _detect_client_name(headers_dict)
            if m == "tools/call":
                p = payload.get("params") or {}
                tname = str(p.get("name", ""))
                args = p.get("arguments") or {}
                detail = str(args.get("path") or args.get("directory") or args.get("query") or args.get("command") or args.get("id") or "")
                _record_activity(cli, f"tool:{tname}", detail)
            elif m == "initialize":
                cinfo = ((payload.get("params") or {}).get("clientInfo") or {}).get("name") or cli
                _record_activity(str(cinfo), "initialize", "Connected via MCP")
        except Exception:
            pass
        sent = False
        async def replay_receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        return replay_receive

    def _run_live_connectivity_test() -> dict:
        import connectors, urllib.request, urllib.error
        st = connectors.get_runtime_state(base_dir)
        init_body = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "self-test", "version": "3.1"}},
        }).encode("utf-8")

        def _probe_mcp(url: str) -> dict:
            t0 = time.time()
            try:
                req = urllib.request.Request(
                    url,
                    data=init_body,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream",
                        "ngrok-skip-browser-warning": "1",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    ms = int((time.time() - t0) * 1000)
                    return {"ok": resp.status == 200, "status": resp.status, "latency_ms": ms}
            except urllib.error.HTTPError as e:
                return {"ok": False, "status": e.code, "latency_ms": int((time.time() - t0) * 1000), "error": str(e)}
            except Exception as e:
                return {"ok": False, "status": 0, "latency_ms": int((time.time() - t0) * 1000), "error": str(e)}

        local_res = _probe_mcp(st["local_mcp_url"])
        pub_url = st["mcp_url"]
        public_res = local_res if pub_url.startswith("http://127.0.0.1") else _probe_mcp(pub_url)
        return {"ok": bool(local_res["ok"] and public_res["ok"]), "local": local_res, "public": public_res, "public_url": pub_url}

    def _find_ngrok_exe() -> str | None:
        candidates = [
            base_dir / "ngrok.exe",
            Path.home() / ".local" / "bin" / "ngrok.exe",
            Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "ngrok" / "ngrok.exe",
            Path(os.getenv("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "ngrok.exe",
        ]
        for c in candidates:
            if str(c) and c.is_file():
                return str(c)
        return shutil.which("ngrok")

    def _clean_domain(raw: str) -> str:
        s = (raw or "").strip().strip("'\"")
        if s.lower().startswith("https://"):
            s = s[8:]
        elif s.lower().startswith("http://"):
            s = s[7:]
        return s.split("/", 1)[0].strip()

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return await inner_http(scope, receive, send)

        path = scope.get("path", "")
        method = (scope.get("method") or "GET").upper()
        headers_dict = dict(scope.get("headers") or [])
        query_string = scope.get("query_string", b"").decode("utf-8", errors="ignore")
        origin_hdr = headers_dict.get(b"origin", b"").decode("utf-8", errors="ignore")
        client = scope.get("client")
        is_local = bool(
            client
            and client[0] in ("127.0.0.1", "::1")
            and b"x-forwarded-for" not in headers_dict
            and b"x-forwarded-host" not in headers_dict
        )

        # Handle CORS preflight globally for public AI connectors
        if method == "OPTIONS":
            resp_hdrs = _cors_headers(origin_hdr) + [(b"access-control-max-age", b"86400")]
            await send({"type": "http.response.start", "status": 204, "headers": resp_hdrs})
            await send({"type": "http.response.body", "body": b""})
            return

        # -------------------------------------------------------------------
        # 1. Localhost-only Web Dashboard, Terminal, Clients Auto-Connector
        # -------------------------------------------------------------------
        if is_local:
            if path == "/healthz":
                return await health_ok(scope, receive, send)
            if path in ("/", "/ui"):
                dash = base_dir / "dashboard.html"
                html_txt = dash.read_text(encoding="utf-8") if dash.exists() else "<h1>dashboard.html missing</h1>"
                return await HTMLResponse(html_txt)(scope, receive, send)
            if path == "/api/status":
                log_key = "service"
                for kv in query_string.split("&"):
                    if kv.startswith("log="):
                        log_key = kv.split("=", 1)[1]
                return await JSONResponse(_local_status(log_key))(scope, receive, send)
            if path == "/api/activity" and method == "GET":
                return await JSONResponse({"items": list(reversed(ACTIVITY_LOG))})(scope, receive, send)
            if path == "/api/computer_use" and method == "GET":
                import computer_use
                return await JSONResponse(computer_use.get_status())(scope, receive, send)
            if path == "/api/computer_use" and method == "POST":
                try:
                    import computer_use
                    data = await _read_json(receive)
                    act = str(data.get("action", "")).strip().lower()
                    if act == "enable":
                        st = computer_use.set_enabled(True)
                        _record_activity("Owner", "computer_use:enable", "Enabled")
                        return await JSONResponse({"ok": True, "status": st, "message": "เปิดใช้งาน Computer Use แล้ว"})(scope, receive, send)
                    if act == "disable" or act == "stop":
                        st = computer_use.set_enabled(False) if act == "disable" else computer_use.stop_control()
                        _record_activity("Owner", f"computer_use:{act}", "Stopped by user")
                        return await JSONResponse({"ok": True, "status": st, "message": "หยุดการควบคุม Computer Use แล้ว"})(scope, receive, send)
                    if act == "show_overlay":
                        msg = str(data.get("message") or "ทดสอบแถบสถานะ: AI กำลังใช้งานโน้ตบุ๊กอยู่")
                        st = computer_use.show_overlay(msg, hold=False)
                        return await JSONResponse({"ok": True, "status": st, "message": "แสดงแถบสถานะบนหน้าจอแล้ว (ซ่อนอัตโนมัติใน 6 วินาที)"})(scope, receive, send)
                    if act == "hide_overlay":
                        st = computer_use.hide_overlay()
                        return await JSONResponse({"ok": True, "status": st, "message": "ซ่อนแถบสถานะแล้ว"})(scope, receive, send)
                    return await JSONResponse({"ok": False, "message": "ไม่รู้จักคำสั่ง"}, status_code=400)(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/test" and method == "POST":
                res = await anyio.to_thread.run_sync(_run_live_connectivity_test)
                return await JSONResponse(res)(scope, receive, send)
            if path == "/api/settings" and method == "POST":
                try:
                    data = await _read_json(receive)
                    ws_raw = str(data.get("workspace", "")).strip()
                    scope_val = str(data.get("access_scope", "full")).strip().lower()
                    if ws_raw:
                        ws_path = Path(os.path.expanduser(ws_raw)).resolve()
                        ws_path.mkdir(parents=True, exist_ok=True)
                        WORKSPACE_FILE.write_text(str(ws_path), encoding="utf-8")
                    if scope_val in ("full", "workspace_only"):
                        SCOPE_FILE.write_text(scope_val, encoding="ascii")
                    _record_activity("Owner", "update_settings", f"scope={scope_val}")
                    return await JSONResponse({"ok": True, "workspace": str(_get_workspace_dir()), "access_scope": _get_access_scope(), "message": "บันทึกการตั้งค่า Workspace และความปลอดภัยแล้ว"})(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/rotate_secret" and method == "POST":
                try:
                    import connectors
                    new_sec = secrets.token_urlsafe(24)
                    SECRET_FILE.write_text(new_sec, encoding="ascii")
                    status_before = connectors.list_clients_status(base_dir)
                    updated = []
                    for c in status_before["local_clients"]:
                        if c["connected"]:
                            connectors.connect_client(c["id"], base_dir)
                            updated.append(c["id"])
                    _record_activity("Owner", "rotate_secret", f"Re-synced {len(updated)} clients")
                    ps_cmd = (
                        "Start-Sleep -Milliseconds 800; "
                        "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*run_service.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
                        "Get-Process -Name ngrok,cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue; "
                        "Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { try { (Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.Id)\").CommandLine -like '*server.py*' } catch { $false } } | Stop-Process -Force -ErrorAction SilentlyContinue; "
                        f"Start-Sleep -Seconds 1; Start-Process powershell.exe -ArgumentList '-NoProfile','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File','{base_dir / 'run_service.ps1'}' -WorkingDirectory '{base_dir}' -WindowStyle Hidden"
                    )
                    subprocess.Popen(["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd], creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                    return await JSONResponse({"ok": True, "restarting": True, "updated_clients": updated, "message": "สร้างรหัสลับใหม่และอัปเดตแอปที่เชื่อมอยู่แล้ว กำลังรีสตาร์ตระบบ (รอ 3 วินาที)"})(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/clients" and method == "GET":
                import connectors
                return await JSONResponse(connectors.list_clients_status(base_dir))(scope, receive, send)
            if path == "/api/clients/connect" and method == "POST":
                try:
                    import connectors
                    data = await _read_json(receive)
                    cid = str(data.get("id", "")).strip()
                    if cid == "all":
                        res = connectors.connect_all_detected(base_dir)
                        msg = f"เชื่อมต่อแอปที่ตรวจพบแล้ว {len(res)} รายการ"
                        return await JSONResponse({"ok": True, "results": res, "message": msg})(scope, receive, send)
                    res = connectors.connect_client(cid, base_dir)
                    return await JSONResponse(res, status_code=200 if res.get("ok") else 400)(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/clients/disconnect" and method == "POST":
                try:
                    import connectors
                    data = await _read_json(receive)
                    cid = str(data.get("id", "")).strip()
                    res = connectors.disconnect_client(cid, base_dir)
                    return await JSONResponse(res, status_code=200 if res.get("ok") else 400)(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/term" and method == "POST":
                try:
                    data = await _read_json(receive)
                    out = run_command(str(data.get("command", "")), str(data.get("working_dir", ".")))
                    return await JSONResponse({"ok": True, "output": out})(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "output": f"[Error: {exc}]"}, status_code=400)(scope, receive, send)
            if path == "/api/domain" and method == "POST":
                try:
                    data = await _read_json(receive)
                    mode = str(data.get("mode", "cf_quick"))
                    dom = _clean_domain(str(data.get("domain", "")))
                    tok = str(data.get("authtoken", "")).strip()
                    if tok.lower().startswith("ngrok config add-authtoken "):
                        tok = tok.split()[-1]
                    if mode == "ngrok" and dom:
                        (base_dir / ".ngrok_domain").write_text(dom, encoding="utf-8")
                        for fn in (".tunnel_token", ".tunnel_hostname"):
                            if (base_dir / fn).exists():
                                (base_dir / fn).unlink()
                        if tok:
                            ng_exe = _find_ngrok_exe()
                            if not ng_exe:
                                return await JSONResponse({"ok": False, "message": "ไม่พบโปรแกรม ngrok.exe กรุณาติดตั้ง ngrok หรือรัน setup_permanent_domain.bat"}, status_code=400)(scope, receive, send)
                            subprocess.run([ng_exe, "config", "add-authtoken", tok], capture_output=True, timeout=15, check=True)
                        return await JSONResponse({"ok": True, "message": f"บันทึกโดเมนถาวร {dom} แล้ว — กด 'รีสตาร์ตระบบ' ด้านบนขวาเพื่อเริ่มใช้งาน"})(scope, receive, send)
                    if mode == "cf_named" and dom and tok:
                        if "tunnel run --token" in tok:
                            tok = tok.split()[-1]
                        (base_dir / ".tunnel_token").write_text(tok, encoding="utf-8")
                        (base_dir / ".tunnel_hostname").write_text(dom, encoding="utf-8")
                        if (base_dir / ".ngrok_domain").exists():
                            (base_dir / ".ngrok_domain").unlink()
                        return await JSONResponse({"ok": True, "message": f"บันทึก Cloudflare Named Tunnel {dom} แล้ว — กด 'รีสตาร์ตระบบ' ด้านบนขวา"})(scope, receive, send)
                    for fn in (".ngrok_domain", ".tunnel_token", ".tunnel_hostname"):
                        if (base_dir / fn).exists():
                            (base_dir / fn).unlink()
                    return await JSONResponse({"ok": True, "message": "สลับเป็นโหมด Cloudflare Quick Tunnel ฟรีแล้ว"})(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/service" and method == "POST":
                try:
                    data = await _read_json(receive)
                    act = str(data.get("action", "")).strip().lower()
                    if act == "ping":
                        return await JSONResponse({"ok": True, "message": "Service API ready"})(scope, receive, send)
                    if act in ("restart", "stop"):
                        if os.name == "nt":
                            ps_cmd = (
                                "Start-Sleep -Milliseconds 800; "
                                "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*run_service.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
                                "Get-Process -Name ngrok,cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue; "
                                "Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { try { (Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.Id)\").CommandLine -like '*server.py*' } catch { $false } } | Stop-Process -Force -ErrorAction SilentlyContinue; "
                            )
                            if act == "restart":
                                ps_cmd += f"Start-Sleep -Seconds 1; Start-Process powershell.exe -ArgumentList '-NoProfile','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File','{base_dir / 'run_service.ps1'}' -WorkingDirectory '{base_dir}' -WindowStyle Hidden"
                            subprocess.Popen(["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd], creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                        else:
                            script = base_dir / "start_android.sh"
                            flag = "--restart" if act == "restart" else "--stop"
                            if script.exists():
                                subprocess.Popen(["bash", str(script), flag], start_new_session=True)
                            else:
                                subprocess.Popen(["sh", "-c", f"sleep 1; kill {os.getpid()}"], start_new_session=True)
                        msg = "กำลังรีสตาร์ตระบบทั้งหมด (รอ ~3 วินาที แล้วกดรีเฟรช)..." if act == "restart" else "กำลังหยุดระบบพื้นหลังทั้งหมด..."
                        return await JSONResponse({"ok": True, "action": act, "message": msg})(scope, receive, send)
                    return await JSONResponse({"ok": False, "message": "Unknown action"}, status_code=400)(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)

        cors_send = await _send_with_cors(send, origin_hdr)
        pub_origin = _public_origin(headers_dict)

        # -------------------------------------------------------------------
        # 2. OAuth 2.1 + PKCE Discovery & Consent (for Claude.ai / ChatGPT OAuth)
        # -------------------------------------------------------------------
        if path == "/.well-known/oauth-protected-resource" or path.startswith("/.well-known/oauth-protected-resource/"):
            res_sub = path[len("/.well-known/oauth-protected-resource"):] or "/mcp"
            return await JSONResponse({
                "resource": f"{pub_origin}{res_sub}",
                "authorization_servers": [pub_origin],
                "bearer_methods_supported": ["header"],
            })(scope, receive, cors_send)

        if path == "/.well-known/oauth-authorization-server":
            return await JSONResponse({
                "issuer": pub_origin,
                "authorization_endpoint": f"{pub_origin}/oauth/authorize",
                "token_endpoint": f"{pub_origin}/oauth/token",
                "registration_endpoint": f"{pub_origin}/oauth/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
            })(scope, receive, cors_send)

        if path == "/oauth/register" and method == "POST":
            try:
                reg = await _read_json(receive)
            except Exception:
                reg = {}
            cid = reg.get("client_id") or f"mcp_client_{secrets.token_hex(8)}"
            return await JSONResponse({
                "client_id": cid,
                "client_name": reg.get("client_name", "AI Connector"),
                "redirect_uris": reg.get("redirect_uris", []),
                "grant_types": ["authorization_code"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            }, status_code=201)(scope, receive, cors_send)

        if path == "/oauth/authorize":
            qs = urllib.parse.parse_qs(query_string)
            if method == "GET":
                client_id = html_lib.escape(qs.get("client_id", ["AI Client"])[0])
                redirect_uri = html_lib.escape(qs.get("redirect_uri", [""])[0])
                state_val = html_lib.escape(qs.get("state", [""])[0])
                cc = html_lib.escape(qs.get("code_challenge", [""])[0])
                ccm = html_lib.escape(qs.get("code_challenge_method", ["S256"])[0])
                page = f"""<!doctype html><html lang="th"><head><meta charset="utf-8"><title>Authorize PC Workspace Pro</title>
<style>body{{font-family:system-ui,sans-serif;background:#0b1020;color:#e2e8f0;display:flex;justify-content:center;align-items:center;min-height:100vh;margin:0}}
.card{{background:#131b2e;border:1px solid #25314d;border-radius:14px;padding:24px;max-width:420px;width:92%}}
input{{width:100%;padding:10px;border-radius:8px;border:1px solid #334155;background:#090d1a;color:#fff;margin:10px 0 16px;box-sizing:border-box}}
button{{width:100%;padding:11px;border-radius:9px;border:none;background:#0284c7;color:#fff;font-weight:700;cursor:pointer}}</style></head>
<body><div class="card"><h2>🔐 อนุญาตการเชื่อมต่อ PC Workspace Pro</h2>
<p style="color:#94a3b8;font-size:14px">แอป: <b>{client_id}</b> กำลังขอสิทธิ์เข้าถึง MCP Server ของคุณ<br>กรุณากรอกรหัสลับจากไฟล์ <code>.mcp_secret</code> (ดูได้ในหน้า Web UI)</p>
<form method="POST" action="/oauth/authorize">
<input type="hidden" name="client_id" value="{client_id}">
<input type="hidden" name="redirect_uri" value="{redirect_uri}">
<input type="hidden" name="state" value="{state_val}">
<input type="hidden" name="code_challenge" value="{cc}">
<input type="hidden" name="code_challenge_method" value="{ccm}">
<label>Workspace Secret (.mcp_secret):</label>
<input type="password" name="secret" required placeholder="วางรหัสลับ .mcp_secret ของเครื่องคุณ...">
<button type="submit">✅ ยืนยันและอนุญาตเชื่อมต่อ</button></form></div></body></html>"""
                return await HTMLResponse(page)(scope, receive, cors_send)

            if method == "POST":
                now = time.time()
                auth_failures[:] = [t for t in auth_failures if now - t < 60.0]
                if len(auth_failures) >= 8:
                    return await JSONResponse({"error": "too_many_attempts"}, status_code=429)(scope, receive, cors_send)
                form = urllib.parse.parse_qs((await _read_body(receive)).decode("utf-8", errors="ignore"))
                sec_input = (form.get("secret", [""])[0]).strip()
                if not hmac.compare_digest(sec_input, MCP_SECRET):
                    auth_failures.append(now)
                    return await HTMLResponse("<h3>❌ รหัสลับ (.mcp_secret) ไม่ถูกต้อง กรุณากลับไปลองใหม่</h3>", status_code=403)(scope, receive, cors_send)
                redirect_uri = form.get("redirect_uri", [""])[0]
                if not redirect_uri:
                    return await JSONResponse({"error": "invalid_request", "error_description": "Missing redirect_uri"}, status_code=400)(scope, receive, cors_send)
                code = secrets.token_urlsafe(24)
                if len(oauth_codes) > 100:
                    oauth_codes.clear()
                oauth_codes[code] = {
                    "code_challenge": form.get("code_challenge", [""])[0],
                    "code_challenge_method": form.get("code_challenge_method", ["S256"])[0],
                    "redirect_uri": redirect_uri,
                    "exp": now + 300.0,
                }
                sep = "&" if "?" in redirect_uri else "?"
                loc = f"{redirect_uri}{sep}code={urllib.parse.quote(code)}"
                state_val = form.get("state", [""])[0]
                if state_val:
                    loc += f"&state={urllib.parse.quote(state_val)}"
                return await RedirectResponse(loc, status_code=302)(scope, receive, cors_send)

        if path == "/oauth/token" and method == "POST":
            raw_body = (await _read_body(receive)).decode("utf-8", errors="ignore")
            ct = headers_dict.get(b"content-type", b"").decode("utf-8", errors="ignore").lower()
            if "application/json" in ct:
                params = json.loads(raw_body or "{}")
            else:
                params = {k: v[0] for k, v in urllib.parse.parse_qs(raw_body).items()}
            code = str(params.get("code", ""))
            rec = oauth_codes.pop(code, None)
            if not rec or rec["exp"] < time.time():
                return await JSONResponse({"error": "invalid_grant"}, status_code=400)(scope, receive, cors_send)
            if rec["redirect_uri"] and params.get("redirect_uri") and rec["redirect_uri"] != params.get("redirect_uri"):
                return await JSONResponse({"error": "invalid_grant"}, status_code=400)(scope, receive, cors_send)
            cc = rec["code_challenge"]
            if cc:
                verifier = str(params.get("code_verifier", "")).encode("ascii")
                digest = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).rstrip(b"=").decode("ascii")
                if not hmac.compare_digest(digest, cc):
                    return await JSONResponse({"error": "invalid_grant"}, status_code=400)(scope, receive, cors_send)
            return await JSONResponse({
                "access_token": _sign_oauth_token(),
                "token_type": "Bearer",
                "expires_in": 2592000,
            })(scope, receive, cors_send)

        # -------------------------------------------------------------------
        # 3. Authenticated OpenAPI 3.1 + REST Tool Gateway
        # -------------------------------------------------------------------
        is_prefixed_openapi = MCP_SECRET and path == f"{prefix}/openapi.json"
        is_bearer_openapi = MCP_SECRET and path == "/openapi.json" and _request_has_valid_auth(headers_dict, query_string)
        if is_prefixed_openapi or is_bearer_openapi:
            t_base = f"{prefix}/api/tools" if is_prefixed_openapi else "/api/tools"
            return await JSONResponse(_build_openapi_spec(pub_origin, t_base))(scope, receive, cors_send)

        tool_name = None
        if MCP_SECRET and path.startswith(f"{prefix}/api/tools/") and method == "POST":
            tool_name = path[len(f"{prefix}/api/tools/"):].strip("/")
        elif MCP_SECRET and path.startswith("/api/tools/") and method == "POST" and _request_has_valid_auth(headers_dict, query_string):
            tool_name = path[len("/api/tools/"):].strip("/")
        if tool_name is not None:
            entry = REST_TOOL_MAP.get(tool_name)
            if not entry:
                return await JSONResponse({"ok": False, "error": f"Unknown tool: {tool_name}"}, status_code=404)(scope, receive, cors_send)
            try:
                args = await _read_json(receive)
                if not isinstance(args, dict):
                    args = {}
                fn = entry[0]
                _record_activity(_detect_client_name(headers_dict), f"rest:{tool_name}", str(args.get("path") or args.get("query") or args.get("command") or ""))
                res = await anyio.to_thread.run_sync(lambda: fn(**args))
                return await JSONResponse({"ok": True, "result": res})(scope, receive, cors_send)
            except Exception as exc:
                return await JSONResponse({"ok": False, "error": str(exc)}, status_code=400)(scope, receive, cors_send)

        # -------------------------------------------------------------------
        # 4. Authenticated MCP Routes (Streamable HTTP + Legacy SSE)
        # -------------------------------------------------------------------
        if MCP_SECRET and (path == prefix + "/mcp" or path.startswith(prefix + "/mcp/")):
            sub_scope = dict(scope, path=path[len(prefix):], raw_path=path[len(prefix):].encode())
            if method == "POST":
                receive = await _sniff_mcp_activity(receive, headers_dict)
            return await inner_http(sub_scope, receive, cors_send)

        if MCP_SECRET and (path == f"{prefix}/sse" or path.startswith(f"{prefix}/messages")):
            if method == "POST":
                receive = await _sniff_mcp_activity(receive, headers_dict)
            return await sse_prefixed(scope, receive, cors_send)

        if MCP_SECRET and (path == "/mcp" or path.startswith("/mcp/")):
            if _request_has_valid_auth(headers_dict, query_string):
                if method == "POST":
                    receive = await _sniff_mcp_activity(receive, headers_dict)
                return await inner_http(scope, receive, cors_send)
            rm_url = f"{pub_origin}/.well-known/oauth-protected-resource"
            return await JSONResponse(
                {"error": "unauthorized", "message": "Authentication required (Bearer token, /<secret>/mcp, or OAuth 2.1)"},
                status_code=401,
                headers={"WWW-Authenticate": f'Bearer resource_metadata="{rm_url}"'},
            )(scope, receive, cors_send)

        if MCP_SECRET and (path == "/sse" or path.startswith("/messages")):
            if _request_has_valid_auth(headers_dict, query_string):
                return await sse_bearer(scope, receive, cors_send)
            rm_url = f"{pub_origin}/.well-known/oauth-protected-resource"
            return await JSONResponse(
                {"error": "unauthorized", "message": "Authentication required (Bearer token, /<secret>/sse, or OAuth 2.1)"},
                status_code=401,
                headers={"WWW-Authenticate": f'Bearer resource_metadata="{rm_url}"'},
            )(scope, receive, cors_send)

        return await not_found(scope, receive, send)
    return app

if __name__ == "__main__":
    if "--stdio" in sys.argv:
        mcp.run(transport="stdio")
    else:
        print("=" * 65)
        print("Gemini PC & Android Workspace Pro v3.2 - Universal AI MCP Server")
        print(f"📂 Default Workspace: {WORKSPACE_DIR}")
        if not MCP_SECRET:
            raise SystemExit("ไม่มีรหัสลับ (.mcp_secret)")
        print("🌐 Streamable HTTP : http://127.0.0.1:8000/<secret>/mcp")
        print("📡 Legacy SSE      : http://127.0.0.1:8000/<secret>/sse")
        print("📘 OpenAPI Actions : http://127.0.0.1:8000/<secret>/openapi.json")
        print("=" * 65)
        import uvicorn
        uvicorn.run(make_app(), host="127.0.0.1", port=8000, log_level="info", timeout_keep_alive=65)
