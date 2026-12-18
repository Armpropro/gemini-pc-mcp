"""Zero-dependency Windows Computer Use engine with floating on-screen status overlay.

Provides mouse, keyboard (full Unicode / Thai via SendInput), screenshot capture
(pure-Python PNG via GDI BitBlt), and a non-focus-stealing top-center overlay pill
inspired by Claude Computer Use so the user always sees when AI is controlling the PC.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import struct
import threading
import time
import zlib
from typing import Optional

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

    # Win32 constants
    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_ABSOLUTE = 0x8000

    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_EXTENDEDKEY = 0x0001

    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_TOPMOST = 0x00000008

    SRCCOPY = 0x00CC0020
    DIB_RGB_COLORS = 0
    BI_RGB = 0

    ULONG_PTR = ctypes.c_size_t

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("union", _INPUT_UNION),
        ]

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]

    user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    user32.SendInput.restype = wintypes.UINT


VK_MAP: dict[str, int] = {
    "backspace": 0x08, "bs": 0x08,
    "tab": 0x09,
    "enter": 0x0D, "return": 0x0D,
    "shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
    "ctrl": 0x11, "control": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
    "alt": 0x12, "menu": 0x12, "lalt": 0xA4, "ralt": 0xA5,
    "pause": 0x13,
    "capslock": 0x14, "caps": 0x14,
    "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "spacebar": 0x20,
    "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C, "prtsc": 0x2C,
    "insert": 0x2D, "ins": 0x2D,
    "delete": 0x2E, "del": 0x2E,
    "win": 0x5B, "windows": 0x5B, "super": 0x5B, "meta": 0x5B, "lwin": 0x5B,
    "rwin": 0x5C,
    "apps": 0x5D,
    "numlock": 0x90,
    "scrolllock": 0x91,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
    "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
    "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}

EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,
    0x2C, 0x2D, 0x2E, 0x5B, 0x5C, 0x5D, 0x90, 0xA3, 0xA5,
}


def _require_windows() -> None:
    if not IS_WINDOWS:
        raise RuntimeError("Computer Use รองรับบนระบบปฏิบัติการ Windows เท่านั้น")


def _vk_for_key(name: str) -> int:
    k = (name or "").strip().lower()
    if k in VK_MAP:
        return VK_MAP[k]
    if len(k) == 1:
        if "a" <= k <= "z":
            return ord(k.upper())
        if "0" <= k <= "9":
            return ord(k)
        vk = user32.VkKeyScanW(ord(k))
        if vk != -1:
            return vk & 0xFF
    raise ValueError(f"ไม่รู้จักชื่อปุ่มคีย์บอร์ด: {name}")


def _send_input(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise RuntimeError("SendInput ส่งคำสั่งไม่ครบ (อาจติดสิทธิ์ UAC หรือหน้าต่าง Admin)")


def _make_key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.union.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def _make_mouse_input(dx: int = 0, dy: int = 0, data: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_MOUSE)
    inp.union.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=data, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def get_screen_size() -> tuple[int, int]:
    _require_windows()
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def get_cursor_pos() -> tuple[int, int]:
    _require_windows()
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


# ===========================================================================
# Floating On-Screen Status Overlay (Claude Computer Use style, Zero Emojis)
# ===========================================================================

class _StatusOverlay:
    """Non-focus-stealing top-center pill + top accent bar rendered via tkinter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._enabled = True
        self._stopped = False
        self._visible = False
        self._action_text = "กำลังรอคำสั่ง..."
        self._last_update = 0.0
        self._idle_hide_sec = 6.0
        self._manual_hold = False
        self._pulse_phase = 0
        self._on_stop_callback = None

    def set_stop_callback(self, fn) -> None:
        self._on_stop_callback = fn

    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = bool(enabled)
            if enabled:
                self._stopped = False
            else:
                self._stopped = True
                self._visible = False
                self._manual_hold = False

    def is_stopped(self) -> bool:
        with self._lock:
            return self._stopped or not self._enabled

    def clear_stop(self) -> None:
        with self._lock:
            self._stopped = False

    def trigger_stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._visible = False
            self._manual_hold = False
            self._action_text = "หยุดการควบคุมแล้ว"
        if self._on_stop_callback:
            try:
                self._on_stop_callback()
            except Exception:
                pass

    def show(self, action_text: str, hold: bool = False) -> None:
        if not IS_WINDOWS:
            return
        with self._lock:
            self._action_text = (action_text or "กำลังควบคุมหน้าจอ...")[:90]
            self._last_update = time.monotonic()
            self._visible = True
            self._manual_hold = hold
        self._ensure_thread()

    def hide(self) -> None:
        with self._lock:
            self._visible = False
            self._manual_hold = False

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self._enabled,
                "stopped": self._stopped,
                "active": self._visible,
                "action": self._action_text,
                "idle_hide_sec": self._idle_hide_sec,
            }

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            t = threading.Thread(target=self._run_tk, name="pc-computer-use-overlay", daemon=True)
            self._thread = t
            t.start()

    def _apply_no_activate(self, hwnd: int) -> None:
        try:
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
        except Exception:
            pass

    def _run_tk(self) -> None:
        try:
            import tkinter as tk
        except Exception:
            return

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", 0.96)
        except Exception:
            pass

        sw = root.winfo_screenwidth()
        pill_w = 430
        pill_h = 54
        pill_x = max(0, (sw - pill_w) // 2)
        root.geometry(f"{pill_w}x{pill_h}+{pill_x}+12")
        root.configure(bg="#141518")

        # Thin glowing top-edge strip so user clearly sees active Computer Use mode
        edge = tk.Toplevel(root)
        edge.overrideredirect(True)
        edge.attributes("-topmost", True)
        edge.geometry(f"{sw}x3+0+0")
        edge.configure(bg="#2563eb")
        try:
            edge.attributes("-alpha", 0.92)
        except Exception:
            pass

        # Main pill layout
        border_frame = tk.Frame(root, bg="#2563eb", padx=1, pady=1)
        border_frame.pack(fill="both", expand=True)

        inner = tk.Frame(border_frame, bg="#141518", padx=14, pady=8)
        inner.pack(fill="both", expand=True)

        dot_canvas = tk.Canvas(inner, width=16, height=16, bg="#141518", highlightthickness=0, bd=0)
        dot_canvas.pack(side="left", padx=(0, 10))
        halo = dot_canvas.create_oval(1, 1, 15, 15, outline="#2563eb", width=1)
        dot = dot_canvas.create_oval(4, 4, 12, 12, fill="#3b82f6", outline="")

        text_col = tk.Frame(inner, bg="#141518")
        text_col.pack(side="left", fill="both", expand=True)

        title_lbl = tk.Label(
            text_col,
            text="AI กำลังใช้งานโน้ตบุ๊กอยู่",
            bg="#141518",
            fg="#f4f4f5",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        title_lbl.pack(fill="x")

        sub_lbl = tk.Label(
            text_col,
            text="กำลังรอคำสั่ง...",
            bg="#141518",
            fg="#a1a1aa",
            font=("Segoe UI", 8),
            anchor="w",
        )
        sub_lbl.pack(fill="x")

        stop_btn = tk.Button(
            inner,
            text="หยุดทันที",
            command=self.trigger_stop,
            bg="#27272a",
            fg="#fca5a5",
            activebackground="#7f1d1d",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
            highlightthickness=1,
            highlightbackground="#3f3f46",
        )
        stop_btn.pack(side="right", padx=(10, 0))

        root.update_idletasks()
        edge.update_idletasks()
        try:
            self._apply_no_activate(root.winfo_id())
            self._apply_no_activate(edge.winfo_id())
        except Exception:
            pass

        pulse_colors = ["#3b82f6", "#60a5fa", "#93c5fd", "#60a5fa"]
        halo_colors = ["#1d4ed8", "#2563eb", "#3b82f6", "#2563eb"]
        shown_now = True

        def tick() -> None:
            nonlocal shown_now
            with self._lock:
                vis = self._visible
                txt = self._action_text
                last = self._last_update
                hold = self._manual_hold
                idle_sec = self._idle_hide_sec

            if vis and (not hold) and (time.monotonic() - last > idle_sec):
                with self._lock:
                    self._visible = False
                    vis = False

            if vis:
                if not shown_now:
                    root.deiconify()
                    edge.deiconify()
                    root.attributes("-topmost", True)
                    edge.attributes("-topmost", True)
                    shown_now = True
                sub_lbl.configure(text=txt)
                idx = self._pulse_phase % len(pulse_colors)
                self._pulse_phase += 1
                dot_canvas.itemconfigure(dot, fill=pulse_colors[idx])
                dot_canvas.itemconfigure(halo, outline=halo_colors[idx])
                edge.configure(bg=pulse_colors[idx])
            else:
                if shown_now:
                    root.withdraw()
                    edge.withdraw()
                    shown_now = False

            root.after(220, tick)

        tick()
        root.mainloop()


_OVERLAY = _StatusOverlay()


def _release_modifiers() -> None:
    if not IS_WINDOWS:
        return
    try:
        for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C):
            _send_input(_make_key_input(vk=vk, flags=KEYEVENTF_KEYUP))
    except Exception:
        pass


_OVERLAY.set_stop_callback(_release_modifiers)


def _check_allowed() -> None:
    if _OVERLAY.is_stopped():
        raise RuntimeError(
            "Computer Use ถูกหยุดชั่วคราวโดยผู้ใช้ (กดเปิดใช้งานอีกครั้งจาก Web Dashboard หรือ Overlay)"
        )


def get_status() -> dict:
    info = _OVERLAY.status()
    if IS_WINDOWS:
        w, h = get_screen_size()
        cx, cy = get_cursor_pos()
        info.update({"screen_width": w, "screen_height": h, "cursor_x": cx, "cursor_y": cy, "supported": True})
    else:
        info.update({"supported": False})
    return info


def set_enabled(enabled: bool) -> dict:
    _OVERLAY.set_enabled(enabled)
    return get_status()


def show_overlay(message: str = "กำลังควบคุมหน้าจอ", hold: bool = False) -> dict:
    _OVERLAY.show(message, hold=hold)
    return get_status()


def hide_overlay() -> dict:
    _OVERLAY.hide()
    return get_status()


def stop_control() -> dict:
    _OVERLAY.trigger_stop()
    return get_status()


# ===========================================================================
# Mouse Actions
# ===========================================================================

def _clamp_coords(x: int, y: int) -> tuple[int, int]:
    sw, sh = get_screen_size()
    return max(0, min(sw - 1, int(x))), max(0, min(sh - 1, int(y)))


def move_mouse(x: int, y: int, duration: float = 0.22) -> dict:
    _require_windows()
    _check_allowed()
    tx, ty = _clamp_coords(x, y)
    _OVERLAY.show(f"เลื่อนเมาส์ไปยัง ({tx}, {ty})")

    sx, sy = get_cursor_pos()
    steps = max(1, int(min(max(duration, 0.0), 1.5) * 60))
    if steps <= 1:
        user32.SetCursorPos(tx, ty)
    else:
        for i in range(1, steps + 1):
            if _OVERLAY.is_stopped():
                raise RuntimeError("หยุดการควบคุมตามคำสั่งผู้ใช้")
            t = i / steps
            # Smooth cubic ease-out
            eased = 1 - (1 - t) ** 3
            cx = int(sx + (tx - sx) * eased)
            cy = int(sy + (ty - sy) * eased)
            user32.SetCursorPos(cx, cy)
            time.sleep(duration / steps)
    return {"ok": True, "x": tx, "y": ty}


def click_mouse(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: str = "left",
    clicks: int = 1,
) -> dict:
    _require_windows()
    _check_allowed()
    if x is not None and y is not None:
        tx, ty = _clamp_coords(x, y)
        move_mouse(tx, ty, duration=0.18)
    else:
        tx, ty = get_cursor_pos()

    btn = (button or "left").strip().lower()
    clicks = max(1, min(3, int(clicks)))
    down_flag, up_flag = {
        "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
        "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    }.get(btn, (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP))

    btn_th = {"left": "คลิกซ้าย", "right": "คลิกขวา", "middle": "คลิกกลาง"}.get(btn, "คลิก")
    label = f"ดับเบิล{btn_th}ที่ ({tx}, {ty})" if clicks == 2 else f"{btn_th}ที่ ({tx}, {ty})"
    _OVERLAY.show(label)

    for i in range(clicks):
        _send_input(
            _make_mouse_input(flags=down_flag),
            _make_mouse_input(flags=up_flag),
        )
        if i + 1 < clicks:
            time.sleep(0.06)
    return {"ok": True, "button": btn, "clicks": clicks, "x": tx, "y": ty}


def drag_mouse(x1: int, y1: int, x2: int, y2: int, button: str = "left", duration: float = 0.35) -> dict:
    _require_windows()
    _check_allowed()
    sx, sy = _clamp_coords(x1, y1)
    ex, ey = _clamp_coords(x2, y2)
    btn = (button or "left").strip().lower()
    down_flag, up_flag = {
        "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    }.get(btn, (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP))

    _OVERLAY.show(f"ลากเมาส์จาก ({sx}, {sy}) ไป ({ex}, {ey})")
    move_mouse(sx, sy, duration=0.14)
    _send_input(_make_mouse_input(flags=down_flag))
    try:
        move_mouse(ex, ey, duration=duration)
    finally:
        _send_input(_make_mouse_input(flags=up_flag))
    return {"ok": True, "from": [sx, sy], "to": [ex, ey], "button": btn}


def scroll_mouse(amount: int = -3, x: Optional[int] = None, y: Optional[int] = None) -> dict:
    _require_windows()
    _check_allowed()
    if x is not None and y is not None:
        move_mouse(x, y, duration=0.12)
    direction = "เลื่อนขึ้น" if amount > 0 else "เลื่อนลง"
    _OVERLAY.show(f"{direction} ({abs(int(amount))} ขั้น)")
    # Win32 WHEEL_DELTA is 120 per notch
    delta = int(amount) * 120
    _send_input(_make_mouse_input(data=delta, flags=MOUSEEVENTF_WHEEL))
    return {"ok": True, "amount": int(amount)}


# ===========================================================================
# Keyboard Actions (Full Unicode / Thai support)
# ===========================================================================

def type_text(text: str, interval: float = 0.008) -> dict:
    _require_windows()
    _check_allowed()
    if text is None:
        text = ""
    preview = text.replace("\n", " ")[:32]
    _OVERLAY.show(f"พิมพ์ข้อความ: {preview}" + ("..." if len(text) > 32 else ""))

    interval = max(0.0, min(0.1, float(interval)))
    for ch in text:
        if _OVERLAY.is_stopped():
            raise RuntimeError("หยุดการพิมพ์ตามคำสั่งผู้ใช้")
        if ch == "\r":
            continue
        if ch == "\n":
            press_key("enter")
        elif ch == "\t":
            press_key("tab")
        else:
            code = ord(ch)
            if code <= 0xFFFF:
                _send_input(
                    _make_key_input(vk=0, scan=code, flags=KEYEVENTF_UNICODE),
                    _make_key_input(vk=0, scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                )
            else:
                # UTF-16 surrogate pair for astral characters
                encoded = ch.encode("utf-16-le")
                for i in range(0, len(encoded), 2):
                    unit = int.from_bytes(encoded[i:i + 2], "little")
                    _send_input(
                        _make_key_input(vk=0, scan=unit, flags=KEYEVENTF_UNICODE),
                        _make_key_input(vk=0, scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                    )
        if interval:
            time.sleep(interval)
    return {"ok": True, "length": len(text)}


def press_key(key: str) -> dict:
    _require_windows()
    _check_allowed()
    vk = _vk_for_key(key)
    ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
    _OVERLAY.show(f"กดปุ่ม: {key}")
    _send_input(
        _make_key_input(vk=vk, flags=ext),
        _make_key_input(vk=vk, flags=ext | KEYEVENTF_KEYUP),
    )
    return {"ok": True, "key": key}


def hotkey(keys: list[str] | str) -> dict:
    _require_windows()
    _check_allowed()
    if isinstance(keys, str):
        parts = [p.strip() for p in keys.replace("-", "+").split("+") if p.strip()]
    else:
        parts = [str(p).strip() for p in keys if str(p).strip()]
    if not parts:
        raise ValueError("ต้องระบุอย่างน้อย 1 ปุ่ม เช่น 'ctrl+c' หรือ 'alt+tab'")
    vks = [_vk_for_key(p) for p in parts]
    _OVERLAY.show("กดคีย์ลัด: " + " + ".join(parts))

    pressed = []
    try:
        for vk in vks:
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            _send_input(_make_key_input(vk=vk, flags=ext))
            pressed.append(vk)
            time.sleep(0.02)
        time.sleep(0.04)
    finally:
        for vk in reversed(pressed):
            ext = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
            _send_input(_make_key_input(vk=vk, flags=ext | KEYEVENTF_KEYUP))
    return {"ok": True, "keys": parts}


# ===========================================================================
# Screen Capture (Pure-Python PNG via Win32 GDI BitBlt)
# ===========================================================================

def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _bgra_to_png(bgra: bytes, width: int, height: int) -> bytes:
    stride = width * 4
    rows = bytearray((width * 3 + 1) * height)
    dst = 0
    for y in range(height):
        rows[dst] = 0  # filter type 0 (None)
        dst += 1
        row_start = y * stride
        for x in range(width):
            p = row_start + x * 4
            rows[dst] = bgra[p + 2]      # R
            rows[dst + 1] = bgra[p + 1]  # G
            rows[dst + 2] = bgra[p]      # B
            dst += 3
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")


def take_screenshot(save_path: Optional[str] = None, max_width: int = 1280) -> dict:
    _require_windows()
    _check_allowed()
    sw, sh = get_screen_size()
    _OVERLAY.show("กำลังจับภาพหน้าจอ...")

    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, sw, sh)
    old_obj = gdi32.SelectObject(hdc_mem, hbmp)

    try:
        gdi32.BitBlt(hdc_mem, 0, 0, sw, sh, hdc_screen, 0, 0, SRCCOPY)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = sw
        bmi.bmiHeader.biHeight = -sh  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        buf_size = sw * sh * 4
        buf = ctypes.create_string_buffer(buf_size)
        gdi32.GetDIBits(hdc_mem, hbmp, 0, sh, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        raw_bgra = buf.raw
    finally:
        gdi32.SelectObject(hdc_mem, old_obj)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)

    # Optional nearest-neighbor downscale to keep payload snappy
    out_w, out_h = sw, sh
    if max_width and sw > max_width:
        scale = max_width / sw
        out_w = int(max_width)
        out_h = max(1, int(sh * scale))
        scaled = bytearray(out_w * out_h * 4)
        for dy in range(out_h):
            sy = int(dy / scale)
            s_row = sy * sw * 4
            d_row = dy * out_w * 4
            for dx in range(out_w):
                sx = int(dx / scale)
                sp = s_row + sx * 4
                dp = d_row + dx * 4
                scaled[dp:dp + 4] = raw_bgra[sp:sp + 4]
        raw_bgra = bytes(scaled)

    png_bytes = _bgra_to_png(raw_bgra, out_w, out_h)

    saved_file = ""
    if save_path:
        target = Path(os.path.expanduser(save_path)).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png_bytes)
        saved_file = str(target)

    return {
        "ok": True,
        "screen_width": sw,
        "screen_height": sh,
        "image_width": out_w,
        "image_height": out_h,
        "saved_path": saved_file,
        "size_bytes": len(png_bytes),
        "mime_type": "image/png",
        "base64": "" if saved_file else base64.b64encode(png_bytes).decode("ascii"),
    }
