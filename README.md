# Gemini PC & Android Workspace Pro v4.0 (Universal AI MCP Server + Rust Core)

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![MCP Protocol](https://img.shields.io/badge/MCP-Streamable%20HTTP%20%7C%20SSE%20%7C%20stdio%20%7C%20OpenAPI-green.svg)](https://modelcontextprotocol.io/)

เชื่อมต่อ **AI ทุกค่าย** เข้ากับคอมพิวเตอร์ Windows ของคุณในคลิกเดียว รองรับทั้ง **Streamable HTTP (`/mcp`)**, **Legacy SSE (`/sse`)**, **Local `stdio`**, **OAuth 2.1 PKCE**, และ **OpenAPI 3.1 (`/openapi.json`)** พร้อมหน้า **Web Control Center** เพื่อเชื่อมแอป AI ในเครื่องและรับลิงก์ถาวรครบจบในที่เดียว!

---

## 🌐 AI ที่รองรับทั้งหมด (Universal AI Compatibility)

| ประเภท | แพลตฟอร์ม / แอป AI ที่ใช้งานได้ทันที | โปรโตคอล / วิธีเชื่อมต่อ |
| :--- | :--- | :--- |
| **Web / Cloud AI** | **Google Gemini**, **ChatGPT** (Connectors / Developer Mode / Custom GPT Actions), **Claude.ai** (Custom Connectors) | `Streamable HTTP` (`/<secret>/mcp`), `OAuth 2.1 + PKCE`, `OpenAPI 3.1` (`/<secret>/openapi.json`), มีเครื่องมือ `search` & `fetch` มาตรฐานครบ |
| **Coding Agents (1-Click)** | **OpenCode**, **Freebuff**, **OpenAI Codex** (CLI & App), **Claude Code**, **Gemini CLI**, **Hermes Agent** | เชื่อมต่ออัตโนมัติใน 1 คลิกผ่าน Web UI หรือ `connectors.py` |
| **IDE & Extensions (1-Click)** | **Antigravity IDE**, **Cursor**, **Windsurf**, **VS Code Copilot**, **Cline**, **Roo Code** | เชื่อมต่ออัตโนมัติใน 1 คลิก (`http://127.0.0.1:8000/<secret>/mcp` หรือ `--stdio`) |
| **DeepSeek & Z.ai (GLM)** | **DeepSeek (V3/V4/R1)** & **Z.ai (GLM-4/5)** via **Freebuff, OpenCode, Claude Code, Cherry Studio, Open WebUI, Chatbox, Cline** | รองรับ `Streamable HTTP`, `Legacy SSE` (`/<secret>/sse`), `Bearer Auth`, และ `OpenAPI 3.1` |
| **Desktop & Automation** | **Claude Desktop**, **Cherry Studio**, **AnythingLLM**, **LibreChat**, **Dify**, **n8n** | `--stdio`, `SSE`, `Streamable HTTP`, หรือ `OpenAPI` |

---

## จุดเด่นใหม่ใน v4.0

- **Rust Core Engine (`rust-core/`):** เพิ่มแกนเซิร์ฟเวอร์ MCP ภาษา **Rust (`axum` + `tokio` + `serde_json` + `walkdir`)** สำหรับผู้ที่ต้องการความเร็วสูงสุดและใช้ RAM ต่ำมาก คอมไพล์ได้ทันทีด้วย `build_rust.bat` (Windows) หรือ `bash install_android.sh --rust` (Android / Termux) พร้อมระบบทำงานคู่ขนานกับเอนจิน Python v4.0 ที่รองรับครบทุกฟีเจอร์
- **3D Globe Neural Network Dashboard:** หน้าควบคุมเวอร์ชัน 4.0 มาพร้อมลูกโลก 3 มิติแบบ Fibonacci Dotted Sphere (Canvas แท้ ไม่พึ่ง CDN ใช้งานออฟไลน์ได้ 100%) ลากหมุนได้ แสดงเส้นเครือข่ายโค้งและจุดข้อมูลที่วิ่งจาก AI แต่ละค่าย (`Gemini`, `ChatGPT`, `Claude`, `OpenHands`, `OpenCode`, `Freebuff`) เข้ามายังอุปกรณ์ของคุณแบบเรียลไทม์ ไม่มีอิโมจิ
- **Android / Termux 100% Stability:** อัปเกรด `install_android.sh` และ `start_android.sh` ให้ตรวจสอบ `/healthz` จริง, ดาวน์โหลด `cloudflared` ARM64/ARM อัตโนมัติหากไม่มีใน `pkg`, แสดง log ทันทีหากผิดพลาด และเลือกใช้ไบนารี Rust อัตโนมัติเมื่อคอมไพล์แล้ว

## จุดเด่นใหม่ใน v3.2

- **รองรับ Android / Termux เต็มรูปแบบ:** ติดตั้งได้ด้วยคำสั่งเดียวผ่าน `install_android.sh` จัดการไฟล์ทั้ง `/sdcard` (`~/storage/shared`), รันคำสั่งเชลล์ และเชื่อมต่อกับ AI Agent บน Android เช่น **OpenHands**, **OpenCode**, **Gemini**, **ChatGPT**, **Claude**
- **Computer Use (Windows):** ควบคุมเมาส์ (`computer_move_mouse`, `computer_click`, `computer_drag`, `computer_scroll`), พิมพ์ภาษาไทย/อังกฤษแบบ Unicode (`computer_type`, `computer_press_key`, `computer_hotkey`), จับภาพหน้าจอ PNG (`computer_screenshot`) พร้อมแถบสถานะบนหน้าจอ **AI กำลังใช้งานโน้ตบุ๊กอยู่** และปุ่ม **หยุดทันที**
- **Web Control Center v3.2:** ดีไซน์สะอาดไม่มีอิโมจิ พร้อมแอนิเมชันลื่นไหล หน้าประวัติงานเรียลไทม์ ปุ่มทดสอบเชื่อมต่อจริง การตั้งค่า Workspace / ขอบเขตสิทธิ์ และสร้างรหัสลับใหม่

## ติดตั้งบน Android (Termux / OpenHands) ในคำสั่งเดียว

เปิดแอป **Termux** แล้วรัน:

```bash
git clone https://github.com/Armpropro/gemini-pc-mcp.git && cd gemini-pc-mcp && bash install_android.sh
```

สคริปต์จะขอสิทธิ์เข้าถึงไฟล์ในเครื่อง (`termux-setup-storage`), ติดตั้ง `python` + แพ็กเกจที่จำเป็น + `cloudflared` (ถ้ามี), สร้างรหัสลับ `.mcp_secret` และเปิดเซิร์ฟเวอร์ให้ทันที พร้อมรองรับการรันอัตโนมัติผ่าน Termux:Boot

```bash
bash start_android.sh --background   # เริ่มทำงานเบื้องหลัง
bash start_android.sh --restart      # รีสตาร์ต
bash start_android.sh --stop         # หยุดทำงาน
```

## ✨ จุดเด่น (Features)

- 📂 **เข้าถึงไฟล์ได้เต็มรูปแบบทั่วเครื่อง:** รองรับทั้ง Path สัมพัทธ์, Path เต็ม (เช่น `C:\Users\...`, `D:\...`) และ `~/` (Home directory)
- ✏️ **อ่านและแก้ไขไฟล์ได้ทุกชนิด:** สั่งให้ Gemini อ่านไฟล์ (ระบุบรรทัดได้), สร้างไฟล์ใหม่, หรือแก้ไขแทนที่ข้อความบางจุดในโค้ด (`edit_file`) โดยไม่ต้องเขียนใหม่ทั้งไฟล์
- 🔍 **ค้นหาไฟล์และเนื้อหา (Grep & Search):** ค้นหาไฟล์ตามชื่อ หรือค้นหาข้อความข้างในไฟล์ได้อย่างรวดเร็ว
- 🖼️ **รองรับไฟล์รูปภาพและไบนารี:** บันทึกรูปภาพ Base64, ดาวน์โหลดไฟล์จากอินเทอร์เน็ตมาเก็บไว้ในเครื่องได้
- ⚡ **รันคำสั่งเทอร์มินัล:** สั่งรันคำสั่งเชลล์บนเครื่อง PC เช่น `git`, `python`, `dir` ผ่าน Gemini
- 🛡️ **ความปลอดภัย:** ปกป้องไฟล์กุญแจลับความปลอดภัยสูง (`.mcp_secret`, `.tunnel_token`) ป้องกันการเข้าถึงโดยไม่ได้รับอนุญาต
- 🌐 **ใช้งานผ่าน Cloudflare Tunnel ฟรี:** ไม่ต้องเปิดพอร์ตเราเตอร์ ไม่ต้องสมัครสมาชิก

---

## 🛠️ เครื่องมือที่ Gemini สั่งงานได้ (Available Tools)

| Tool Name | คำอธิบาย | ตัวอย่างการสั่งในแชท |
| :--- | :--- | :--- |
| `search` & `fetch` | ค้นหาและดึงเนื้อหาไฟล์มาตรฐานสำหรับ ChatGPT Connectors & Deep Research | *"ค้นหาไฟล์ config ในเครื่องแล้วอ่านรายละเอียด"* |
| `get_system_info` | ดูข้อมูล OS, Hostname, Desktop, พื้นที่ดิสก์คงเหลือ | *"เช็คสเปกและพื้นที่ว่างในดิสก์ให้หน่อย"* |
| `list_directory` | แสดงรายชื่อไฟล์และโฟลเดอร์ในพาธที่ระบุ (พร้อมขนาดและเวลาแก้ไข) | *"ดูโฟลเดอร์หน้า Desktop ให้หน่อย"* |
| `list_files` | ค้นหาไฟล์ตามรูปแบบ (Wildcard เช่น `*.py`, Recursive) | *"หาไฟล์ .py ทั้งหมดในโปรเจกต์ให้ที"* |
| `read_file` | อ่านเนื้อหาไฟล์ข้อความ (ระบุช่วงบรรทัดได้) | *"อ่านไฟล์ server.py บรรทัดที่ 1 ถึง 50 ให้หน่อย"* |
| `write_file` | สร้างหรือบันทึกไฟล์ใหม่ลงในเครื่อง (เขียนทับ/ต่อท้ายได้) | *"สร้างไฟล์ config.json ด้วยข้อมูลชุดนี้..."* |
| `edit_file` | ค้นหาและแทนที่ข้อความในไฟล์ (เหมาะสำหรับแก้โค้ด) | *"ช่วยแก้บรรทัดที่มีข้อความ X ในไฟล์ app.py ให้เป็น Y"* |
| `search_files` | ค้นหาไฟล์ตามชื่อ หรือค้นหาข้อความข้างในไฟล์ (Grep) | *"ค้นหาคำว่า database_url ในโฟลเดอร์ src หน่อย"* |
| `get_file_info` | ดูข้อมูลสถิติของไฟล์ (ขนาด, วันที่สร้าง, จำนวนบรรทัด) | *"ดูขนาดและรายละเอียดของไฟล์ data.csv"* |
| `make_directory` | สร้างโฟลเดอร์ใหม่ | *"สร้างโฟลเดอร์ backup บน Desktop ให้ที"* |
| `delete_file_or_folder` | ลบไฟล์หรือโฟลเดอร์ที่ไม่ต้องการ | *"ลบไฟล์ temp.log ให้หน่อย"* |
| `write_binary_file` | บันทึกไฟล์รูปภาพ/ไบนารีจาก Base64 | *"บันทึกภาพนี้ลงเป็น logo.png"* |
| `download_file_from_url` | ดาวน์โหลดไฟล์จาก URL ลงในเครื่อง | *"ดาวน์โหลดไฟล์จากลิงก์นี้มาเก็บไว้ที"* |
| `run_command` | รันคำสั่งเชลล์/เทอร์มินัลบนเครื่อง PC | *"รันคำสั่ง git status ในโฟลเดอร์นี้ให้ที"* |
| `run_allowed_command` | รันคำสั่งพื้นฐานที่กำหนดไว้ | *"เช็คเวอร์ชัน python"* |

---

## 🚀 ติดตั้งง่ายใน 1 คลิก (1-Click Installer สำหรับ Windows 10/11)

### วิธีที่ 1: ดาวน์โหลดไฟล์เดียว ดับเบิลคลิกใช้งานได้ทันที (แนะนำ)
1. ไปที่หน้า **[Releases (ล่าสุด)](https://github.com/Armpropro/gemini-pc-mcp/releases/latest)** แล้วดาวน์โหลดไฟล์ **`Gemini-PC-Workspace-Pro-Setup.bat`** (หรือดาวน์โหลด [`dist/Gemini-PC-Workspace-Pro-Setup.bat`](https://github.com/Armpropro/gemini-pc-mcp/raw/main/dist/Gemini-PC-Workspace-Pro-Setup.bat))
2. **ดับเบิลคลิกครั้งเดียว** ตัวติดตั้งจะทำงานให้อัตโนมัติทั้งหมด:
   * ตรวจสอบ/ติดตั้ง Python + ไลบรารีที่จำเป็น
   * ดาวน์โหลด `cloudflared` และ `ngrok` อัตโนมัติ
   * สุ่มสร้างรหัสลับส่วนตัว (`.mcp_secret`) ใหม่เฉพาะเครื่องของคุณ (ปลอดภัย ไม่มีใครเดาได้)
   * เปิดระบบทำงานเบื้องหลัง 24 ชั่วโมง + ตั้งค่าเปิดอัตโนมัติเมื่อบูต Windows + สร้างทางลัดหน้า Desktop
   * เปิดหน้า **Web Dashboard & Terminal** (`http://127.0.0.1:8000/`) พร้อมคัดลอกลิงก์ MCP ลงคลิปบอร์ดให้ทันที!
3. นำลิงก์ที่ได้ไปวางใน **[Google Gemini](https://gemini.google.com)** › **Connectors** › **+ Custom** ก็สั่งงานคอมพิวเตอร์ได้ทันที!

### วิธีที่ 2: แตกไฟล์ ZIP (สำหรับปรับแต่งเอง)
1. ดาวน์โหลด **`Gemini-PC-Workspace-Pro-Installer.zip`** จาก [Releases](https://github.com/Armpropro/gemini-pc-mcp/releases/latest) แล้วแตกไฟล์
2. ดับเบิลคลิก **`install.bat`** แล้วเลือกโหมดลิงก์ที่ต้องการ:
   * `[1]` **Cloudflare Quick Tunnel** (ฟรีทันที ไม่ต้องสมัครสมาชิก)
   * `[2]` **ngrok Free Static Domain** (ลิงก์ถาวรตลอดชีพ ใช้ฟรี 1 โดเมน)
   * `[3]` **Cloudflare Named Tunnel** (สำหรับผู้ที่มีโดเมนบน Cloudflare)

### 🌐 เปลี่ยนเป็นลิงก์ถาวร (Permanent Link) ภายหลัง
* เปิดหน้า Web UI (`http://127.0.0.1:8000/`) › กรอก **Static Domain** และ **Authtoken** ของ `ngrok` › กด **`💾 บันทึก + รีสตาร์ต`**
* หรือดับเบิลคลิก **`setup_permanent_domain.bat`** เพื่อสลับระหว่าง ngrok / Cloudflare ได้ทุกเมื่อ
* เปิดดูลิงก์และจัดการระบบได้ทุกเมื่อผ่านทางลัด **`Gemini_PC_Workspace.bat`** บน Desktop (หรือ `start.bat`)

---

## 🙏 เครดิตและผู้พัฒนา (Credits & Acknowledgements)

* **ผู้พัฒนาและดูแลโปรเจกต์นี้ (Maintainer):** **[Armpropro](https://github.com/Armpropro)**
  * พัฒนาและสร้างระบบติดตั้งแบบ **1-Click Installer** (`Gemini-PC-Workspace-Pro-Setup.bat` / `.zip`), หน้า **Web Control Center & Built-in Terminal**, ระบบสร้างรหัสลับเฉพาะเครื่องอัตโนมัติ (`.mcp_secret`), ระบบ Supervisor 24/7 (Auto-Start + Self-Healing Tunnel) และการรองรับ ngrok Free Static Domain / Cloudflare Tunnel
* **ได้รับแรงบันดาลใจและพัฒนาต่อยอดมาจาก (Inspired by / Based on):** **[108ido/gemini-pc-mcp](https://github.com/108ido/gemini-pc-mcp)** (MIT License)
  * ขอขอบคุณโปรเจกต์ต้นแบบที่เป็นจุดเริ่มต้นของแนวคิดการเชื่อมต่อ Google Gemini กับเครื่องคอมพิวเตอร์ผ่าน Model Context Protocol (MCP)

---

## 📄 สัญญาอนุญาต (License)

เผยแพร่ภายใต้สัญญาอนุญาต **[MIT License](LICENSE)**
