"""
Lightweight RAM-only Clipboard History (up to 5 items) for WalkType.
- Uses Win32 AddClipboardFormatListener (WM_CLIPBOARDUPDATE): 0% CPU when idle.
- Auto-clears RAM history on Sleep/Hibernate (WM_POWERBROADCAST), Screen Lock (WTS_SESSION_LOCK),
  app exit, and configurable inactivity timeout (default 30 min).
- 3-layer password protection when enabled:
  1. Standard Windows clipboard exclusion formats (ExcludeClipboardContentFromMonitorProcessing,
     CanIncludeInClipboardHistory=0, Clipboard Viewer Ignore)
  2. Focused Win32 password edit controls (ES_PASSWORD / EM_GETPASSWORDCHAR)
  3. Password manager processes (KeePass, Bitwarden, 1Password, etc.)
- Compact themed floating popup:
  - Passive mode after paste/dictation (3.5s auto-hide, pauses on mouse hover, hides immediately on typing)
  - Active keyboard mode via hotkey (Alt+V): Up/Down + Enter, 1-5 direct pick, Esc to cancel
"""
import ctypes
from ctypes import wintypes
import threading
import time
import tkinter as tk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageTk
from app_logger import get_logger
from system_integrations import (
    get_process_name_by_hwnd,
    get_work_area_for_rect,
    apply_window_styles,
    paste_text_into_target,
    _send_vk_combo,
)

logger = get_logger("clipboard_history")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32
wtsapi32 = ctypes.windll.wtsapi32
oleacc = ctypes.windll.oleacc
ole32 = ctypes.windll.ole32

WM_CLOSE = 0x0010
WM_CLIPBOARDUPDATE = 0x031D
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND = 0x0004
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
NOTIFY_FOR_THIS_SESSION = 0

CF_UNICODETEXT = 13
CF_HDROP = 15
ES_PASSWORD = 0x0020
EM_GETPASSWORDCHAR = 0x00D2
GWL_STYLE = -16
VK_CONTROL = 0x11
VK_Z = 0x5A
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
BI_RGB = 0
DIB_RGB_COLORS = 0
WDA_EXCLUDEFROMCAPTURE = 0x00000011


class _BITMAPINFOHEADER(ctypes.Structure):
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


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _hex_to_rgb(hex_str: str):
    s = (hex_str or "#FFFFFF").lstrip("#")
    if len(s) != 6:
        return (255, 255, 255)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except Exception:
        return (255, 255, 255)

PASSWORD_MANAGER_PROCS = {
    "keepass.exe", "keepassxc.exe", "bitwarden.exe", "1password.exe",
    "dashlane.exe", "enpass.exe", "lastpass.exe", "nordpass.exe", "roboform.exe",
}

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_longlong
user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
user32.AddClipboardFormatListener.restype = wintypes.BOOL
user32.RemoveClipboardFormatListener.argtypes = [wintypes.HWND]
user32.RemoveClipboardFormatListener.restype = wintypes.BOOL
user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wintypes.UINT
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardOwner.argtypes = []
user32.GetClipboardOwner.restype = wintypes.HWND
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
wtsapi32.WTSRegisterSessionNotification.argtypes = [wintypes.HWND, wintypes.DWORD]
wtsapi32.WTSRegisterSessionNotification.restype = wintypes.BOOL
wtsapi32.WTSUnRegisterSessionNotification.argtypes = [wintypes.HWND]
wtsapi32.WTSUnRegisterSessionNotification.restype = wintypes.BOOL


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
        ("wReserved2", wintypes.WORD),
        ("wReserved3", wintypes.WORD),
        ("lVal", ctypes.c_longlong),
        ("pad", ctypes.c_longlong),
    ]


# IID_IAccessible = {618736E0-3C3D-11CF-810C-00AA00389B71}
_IID_IACCESSIBLE = _GUID(
    0x618736E0, 0x3C3D, 0x11CF,
    (ctypes.c_ubyte * 8)(0x81, 0x0C, 0x00, 0xAA, 0x00, 0x38, 0x9B, 0x71)
)
_OBJID_CARET = 0xFFFFFFF8

oleacc.AccessibleObjectFromWindow.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)
]
oleacc.AccessibleObjectFromWindow.restype = ctypes.c_long


def _get_caret_rect_via_oleacc(hwnd):
    """Queries IAccessible (OBJID_CARET) for the exact screen rect of the blinking text caret.
    Works across Chrome, Brave, Edge, Electron, VS Code, Telegram, Firefox, Word, and Win32 apps."""
    if not hwnd:
        return None
    co_init_hr = ole32.CoInitialize(None)
    need_uninit = co_init_hr in (0, 1)  # S_OK or S_FALSE
    try:
        ptr = ctypes.c_void_p()
        hr = oleacc.AccessibleObjectFromWindow(hwnd, _OBJID_CARET, ctypes.byref(_IID_IACCESSIBLE), ctypes.byref(ptr))
        if hr != 0 or not ptr.value:
            return None
        vtbl = ctypes.cast(ptr.value, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        acc_loc_fn = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.c_long),
            ctypes.POINTER(ctypes.c_long), ctypes.POINTER(ctypes.c_long),
            _VARIANT
        )(vtbl[22])
        rel_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        lx, ly, lw, lh = ctypes.c_long(), ctypes.c_long(), ctypes.c_long(), ctypes.c_long()
        var_self = _VARIANT()
        var_self.vt = 3  # VT_I4
        var_self.lVal = 0  # CHILDID_SELF
        try:
            hr2 = acc_loc_fn(ptr.value, ctypes.byref(lx), ctypes.byref(ly), ctypes.byref(lw), ctypes.byref(lh), var_self)
        finally:
            rel_fn(ptr.value)
        if hr2 == 0 and lh.value > 0 and lh.value < 300 and (lx.value != 0 or ly.value != 0):
            return (int(lx.value), int(ly.value), int(lx.value + max(1, lw.value)), int(ly.value + lh.value))
    except Exception:
        pass
    finally:
        if need_uninit:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass
    return None


def _get_text_caret_screen_rect(target_hwnd=None):
    """
    Returns (x1, y1, x2, y2) in screen coordinates for the active text caret, or None if unavailable.
    Priority:
      1) IAccessible OBJID_CARET on hwndFocus / foreground window (browsers, Electron, VS Code, Office)
      2) Win32 GetGUIThreadInfo rcCaret + ClientToScreen (classic Win32 Edit/RichEdit, Notepad)
    """
    try:
        fg = target_hwnd or user32.GetForegroundWindow()
        if not fg:
            return None
        tid = user32.GetWindowThreadProcessId(fg, None)
        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        has_gti = bool(user32.GetGUIThreadInfo(tid, ctypes.byref(gti)))

        # 1) Try OBJID_CARET on focused child first, then top-level foreground window
        candidates = []
        if has_gti and gti.hwndFocus:
            candidates.append(gti.hwndFocus)
        if fg not in candidates:
            candidates.append(fg)
        for h in candidates:
            rect = _get_caret_rect_via_oleacc(h)
            if rect is not None:
                return rect

        # 2) Fallback: classic Win32 GetGUIThreadInfo rcCaret
        if has_gti and gti.hwndCaret:
            rc = gti.rcCaret
            if rc.bottom > rc.top and (rc.bottom - rc.top) < 300:
                pt1 = wintypes.POINT(rc.left, rc.top)
                pt2 = wintypes.POINT(rc.right, rc.bottom)
                if user32.ClientToScreen(gti.hwndCaret, ctypes.byref(pt1)) and user32.ClientToScreen(gti.hwndCaret, ctypes.byref(pt2)):
                    if pt1.x != 0 or pt1.y != 0:
                        return (int(pt1.x), int(pt1.y), int(max(pt1.x + 1, pt2.x)), int(pt2.y))
    except Exception:
        pass
    return None


def _compute_smart_popup_position(W: int, H: int, target_hwnd=None):
    """
    Computes a comfortable ("golden middle") screen position (px, py) for the clipboard popup:
    - Anchors near the active text caret (or mouse cursor if caret isn't exposed by the app).
    - Keeps generous vertical clearance (~54 px) so the popup never covers the active input line
      or text right next to the caret.
    - Places ABOVE the caret when typing in the lower half of the screen (chat/comment inputs),
      and BELOW the caret when typing in the upper half (address bar, top of document).
    - Shifts slightly right of the caret so recently typed text to the left stays readable,
      clamping cleanly within the active monitor's work area.
    """
    caret_rect = _get_text_caret_screen_rect(target_hwnd)
    if caret_rect is not None:
        ax1, ay1, ax2, ay2 = caret_rect
        work = get_work_area_for_rect(ax1, ay1, max(1, ax2 - ax1), max(1, ay2 - ay1))
        # Sanity check: ensure caret lies reasonably within monitor work area
        if not (work.left - 80 <= ax1 <= work.right + 80 and work.top - 80 <= ay1 <= work.bottom + 80):
            caret_rect = None

    if caret_rect is None:
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            ax1, ay1, ax2, ay2 = int(pt.x), int(pt.y), int(pt.x + 1), int(pt.y + 18)
            work = get_work_area_for_rect(ax1, ay1, 1, 1)
        else:
            work = get_work_area_for_rect(0, 0, W, H)
            px = int(work.left + (work.right - work.left - W) // 2)
            py = int(work.bottom - H - 84)
            return px, py

    wl, wt, wr, wb = int(work.left), int(work.top), int(work.right), int(work.bottom)
    gap_y = 54
    margin_x = 16
    margin_y = 14
    mid_y = (wt + wb) / 2.0
    ay_mid = (ay1 + ay2) / 2.0

    # Vertical placement: above when caret is in lower half, below when in upper half
    if ay_mid >= mid_y:
        py = ay1 - H - gap_y
        if py < wt + margin_y:
            py = ay2 + gap_y
    else:
        py = ay2 + gap_y
        if py + H > wb - margin_y:
            py = ay1 - H - gap_y

    py = max(wt + margin_y, min(wb - H - margin_y, int(py)))

    # Horizontal placement: slightly right of caret so text to the left stays readable
    px = ax1 + 22
    if px + W > wr - margin_x:
        # Try placing to the left of caret if right edge is tight
        alt_px = ax1 - W - 22
        if alt_px >= wl + margin_x:
            px = alt_px
        else:
            px = wr - W - margin_x
    px = max(wl + margin_x, min(wr - W - margin_x, int(px)))

    # Final safety guard: ensure popup never intersects the expanded caret reading zone
    ex1, ey1, ex2, ey2 = ax1 - 24, ay1 - 32, ax2 + 24, ay2 + 32
    overlaps = not (px + W <= ex1 or px >= ex2 or py + H <= ey1 or py >= ey2)
    if overlaps:
        # Prefer moving vertically away from caret if space exists
        above_y = ay1 - H - gap_y
        below_y = ay2 + gap_y
        if above_y >= wt + margin_y:
            py = int(above_y)
        elif below_y + H <= wb - margin_y:
            py = int(below_y)
        elif ax1 - W - 32 >= wl + margin_x:
            px = int(ax1 - W - 32)
        elif ax2 + 32 + W <= wr - margin_x:
            px = int(ax2 + 32)

    return int(px), int(py)


def _is_focused_password_control() -> bool:
    """
    Checks if the currently focused Win32 control is a password input field.
    Only inspects ES_PASSWORD / EM_GETPASSWORDCHAR on genuine Win32 Edit/RichEdit controls,
    because bit 0x0020 (ES_PASSWORD) has unrelated meanings on Chromium/Qt/Electron/etc.
    (Modern apps & browsers already set ExcludeClipboardContentFromMonitorProcessing /
    CanIncludeInClipboardHistory=0 on password copies.)
    """
    try:
        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        tid = user32.GetWindowThreadProcessId(fg, None)
        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        if not user32.GetGUIThreadInfo(tid, ctypes.byref(gti)) or not gti.hwndFocus:
            return False
        hf = gti.hwndFocus
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hf, cls_buf, 128)
        cls_name = cls_buf.value.lower()
        is_win32_edit = (
            cls_name in ("edit", "tedit", "tmemo", "thundertextbox", "thundertr6textbox")
            or cls_name.startswith("richedit")
        )
        if not is_win32_edit:
            return False
        style = user32.GetWindowLongW(hf, GWL_STYLE)
        if style & ES_PASSWORD:
            return True
        pwd_char = user32.SendMessageW(hf, EM_GETPASSWORDCHAR, 0, 0)
        if pwd_char != 0:
            return True
    except Exception:
        pass
    return False


def _open_clipboard_with_retry(retries: int = 6, delay_s: float = 0.015) -> bool:
    """Opens Win32 clipboard with brief retries to avoid contention right after Ctrl+C."""
    for i in range(retries):
        if user32.OpenClipboard(None):
            return True
        if i + 1 < retries:
            time.sleep(delay_s)
    return False


def _is_clipboard_file_or_non_text() -> bool:
    """Returns True when the current clipboard holds files (CF_HDROP) or non-text data (images, etc.)."""
    if not _open_clipboard_with_retry(retries=3, delay_s=0.01):
        return False
    try:
        if user32.IsClipboardFormatAvailable(CF_HDROP):
            return True
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return True
        return False
    except Exception:
        return False
    finally:
        user32.CloseClipboard()


def _is_explorer_file_view(hwnd) -> bool:
    """Returns True when foreground window is Windows Explorer folder/desktop (not a rename/address Edit box)."""
    if not hwnd:
        return False
    if get_process_name_by_hwnd(hwnd) != "explorer.exe":
        return False
    try:
        tid = user32.GetWindowThreadProcessId(hwnd, None)
        gti = GUITHREADINFO()
        gti.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(tid, ctypes.byref(gti)) and gti.hwndFocus:
            cls_buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(gti.hwndFocus, cls_buf, 128)
            cls_name = cls_buf.value.lower()
            if "edit" in cls_name or "search" in cls_name:
                return False
    except Exception:
        pass
    return True


def _read_clipboard_text_safely(ignore_passwords: bool):
    """
    Reads current CF_UNICODETEXT from Windows clipboard.
    Skips file copies (CF_HDROP) and, when `ignore_passwords` is True, enforces 3-layer password exclusion:
    1) Standard Windows clipboard exclusion formats
    2) Focused Win32 password control (ES_PASSWORD / EM_GETPASSWORDCHAR)
    3) Password manager owner / foreground process
    Returns text str or None.
    """
    if ignore_passwords:
        if _is_focused_password_control():
            return None
        for hwnd in (user32.GetClipboardOwner(), user32.GetForegroundWindow()):
            if hwnd and get_process_name_by_hwnd(hwnd) in PASSWORD_MANAGER_PROCS:
                return None

    if not _open_clipboard_with_retry():
        return None
    try:
        # Never record file/folder copies from Explorer or file managers
        if user32.IsClipboardFormatAvailable(CF_HDROP):
            return None

        if ignore_passwords:
            fmt_exclude = user32.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
            fmt_viewer_ign = user32.RegisterClipboardFormatW("Clipboard Viewer Ignore")
            fmt_can_hist = user32.RegisterClipboardFormatW("CanIncludeInClipboardHistory")
            if (fmt_exclude and user32.IsClipboardFormatAvailable(fmt_exclude)) or (
                fmt_viewer_ign and user32.IsClipboardFormatAvailable(fmt_viewer_ign)
            ):
                return None
            if fmt_can_hist and user32.IsClipboardFormatAvailable(fmt_can_hist):
                h_flag = user32.GetClipboardData(fmt_can_hist)
                if h_flag:
                    ptr = kernel32.GlobalLock(h_flag)
                    if ptr:
                        try:
                            val = ctypes.c_uint32.from_address(ptr).value
                            if val == 0:
                                return None
                        finally:
                            kernel32.GlobalUnlock(h_flag)

        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None
        h_data = user32.GetClipboardData(CF_UNICODETEXT)
        if not h_data:
            return None
        ptr = kernel32.GlobalLock(h_data)
        if not ptr:
            return None
        try:
            text = ctypes.wstring_at(ptr)
            return text
        finally:
            kernel32.GlobalUnlock(h_data)
    except Exception:
        return None
    finally:
        user32.CloseClipboard()


class ClipboardHistoryManager:
    """
    RAM-only clipboard history manager (max 5 items) + themed compact popup picker.
    """
    MAX_ITEMS = 5
    MAX_ITEM_CHARS = 50000

    def __init__(self, tk_root, config_manager, get_target_hwnd=None, post_ui=None):
        self.root = tk_root
        self.config = config_manager
        self.get_target_hwnd = get_target_hwnd
        self._post_ui_fn = post_ui

        self._lock = threading.Lock()
        self._items = []  # list of (text: str, timestamp: float) newest first
        self._suppress_until = 0.0
        self._listener_thread = None
        self._listener_hwnd = None
        self._running = False

        # Popup state
        self._popup = None
        self._popup_active_kb = False  # True when opened/activated via Alt+V for keyboard nav
        self._popup_replace_prev = False  # True when shown right after Ctrl+V / dictation
        self._popup_sel_idx = 0
        self._popup_hover = False
        self._popup_hide_job = None
        self._popup_rows = []
        self._popup_target_hwnd = None
        self._popup_screen_rect = None  # (x1, y1, x2, y2) for outside-click dismissal

        self.refresh_settings()

    def _ui(self, fn):
        if self._post_ui_fn is not None:
            self._post_ui_fn(fn)
        else:
            try:
                self.root.after(0, fn)
            except Exception:
                pass

    def refresh_settings(self):
        self.enabled = bool(self.config.get("clipboard_history_enabled", True))
        self.show_after_paste = bool(self.config.get("clipboard_show_after_paste", True))
        self.ignore_passwords = bool(self.config.get("clipboard_ignore_passwords", True))
        try:
            self.clear_minutes = int(self.config.get("clipboard_clear_minutes", 30))
        except (TypeError, ValueError):
            self.clear_minutes = 30
        if not self.enabled:
            self.clear_history()
            self.root.after(0, self.hide_popup)

    def start(self):
        if self._running:
            return
        self._running = True
        # Seed history with current text clipboard item (if any) so the very next Ctrl+C yields 2 items
        try:
            if self.enabled:
                init_txt = _read_clipboard_text_safely(self.ignore_passwords)
                if init_txt:
                    self.add_item(init_txt)
        except Exception:
            pass
        self._listener_thread = threading.Thread(target=self._listener_loop, daemon=True)
        self._listener_thread.start()
        self._schedule_expiry_check()

    def stop(self):
        self._running = False
        self.clear_history()
        if self._listener_hwnd:
            try:
                user32.PostMessageW(self._listener_hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _schedule_expiry_check(self):
        if not self._running:
            return
        self._prune_expired()
        try:
            self.root.after(30000, self._schedule_expiry_check)
        except Exception:
            pass

    def _prune_expired(self):
        if self.clear_minutes <= 0:
            return
        cutoff = time.time() - (self.clear_minutes * 60)
        with self._lock:
            self._items = [(t, ts) for (t, ts) in self._items if ts >= cutoff]

    def clear_history(self, reason: str = ""):
        with self._lock:
            had = len(self._items)
            self._items.clear()
        if had and reason:
            logger.info("Clipboard history cleared (%s).", reason)

    def get_items(self):
        self._prune_expired()
        with self._lock:
            return [t for (t, _) in self._items]

    def suppress_briefly(self, seconds: float = 1.0):
        """Temporarily ignores WM_CLIPBOARDUPDATE (e.g. during our own dictation paste & clipboard restore)."""
        self._suppress_until = max(self._suppress_until, time.time() + max(0.1, float(seconds)))

    def add_item(self, text: str):
        if not self.enabled or not text:
            return
        cleaned = text.strip()
        if not cleaned or len(text) > self.MAX_ITEM_CHARS:
            return
        now = time.time()
        with self._lock:
            self._items = [(t, ts) for (t, ts) in self._items if t.strip() != cleaned]
            self._items.insert(0, (text, now))
            if len(self._items) > self.MAX_ITEMS:
                self._items = self._items[:self.MAX_ITEMS]

    def record_dictated_text(self, text: str, target_hwnd=None):
        """Called after voice dictation finishes: records text & optionally shows passive picker."""
        if not self.enabled or not text:
            return
        self.add_item(text.strip())
        if self.show_after_paste and len(self.get_items()) >= 2:
            self._ui(lambda: self.show_popup(keyboard_mode=False, replace_prev=True, target_hwnd=target_hwnd))

    def on_user_paste_detected(self):
        """Called when user presses Ctrl+V in any app. Skips file/image pastes and Explorer folder views."""
        if not self.enabled or not self.show_after_paste:
            return
        if time.time() < self._suppress_until:
            return
        if _is_clipboard_file_or_non_text():
            return
        fg = user32.GetForegroundWindow()
        if _is_explorer_file_view(fg):
            return
        if len(self.get_items()) < 2:
            return
        self._ui(lambda: self.root.after(80, lambda: self.show_popup(keyboard_mode=False, replace_prev=True, target_hwnd=fg)))

    def on_hotkey_pressed(self):
        """Called when user presses the Clipboard History hotkey (default Alt+V)."""
        if not self.enabled:
            return
        items = self.get_items()
        if not items:
            return
        fg = user32.GetForegroundWindow()
        self._ui(lambda: self._toggle_or_cycle_keyboard_popup(fg))

    def is_keyboard_mode_active(self) -> bool:
        return bool(self._popup is not None and self._popup_active_kb)

    def is_passive_popup_visible(self) -> bool:
        return bool(self._popup is not None and not self._popup_active_kb)

    def handle_popup_key(self, action: str):
        """Called from keyboard hook while popup is in active keyboard mode."""
        self._ui(lambda a=action: self._dispatch_popup_key(a))

    def dismiss_passive_on_typing(self):
        if self._popup is not None and not self._popup_active_kb:
            self._ui(self.hide_popup)

    def dismiss_on_any_typing(self):
        if self._popup is not None:
            self._ui(self.hide_popup)

    def dismiss_if_outside_click(self, screen_x: int, screen_y: int):
        """Immediately hides popup (both passive and Alt+V keyboard mode) when user clicks outside it."""
        if self._popup is None:
            return
        rect = self._popup_screen_rect
        if rect is not None:
            x1, y1, x2, y2 = rect
            if x1 <= screen_x <= x2 and y1 <= screen_y <= y2:
                return
        self._ui(self.hide_popup)

    def _listener_wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_CLIPBOARDUPDATE:
            if self.enabled and time.time() >= self._suppress_until:
                txt = _read_clipboard_text_safely(self.ignore_passwords)
                if txt:
                    self.add_item(txt)
            return 0
        elif msg == WM_POWERBROADCAST and wparam == PBT_APMSUSPEND:
            self.clear_history("system sleep")
            return 0
        elif msg == WM_WTSSESSION_CHANGE and wparam == WTS_SESSION_LOCK:
            self.clear_history("screen lock")
            return 0
        elif msg == WM_CLOSE:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _listener_loop(self):
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"WalkTypeClipListener_{id(self)}"
        self._wnd_proc_ref = WNDPROC(self._listener_wnd_proc)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wnd_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        self._listener_hwnd = user32.CreateWindowExW(
            0, class_name, "WalkTypeClipWnd", 0, 0, 0, 0, 0, 0, 0, hinst, None
        )
        if not self._listener_hwnd:
            return

        user32.AddClipboardFormatListener(self._listener_hwnd)
        try:
            wtsapi32.WTSRegisterSessionNotification(self._listener_hwnd, NOTIFY_FOR_THIS_SESSION)
        except Exception:
            pass

        msg = wintypes.MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        try:
            user32.RemoveClipboardFormatListener(self._listener_hwnd)
            wtsapi32.WTSUnRegisterSessionNotification(self._listener_hwnd)
            user32.DestroyWindow(self._listener_hwnd)
        except Exception:
            pass
        self._listener_hwnd = None

    # ---------------- Compact Themed Popup UI (with authentic Liquid Glass) ----------------

    def _capture_screen_region(self, x, y, w, h, exclude_hwnd=None):
        """Captures live desktop/windows behind the popup (temporarily excluding popup only during 2ms BitBlt)."""
        if exclude_hwnd:
            try:
                user32.SetWindowDisplayAffinity(exclude_hwnd, WDA_EXCLUDEFROMCAPTURE)
            except Exception:
                pass
        try:
            hdc_screen = user32.GetDC(0)
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
            old_bmp = gdi32.SelectObject(hdc_mem, hbmp)
            gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, int(x), int(y), SRCCOPY | CAPTUREBLT)

            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = w
            bmi.bmiHeader.biHeight = -h
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = BI_RGB

            buf = ctypes.create_string_buffer(w * h * 4)
            gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)

            gdi32.SelectObject(hdc_mem, old_bmp)
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_screen)
            return Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
        except Exception:
            return None
        finally:
            if exclude_hwnd:
                try:
                    user32.SetWindowDisplayAffinity(exclude_hwnd, 0)
                except Exception:
                    pass

    def _render_liquid_glass_card(self, wx, wy, W, H, x1, y1, cw, ch, rad, exclude_hwnd=None):
        """
        Renders the exact same optical Liquid Glass effect as DictationWidget:
        live screen capture + SDF rounded-rect edge refraction + RGB dispersion + GaussianBlur(11)
        + white frost / custom tint gradient + asymmetric white Fresnel specular rim + soft drop shadow.
        Returns (PhotoImage, is_light_bg: bool).
        """
        pad = 8
        screen_large = self._capture_screen_region(wx - pad, wy - pad, W + 2 * pad, H + 2 * pad, exclude_hwnd=exclude_hwnd)
        if screen_large is None:
            screen_large = Image.new("RGB", (W + 2 * pad, H + 2 * pad), (24, 32, 44))

        bg_crop = screen_large.crop((pad, pad, pad + W, pad + H)).convert("RGBA")

        # Rounded-rect SDF for smooth edge refraction & Fresnel rim
        yg, xg = np.mgrid[0:ch, 0:cw].astype(np.float32)
        cx_clamped = np.clip(xg, rad, cw - rad - 1)
        cy_clamped = np.clip(yg, rad, ch - rad - 1)
        dx = xg - cx_clamped
        dy = yg - cy_clamped
        dist = np.hypot(dx, dy)

        edge_t = np.clip((dist - (rad - 8.5)) / 8.5, 0.0, 1.0)
        smooth_lens = edge_t * edge_t * (3.0 - 2.0 * edge_t)
        disp_base = np.sin(smooth_lens * np.pi) * 4.0
        ang = np.arctan2(dy, dx)
        cos_a = np.cos(ang)
        sin_a = np.sin(ang)

        arr_large = np.array(screen_large, dtype=np.float32)
        lw, lh = W + 2 * pad, H + 2 * pad

        def _sample(ch_idx, scale):
            sx = np.clip(xg + x1 + pad - cos_a * disp_base * scale, 0, lw - 1.001)
            sy = np.clip(yg + y1 + pad - sin_a * disp_base * scale, 0, lh - 1.001)
            x0 = sx.astype(np.int32)
            y0 = sy.astype(np.int32)
            x1i = x0 + 1
            y1i = y0 + 1
            fx = sx - x0
            fy = sy - y0
            ch_arr = arr_large[:, :, ch_idx]
            return (
                ch_arr[y0, x0] * (1.0 - fx) * (1.0 - fy)
                + ch_arr[y0, x1i] * fx * (1.0 - fy)
                + ch_arr[y1i, x0] * (1.0 - fx) * fy
                + ch_arr[y1i, x1i] * fx * fy
            )

        refracted = np.stack([
            _sample(0, 1.12),
            _sample(1, 1.00),
            _sample(2, 0.88),
        ], axis=-1).clip(0, 255).astype(np.uint8)

        card_blur = Image.fromarray(refracted, mode="RGB").filter(ImageFilter.GaussianBlur(radius=11)).convert("RGBA")

        # Adaptive luminance sensing (same threshold as DictationWidget so both agree on the same background)
        r_m, g_m, b_m, _ = card_blur.resize((1, 1)).getpixel((0, 0))
        lum = 0.2126 * r_m + 0.7152 * g_m + 0.0722 * b_m
        is_light = lum > 142.0

        # Frost / custom tint gradient tuned for crisp clipboard text legibility:
        # - On dark backgrounds: subtle dark smoked-glass tint so white text pops cleanly over mid-dark surfaces
        # - On light backgrounds: brighter frosted white glass so black text pops cleanly over light surfaces
        custom_tint = (
            self.config.get_theme_color("liquid_glass", "widgetlight")
            if is_light else self.config.get_theme_color("liquid_glass", "widget")
        ) or self.config.get_theme_color("liquid_glass", "widget") or "#FFFFFF"
        tr_c, tg_c, tb_c = _hex_to_rgb(custom_tint)
        is_white = (tr_c >= 245 and tg_c >= 245 and tb_c >= 245)

        arr_tint = np.zeros((ch, cw, 4), dtype=np.uint8)
        if is_white:
            if is_light:
                # Brighter translucent milky frost for high contrast with black text
                arr_tint[:, :, 0] = 255
                arr_tint[:, :, 1] = 255
                arr_tint[:, :, 2] = 255
                alphas = np.linspace(152, 118, ch, dtype=np.float32)
                arr_tint[:, :, 3] = alphas[:, None].astype(np.uint8)
                card_blur.alpha_composite(Image.fromarray(arr_tint, mode="RGBA"))
            else:
                # Subtle translucent smoked dark glass for high contrast with white text
                arr_tint[:, :, 0] = 10
                arr_tint[:, :, 1] = 14
                arr_tint[:, :, 2] = 22
                alphas = np.linspace(108, 128, ch, dtype=np.float32)
                arr_tint[:, :, 3] = alphas[:, None].astype(np.uint8)
                card_blur.alpha_composite(Image.fromarray(arr_tint, mode="RGBA"))

                # Delicate top glass highlight sheen to preserve liquid-glass depth
                sheen = np.zeros((ch, cw, 4), dtype=np.uint8)
                sheen[:, :, 0] = 255
                sheen[:, :, 1] = 255
                sheen[:, :, 2] = 255
                sheen_h = max(1, int(ch * 0.32))
                sheen[:sheen_h, :, 3] = np.linspace(28, 0, sheen_h, dtype=np.float32)[:, None].astype(np.uint8)
                card_blur.alpha_composite(Image.fromarray(sheen, mode="RGBA"))
        else:
            arr_tint[:, :, 0] = tr_c
            arr_tint[:, :, 1] = tg_c
            arr_tint[:, :, 2] = tb_c
            top_a = 158 if is_light else 142
            mid_a = 108 if is_light else 96
            bot_a = 132 if is_light else 118
            half = ch // 2
            alphas = np.concatenate([
                np.linspace(top_a, mid_a, half, endpoint=False, dtype=np.float32),
                np.linspace(mid_a, bot_a, ch - half, dtype=np.float32),
            ])
            arr_tint[:, :, 3] = alphas[:, None].astype(np.uint8)
            card_blur.alpha_composite(Image.fromarray(arr_tint, mode="RGBA"))

        # Fresnel rim & asymmetric top-left specular edge stroke
        custom_acc = self.config.get_theme_color("liquid_glass", "accent")
        if custom_acc:
            ar, ag, ab = _hex_to_rgb(custom_acc)
        elif not is_white:
            ar = int(min(255, tr_c + (255 - tr_c) * 0.65))
            ag = int(min(255, tg_c + (255 - tg_c) * 0.65))
            ab = int(min(255, tb_c + (255 - tb_c) * 0.65))
        else:
            ar, ag, ab = (255, 255, 255)

        edge_fade = np.clip((1.0 - xg / max(1.0, cw)) * 0.55 + (1.0 - yg / max(1.0, ch)) * 0.55, 0.06, 1.0)
        fresnel = np.clip((dist - (rad - 3.5)) / 3.5, 0.0, 1.0) * edge_fade
        fresnel_layer = np.zeros((ch, cw, 4), dtype=np.uint8)
        fresnel_layer[:, :, 0] = ar
        fresnel_layer[:, :, 1] = ag
        fresnel_layer[:, :, 2] = ab
        fresnel_layer[:, :, 3] = np.clip(fresnel * 70.0, 0, 255).astype(np.uint8)
        card_blur.alpha_composite(Image.fromarray(fresnel_layer, mode="RGBA"))

        stroke_img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        ImageDraw.Draw(stroke_img).rounded_rectangle([1, 1, cw - 2, ch - 2], radius=rad, outline=(ar, ag, ab, 255), width=1)
        arr_st = np.array(stroke_img)
        arr_st[:, :, 3] = (arr_st[:, :, 3].astype(np.float32) * edge_fade).astype(np.uint8)
        card_blur.alpha_composite(Image.fromarray(arr_st, mode="RGBA"))

        # Soft feathered drop shadow + rounded card mask
        card_mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(card_mask).rounded_rectangle([x1, y1, x1 + cw - 1, y1 + ch - 1], radius=rad, fill=255)

        shadow_mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(shadow_mask).rounded_rectangle([x1, y1 + 4, x1 + cw - 1, y1 + ch + 3], radius=rad, fill=85)
        shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(radius=6))

        shadow_black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        bg_with_shadow = Image.composite(shadow_black, bg_crop, shadow_mask)

        # Paste rounded card onto bg_with_shadow using local rounded mask
        local_mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(local_mask).rounded_rectangle([0, 0, cw - 1, ch - 1], radius=rad, fill=255)
        bg_with_shadow.paste(card_blur, (x1, y1), local_mask)

        arr_bg = np.array(bg_with_shadow)
        arr_cm = np.array(card_mask)
        arr_sm = np.array(shadow_mask)
        active = (arr_cm > 0) | (arr_sm > 3)

        arr_final = np.full((H, W, 4), (1, 1, 1, 255), dtype=np.uint8)
        arr_final[active] = arr_bg[active]
        return ImageTk.PhotoImage(Image.fromarray(arr_final, mode="RGBA")), is_light

    def _get_popup_colors(self, is_glass_light: bool = False):
        theme = self.config.get("theme", "dark")
        if theme == "liquid_glass":
            if is_glass_light:
                fg = self.config.get_theme_color("liquid_glass", "text_light_bg") or "#000000"
                return {
                    "bg": "", "border": "#000000", "fg": fg,
                    "muted": "#1F2937", "sel_outline": "#000000", "sel_bg": "", "accent": fg,
                }
            else:
                fg = self.config.get_theme_color("liquid_glass", "text_dark_bg") or "#FFFFFF"
                return {
                    "bg": "", "border": "#FFFFFF", "fg": fg,
                    "muted": "#E2ECFA", "sel_outline": "#FFFFFF", "sel_bg": "", "accent": fg,
                }
        elif theme in ("silver", "light"):
            return {
                "bg": "#EAECEF", "border": "#B8BDCB", "fg": "#1A1D24",
                "muted": "#5C6372", "sel_bg": "#D4D9E4", "sel_outline": "#B8BDCB", "accent": "#B81D24",
            }
        elif theme == "cyber_amber":
            return {
                "bg": "#15161A", "border": "#FFD600", "fg": "#EDEDF2",
                "muted": "#9A9CAE", "sel_bg": "#252631", "sel_outline": "#FFD600", "accent": "#FFD600",
            }
        elif theme == "metal":
            return {
                "bg": "#18181D", "border": "#D4AF37", "fg": "#F5ECD2",
                "muted": "#AFA07A", "sel_bg": "#272520", "sel_outline": "#D4AF37", "accent": "#D4AF37",
            }
        else:
            return {
                "bg": "#18181C", "border": "#363642", "fg": "#EDEDF2",
                "muted": "#8A8C9E", "sel_bg": "#262834", "sel_outline": "#60CDFF", "accent": "#60CDFF",
            }

    def _toggle_or_cycle_keyboard_popup(self, target_hwnd):
        items = self.get_items()
        if not items:
            return
        if self._popup is not None and self._popup.winfo_exists():
            if not self._popup_active_kb:
                self._popup_active_kb = True
                self._popup_sel_idx = 1 if len(items) > 1 else 0
                self._redraw_popup_canvas()
            else:
                self._popup_sel_idx = (self._popup_sel_idx + 1) % len(items)
                self._redraw_popup_canvas()
            if not self._popup_hover:
                self._reset_hide_timer(10000)
            return

        self.show_popup(keyboard_mode=True, replace_prev=False, target_hwnd=target_hwnd)

    def _dispatch_popup_key(self, action: str):
        if self._popup is None or not self._popup.winfo_exists() or not self._popup_active_kb:
            return
        items = self.get_items()
        if not items:
            self.hide_popup()
            return
        if action == "esc":
            self.hide_popup()
        elif action == "up":
            self._popup_sel_idx = (self._popup_sel_idx - 1) % len(items)
            self._redraw_popup_canvas()
            if not self._popup_hover:
                self._reset_hide_timer(10000)
        elif action == "down":
            self._popup_sel_idx = (self._popup_sel_idx + 1) % len(items)
            self._redraw_popup_canvas()
            if not self._popup_hover:
                self._reset_hide_timer(10000)
        elif action == "enter":
            self._pick_item(self._popup_sel_idx)
        elif action.startswith("num_"):
            idx = int(action.split("_")[1]) - 1
            if 0 <= idx < len(items):
                self._pick_item(idx)

    @staticmethod
    def _draw_rounded_rect(canvas, x1, y1, x2, y2, r, **kwargs):
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return canvas.create_polygon(pts, smooth=True, **kwargs)

    def _redraw_popup_canvas(self):
        if not hasattr(self, "_popup_canvas") or not self._popup_canvas or not self._popup_canvas.winfo_exists():
            return
        cv = self._popup_canvas
        cv.delete("all")
        theme = self.config.get("theme", "dark")
        c = self._get_popup_colors(is_glass_light=getattr(self, "_popup_glass_light", False))
        x1, y1, cw, ch, rad = self._popup_card_geom

        if theme == "liquid_glass" and getattr(self, "_popup_glass_photo", None) is not None:
            cv.create_image(0, 0, image=self._popup_glass_photo, anchor="nw")
        else:
            self._draw_rounded_rect(cv, x1, y1, x1 + cw, y1 + ch, rad, fill=c["bg"], outline=c["border"], width=1.2)

        from i18n import tr
        hk_label = self.config.get("clipboard_hotkey", "Alt+V")
        cv.create_text(
            x1 + 14, y1 + 15,
            text=f"{tr('clip_popup_title')}  ({hk_label})",
            font=("Segoe UI Semibold", 8),
            fill=c["muted"],
            anchor="w"
        )

        row_y = y1 + 29
        row_h = 24
        self._popup_row_bounds = []
        for idx, txt in enumerate(self._popup_items_snapshot):
            ry1 = row_y + idx * row_h
            ry2 = ry1 + row_h - 2
            self._popup_row_bounds.append((idx, ry1, ry2))

            if idx == self._popup_sel_idx:
                if theme == "liquid_glass":
                    self._draw_rounded_rect(
                        cv, x1 + 8, ry1, x1 + cw - 8, ry2, 7,
                        fill="", outline=c["sel_outline"], width=1.2
                    )
                else:
                    self._draw_rounded_rect(
                        cv, x1 + 8, ry1, x1 + cw - 8, ry2, 7,
                        fill=c["sel_bg"], outline="", width=0
                    )

            preview = " ".join(txt.splitlines()).strip()
            if len(preview) > 42:
                preview = preview[:39] + "…"

            mid_y = (ry1 + ry2) / 2.0
            cv.create_text(
                x1 + 20, mid_y,
                text=f"{idx + 1}",
                font=("Consolas", 8, "bold"),
                fill=c["accent"],
                anchor="center"
            )
            cv.create_text(
                x1 + 34, mid_y,
                text=preview,
                font=("Segoe UI", 9, "bold" if (theme == "liquid_glass" and idx == self._popup_sel_idx) else "normal"),
                fill=c["fg"],
                anchor="w"
            )

    def show_popup(self, keyboard_mode: bool = False, replace_prev: bool = False, target_hwnd=None):
        items = self.get_items()
        if not items:
            return

        self.hide_popup()
        self._popup_active_kb = keyboard_mode
        self._popup_replace_prev = replace_prev
        self._popup_sel_idx = 1 if (replace_prev and len(items) > 1) else 0
        self._popup_hover = False
        self._popup_target_hwnd = target_hwnd or (self.get_target_hwnd() if self.get_target_hwnd else None)
        self._popup_items_snapshot = list(items[:self.MAX_ITEMS])
        self._popup_row_bounds = []
        self._popup_glass_photo = None
        self._popup_glass_light = False

        theme = self.config.get("theme", "dark")
        is_glass = (theme == "liquid_glass")

        cw = 326
        ch = 38 + len(self._popup_items_snapshot) * 24
        rad = 18 if is_glass else 14
        pad_x = 12 if is_glass else 4
        pad_top = 6 if is_glass else 4
        pad_bot = 14 if is_glass else 4
        W = cw + pad_x * 2
        H = ch + pad_top + pad_bot
        self._popup_card_geom = (pad_x, pad_top, cw, ch, rad)

        # Position smartly near the active text caret without overlapping the input line
        px, py = _compute_smart_popup_position(W, H, target_hwnd=self._popup_target_hwnd)

        # Capture live background BEFORE creating the popup window so it never captures itself
        if is_glass:
            try:
                photo, is_light = self._render_liquid_glass_card(px, py, W, H, pad_x, pad_top, cw, ch, rad, exclude_hwnd=None)
                self._popup_glass_photo = photo
                self._popup_glass_light = is_light
            except Exception as e:
                logger.debug("Liquid glass clipboard render fallback: %s", e)

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="#010101")
        win.wm_attributes("-transparentcolor", "#010101")
        win.geometry(f"{W}x{H}+{px}+{py}")
        self._popup = win
        self._popup_screen_rect = (px, py, px + W, py + H)

        cv = tk.Canvas(win, width=W, height=H, bg="#010101", highlightthickness=0, bd=0, cursor="hand2")
        cv.pack(fill="both", expand=True)
        self._popup_canvas = cv

        win.update_idletasks()
        apply_window_styles(win)

        def _hit_row(ey):
            for idx, ry1, ry2 in self._popup_row_bounds:
                if ry1 <= ey <= ry2:
                    return idx
            return None

        def _on_motion(e):
            idx = _hit_row(e.y)
            if idx is not None and idx != self._popup_sel_idx:
                self._popup_sel_idx = idx
                self._redraw_popup_canvas()

        def _on_click(e):
            idx = _hit_row(e.y)
            if idx is not None:
                self._pick_item(idx)

        cv.bind("<Motion>", _on_motion)
        cv.bind("<Button-1>", _on_click)
        win.bind("<Enter>", self._on_popup_enter)
        win.bind("<Leave>", self._on_popup_leave)

        self._redraw_popup_canvas()
        try:
            from sound_effects import play_event_sound
            play_event_sound(self.config, "clip_open")
        except Exception:
            pass

        if keyboard_mode:
            self._reset_hide_timer(10000)
        else:
            self._reset_hide_timer(3600)

    def _on_popup_enter(self, event=None):
        self._popup_hover = True
        self._cancel_hide_timer()

    def _on_popup_leave(self, event=None):
        self._popup_hover = False
        self._reset_hide_timer(4000 if self._popup_active_kb else 1500)

    def _cancel_hide_timer(self):
        if self._popup_hide_job is not None:
            try:
                self.root.after_cancel(self._popup_hide_job)
            except Exception:
                pass
            self._popup_hide_job = None

    def _reset_hide_timer(self, delay_ms: int):
        self._cancel_hide_timer()
        self._popup_hide_job = self.root.after(delay_ms, self.hide_popup)

    def hide_popup(self):
        self._cancel_hide_timer()
        self._popup_active_kb = False
        self._popup_rows = []
        self._popup_row_bounds = []
        self._popup_glass_photo = None
        self._popup_screen_rect = None
        if self._popup is not None:
            try:
                self._popup.destroy()
            except Exception:
                pass
            self._popup = None

    def _pick_item(self, idx: int):
        items = self.get_items()
        if idx < 0 or idx >= len(items):
            self.hide_popup()
            return
        chosen = items[idx]
        replace_prev = self._popup_replace_prev
        target_hwnd = self._popup_target_hwnd
        self.hide_popup()

        # Move chosen item to top & suppress self-triggered WM_CLIPBOARDUPDATE briefly
        self._suppress_until = time.time() + 0.6
        self.add_item(chosen)
        try:
            from sound_effects import play_event_sound
            play_event_sound(self.config, "clip_pick")
        except Exception:
            pass

        def _do_insert():
            try:
                if replace_prev and idx > 0:
                    # Undo the just-pasted item before inserting the newly chosen one
                    _send_vk_combo(VK_CONTROL, VK_Z)
                    time.sleep(0.05)
                paste_text_into_target(chosen, target_hwnd=target_hwnd, restore_clipboard=False)
            except Exception as e:
                logger.warning("Clipboard history insert error: %s", e)

        threading.Thread(target=_do_insert, daemon=True).start()
