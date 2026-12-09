import os
import sys
import base64
import urllib.request
from pathlib import Path
import subprocess
import datetime
import hmac

# ป้องกัน UnicodeEncodeError บน Windows เมื่อรันแบบ hidden background (cp1252/cp874)
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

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

# กำหนดโฟลเดอร์ทำงานหลัก (ค่าเริ่มต้นคือโฟลเดอร์ของโปรเจกต์)
DEFAULT_WORKSPACE = Path(__file__).resolve().parent
WORKSPACE_DIR = Path(os.getenv("MCP_WORKSPACE", DEFAULT_WORKSPACE)).resolve()
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

# รายชื่อไฟล์ลับความปลอดภัยสูงของตัวรันเซิร์ฟเวอร์ที่ห้ามแก้ไขหรือลบผ่าน MCP
FORBIDDEN_FILENAMES = {
    ".mcp_secret",
    ".tunnel_token",
    ".ngrok_domain",
    ".tunnel_hostname",
    ".mcp_port",
    "ngrok.yml",
}

def resolve_path(input_path: str = "") -> Path:
    """แปลง input_path ทั้งแบบ Relative และ Absolute ให้เป็น Path บนระบบที่สมบูรณ์
    รองรับทั้ง:
    - Relative path เช่น 'test.txt', 'workspace/data.json'
    - Absolute path เต็มระบบ เช่น 'C:\\Users\\YourName\\Desktop\\file.txt', 'D:\\projects'
    - Home directory เช่น '~/Documents'
    """
    if not input_path or input_path.strip() in (".", ""):
        return WORKSPACE_DIR

    clean_path = input_path.strip().strip("'\"")
    if clean_path.startswith("~"):
        target = Path(os.path.expanduser(clean_path)).resolve()
    else:
        p = Path(clean_path)
        if not p.is_absolute():
            target = (WORKSPACE_DIR / p).resolve()
        else:
            target = p.resolve()

    # ป้องกันการเข้าถึงไฟล์กุญแจลับของเซิร์ฟเวอร์
    if target.name.lower() in FORBIDDEN_FILENAMES:
        raise ValueError(f"ไม่อนุญาตให้เข้าถึงไฟล์กุญแจลับของระบบ: {target.name}")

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

# ---------------------------------------------------------------------------
# Auth: ทุก request ต้องมีรหัสลับ (ไฟล์ .mcp_secret ไม่ขึ้น git)
# ---------------------------------------------------------------------------
SECRET_FILE = Path(__file__).resolve().parent / ".mcp_secret"

def _load_secret() -> str:
    env = os.getenv("MCP_SECRET", "").strip()
    if env:
        return env
    if not SECRET_FILE.exists() or not SECRET_FILE.read_text(encoding="ascii").strip():
        import secrets
        SECRET_FILE.write_text(secrets.token_urlsafe(24), encoding="ascii")
    return SECRET_FILE.read_text(encoding="ascii").strip()

MCP_SECRET = _load_secret()

def make_app():
    import json
    from starlette.responses import PlainTextResponse, HTMLResponse, JSONResponse
    kwargs = {"streamable_http_path": "/mcp", "stateless_http": True}
    try:
        from mcp.server.transport_security import TransportSecuritySettings
        kwargs["transport_security"] = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    except Exception:
        pass
    inner = mcp.streamable_http_app(**kwargs)
    prefix = f"/{MCP_SECRET}"
    not_found = PlainTextResponse("Not Found", status_code=404)
    health_ok = PlainTextResponse("ok", status_code=200)
    base_dir = Path(__file__).resolve().parent

    async def _read_json(receive):
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        return json.loads(body.decode("utf-8") or "{}")

    def _local_status(log_key: str = "service") -> dict:
        url_file = base_dir / "current_tunnel_url.txt"
        ngrok_file = base_dir / ".ngrok_domain"
        cf_file = base_dir / ".tunnel_token"
        mode = "ngrok" if ngrok_file.exists() else ("cf_named" if cf_file.exists() else "cf_quick")
        mcp_url = url_file.read_text(encoding="utf-8", errors="ignore").strip() if url_file.exists() else f"http://127.0.0.1:8000/{MCP_SECRET}/mcp"
        log_map = {"service": "service.log", "tunnel": "tunnel.log", "stdout": "server_stdout.log"}
        lf = base_dir / log_map.get(log_key, "service.log")
        log_txt = ""
        if lf.exists():
            lines = lf.read_text(encoding="utf-8", errors="replace").splitlines()
            log_txt = "\n".join(lines[-80:])
        return {"mcp_url": mcp_url, "secret": MCP_SECRET, "tunnel_mode": mode, "workspace": str(WORKSPACE_DIR), "log_text": log_txt}

    def _find_ngrok_exe() -> str | None:
        import shutil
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
            return await inner(scope, receive, send)
        path = scope.get("path", "")
        headers_dict = dict(scope.get("headers") or [])
        client = scope.get("client")
        is_local = bool(
            client
            and client[0] in ("127.0.0.1", "::1")
            and b"x-forwarded-for" not in headers_dict
            and b"x-forwarded-host" not in headers_dict
        )
        if is_local:
            if path == "/healthz":
                return await health_ok(scope, receive, send)
            if path in ("/", "/ui"):
                dash = base_dir / "dashboard.html"
                html = dash.read_text(encoding="utf-8") if dash.exists() else "<h1>dashboard.html missing</h1>"
                return await HTMLResponse(html)(scope, receive, send)
            if path == "/api/status":
                qs = scope.get("query_string", b"").decode("utf-8", errors="ignore")
                log_key = "service"
                for kv in qs.split("&"):
                    if kv.startswith("log="):
                        log_key = kv.split("=", 1)[1]
                return await JSONResponse(_local_status(log_key))(scope, receive, send)
            if path == "/api/term" and scope.get("method") == "POST":
                try:
                    data = await _read_json(receive)
                    out = run_command(str(data.get("command", "")), str(data.get("working_dir", ".")))
                    return await JSONResponse({"ok": True, "output": out})(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "output": f"[Error: {exc}]"}, status_code=400)(scope, receive, send)
            if path == "/api/domain" and scope.get("method") == "POST":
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
                                return await JSONResponse({"ok": False, "message": "⚠️ ไม่พบโปรแกรม ngrok.exe กรุณาติดตั้ง ngrok หรือรัน setup_permanent_domain.bat"}, status_code=400)(scope, receive, send)
                            subprocess.run([ng_exe, "config", "add-authtoken", tok], capture_output=True, timeout=15, check=True)
                        return await JSONResponse({"ok": True, "message": f"✅ บันทึกโดเมนถาวร {dom} แล้ว — กด 'รีสตาร์ตระบบ' ด้านบนขวาเพื่อเริ่มใช้งาน"})(scope, receive, send)
                    if mode == "cf_named" and dom and tok:
                        if "tunnel run --token" in tok:
                            tok = tok.split()[-1]
                        (base_dir / ".tunnel_token").write_text(tok, encoding="utf-8")
                        (base_dir / ".tunnel_hostname").write_text(dom, encoding="utf-8")
                        if (base_dir / ".ngrok_domain").exists():
                            (base_dir / ".ngrok_domain").unlink()
                        return await JSONResponse({"ok": True, "message": f"✅ บันทึก Cloudflare Named Tunnel {dom} แล้ว — กด 'รีสตาร์ตระบบ' ด้านบนขวา"})(scope, receive, send)
                    for fn in (".ngrok_domain", ".tunnel_token", ".tunnel_hostname"):
                        if (base_dir / fn).exists():
                            (base_dir / fn).unlink()
                    return await JSONResponse({"ok": True, "message": "✅ สลับเป็นโหมด Cloudflare Quick Tunnel ฟรีแล้ว"})(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)
            if path == "/api/service" and scope.get("method") == "POST":
                try:
                    data = await _read_json(receive)
                    act = str(data.get("action", "")).strip().lower()
                    if act == "ping":
                        return await JSONResponse({"ok": True, "message": "Service API ready"})(scope, receive, send)
                    if act in ("restart", "stop"):
                        ps_cmd = (
                            "Start-Sleep -Milliseconds 800; "
                            "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*run_service.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
                            "Get-Process -Name ngrok,cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue; "
                            "Get-Process -Name python -ErrorAction SilentlyContinue | Where-Object { try { (Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.Id)\").CommandLine -like '*server.py*' } catch { $false } } | Stop-Process -Force -ErrorAction SilentlyContinue; "
                        )
                        if act == "restart":
                            ps_cmd += f"Start-Sleep -Seconds 1; Start-Process powershell.exe -ArgumentList '-NoProfile','-WindowStyle','Hidden','-ExecutionPolicy','Bypass','-File','{base_dir / 'run_service.ps1'}' -WorkingDirectory '{base_dir}' -WindowStyle Hidden"
                        subprocess.Popen(["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd], creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                        msg = "🔄 กำลังรีสตาร์ตระบบทั้งหมด (รอ ~3 วินาที แล้วกดรีเฟรช)..." if act == "restart" else "⏹️ กำลังหยุดระบบพื้นหลังทั้งหมด..."
                        return await JSONResponse({"ok": True, "action": act, "message": msg})(scope, receive, send)
                    return await JSONResponse({"ok": False, "message": "Unknown action"}, status_code=400)(scope, receive, send)
                except Exception as exc:
                    return await JSONResponse({"ok": False, "message": str(exc)}, status_code=400)(scope, receive, send)

        ok = False
        if MCP_SECRET and (path == prefix + "/mcp" or path.startswith(prefix + "/mcp/")):
            scope = dict(scope, path=path[len(prefix):], raw_path=path[len(prefix):].encode())
            ok = True
        elif MCP_SECRET and (path == "/mcp" or path.startswith("/mcp/")):
            auth = headers_dict.get(b"authorization", b"").decode()
            ok = hmac.compare_digest(auth, f"Bearer {MCP_SECRET}")
        if not ok:
            return await not_found(scope, receive, send)
        return await inner(scope, receive, send)
    return app

if __name__ == "__main__":
    print("=" * 65)
    print("🚀 Gemini PC Workspace Pro - MCP Server (Full File & System Access)")
    print(f"📂 Default Workspace: {WORKSPACE_DIR}")
    if not MCP_SECRET:
        raise SystemExit("ไม่มีรหัสลับ (.mcp_secret)")
    print("🌐 Endpoint: http://127.0.0.1:8000/<secret>/mcp")
    print("=" * 65)
    import uvicorn
    uvicorn.run(make_app(), host="127.0.0.1", port=8000, log_level="info", timeout_keep_alive=65)
