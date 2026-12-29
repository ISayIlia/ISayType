import ctypes
from ctypes import wintypes
import threading
import time
import math
import struct
import io
import wave
import winsound
import os
import pyperclip

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32

# Win32 Constants
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_USER = 0x0400
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
GA_ROOT = 2

# Taskbar Embedding & Window Placement Constants
GWLP_HWNDPARENT = -8
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT
]
user32.SetWindowPos.restype = wintypes.BOOL

KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1

SPI_GETWORKAREA = 0x0030
MONITOR_DEFAULTTONEAREST = 2

# VK Code Dictionary for F1..F12 and common keys
VK_MAP = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73,
    "F5": 0x74, "F6": 0x75, "F7": 0x76, "F8": 0x77,
    "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
    "PAUSE": 0x13, "SCROLLLOCK": 0x91, "INSERT": 0x2D
}

# 64-bit Compatible Windows Structures
ULONG_PTR = ctypes.c_ulonglong
LONG_PTR = ctypes.c_longlong

def set_window_long_ptr(hwnd, nIndex, dwNewLong):
    """64-bit safe wrapper for SetWindowLongPtrW / SetWindowLongW."""
    fn = getattr(user32, 'SetWindowLongPtrW', user32.SetWindowLongW)
    fn.argtypes = [wintypes.HWND, ctypes.c_int, LONG_PTR]
    fn.restype = LONG_PTR
    return fn(hwnd, nIndex, dwNewLong)

class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG)
    ]

class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD)
    ]

def get_work_area_for_rect(x, y, w, h):
    """Returns the usable desktop work area (RECT) for the monitor containing the widget."""
    try:
        pt = wintypes.POINT(int(x + w // 2), int(y + h // 2))
        hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        if hmon:
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                return mi.rcWork
    except Exception:
        pass
    rc = RECT()
    user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rc), 0)
    return rc


# ---------------- Video Player & Fullscreen Detection ----------------

VIDEO_PLAYER_PROCESSES = {
    "vlc.exe", "potplayer.exe", "potplayer64.exe", "potplayermini.exe", "potplayermini64.exe",
    "mpc-hc.exe", "mpc-hc64.exe", "mpc-be.exe", "mpc-be64.exe",
    "wmplayer.exe", "mpv.exe", "kmplayer.exe", "kmplayer64.exe",
    "gom.exe", "gom64.exe", "kodi.exe", "zoomplayer.exe", "zplayer.exe",
    "smplayer.exe", "bsplayer.exe", "plex.exe", "plexmediaplayer.exe"
}

def get_process_name_by_hwnd(hwnd):
    if not hwnd or not user32.IsWindow(hwnd):
        return ""
    try:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return ""
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        res = kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size))
        kernel32.CloseHandle(hproc)
        if res:
            return os.path.basename(buf.value).lower()
    except Exception:
        pass
    return ""

def is_window_fullscreen(hwnd):
    """Checks if window covers the entire monitor (fullscreen video/app)."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False
    try:
        class_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_buf, 256)
        if class_buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "NotifyIconOverflowWindow"):
            return False

        hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if not hmon:
            return False

        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return False

        wrect = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(wrect)):
            return False

        return (
            wrect.left <= mi.rcMonitor.left and
            wrect.top <= mi.rcMonitor.top and
            wrect.right >= mi.rcMonitor.right and
            wrect.bottom >= mi.rcMonitor.bottom
        )
    except Exception:
        return False

def is_video_player_active(hwnd):
    """Returns True if the given foreground window is a video player or fullscreen video."""
    if not hwnd or not user32.IsWindow(hwnd):
        return False

    pname = get_process_name_by_hwnd(hwnd)
    if pname in VIDEO_PLAYER_PROCESSES:
        return True

    title_buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, title_buf, 512)
    title_lower = title_buf.value.lower()

    if pname == "applicationframehost.exe":
        if any(v in title_lower for v in ("кино и тв", "films & tv", "media player", "проигрыватель")):
            return True

    if is_window_fullscreen(hwnd):
        return True

    return False


# ---------------- Key / Input Parsing & Simulation ----------------

def parse_hotkey(hotkey_str):
    """
    Parses hotkeys like 'F8', 'Ctrl+F8', 'Shift+F8', 'Alt+F8', 'F7', 'Ctrl+F7', etc.
    Returns (modifiers, vk_code).
    """
    if not hotkey_str or hotkey_str.upper() == "NONE":
        return (0, 0)

    parts = [p.strip().upper() for p in hotkey_str.split("+")]
    modifiers = MOD_NOREPEAT
    key_name = parts[-1]

    for mod in parts[:-1]:
        if mod in ("CTRL", "CONTROL"):
            modifiers |= MOD_CONTROL
        elif mod in ("SHIFT",):
            modifiers |= MOD_SHIFT
        elif mod in ("ALT",):
            modifiers |= MOD_ALT
        elif mod in ("WIN", "SUPER"):
            modifiers |= MOD_WIN

    vk = VK_MAP.get(key_name, 0)
    if vk == 0 and len(key_name) == 1 and ('A' <= key_name <= 'Z' or '0' <= key_name <= '9'):
        vk = ord(key_name)

    return (modifiers, vk)

# 64-bit Compatible Windows INPUT Structures (Correct 40 bytes)
ULONG_PTR = ctypes.c_ulonglong

class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR)
    ]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR)
    ]

class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD)
    ]

class INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT)
    ]

class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", INPUT_UNION)
    ]


def ensure_target_foreground(target_hwnd):
    """Ensures target application has active focus, unlocking Windows foreground lock."""
    if not target_hwnd or not user32.IsWindow(target_hwnd):
        return

    try:
        current_thread = kernel32.GetCurrentThreadId()
        target_thread = user32.GetWindowThreadProcessId(target_hwnd, None)
        if current_thread != target_thread:
            user32.AttachThreadInput(current_thread, target_thread, True)
            user32.SetForegroundWindow(target_hwnd)
            user32.SetFocus(target_hwnd)
            user32.AttachThreadInput(current_thread, target_thread, False)
        else:
            user32.SetForegroundWindow(target_hwnd)
    except Exception:
        # Alt-key trick fallback to bypass foreground lock
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(target_hwnd)


def _send_vk_combo(vk_mod, vk_key):
    """Sends a reliable hardware-level key combination (e.g. Ctrl+V) via Win32 SendInput."""
    def _make_key(vk, flags=0):
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki.wVk = vk
        inp.u.ki.wScan = user32.MapVirtualKeyW(vk, 0)
        inp.u.ki.dwFlags = flags
        return inp

    # Ensure Shift/Alt aren't logically stuck from hotkey release
    for stuck_vk in (0x10, 0x12):  # VK_SHIFT, VK_MENU
        if user32.GetAsyncKeyState(stuck_vk) & 0x8000:
            up = _make_key(stuck_vk, KEYEVENTF_KEYUP)
            user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))

    seq_down = (INPUT * 2)(_make_key(vk_mod, 0), _make_key(vk_key, 0))
    user32.SendInput(2, seq_down, ctypes.sizeof(INPUT))
    time.sleep(0.025)
    seq_up = (INPUT * 2)(_make_key(vk_key, KEYEVENTF_KEYUP), _make_key(vk_mod, KEYEVENTF_KEYUP))
    user32.SendInput(2, seq_up, ctypes.sizeof(INPUT))


def paste_text_into_target(text, target_hwnd=None, restore_clipboard=True):
    """
    Instantly and automatically pastes text into the active field in ANY program.
    Uses Win32 SendInput Ctrl+V with reliable foreground restoration and optional clipboard preservation.
    """
    if not text:
        return

    from app_logger import get_logger
    _log = get_logger("input")

    # Add trailing space for natural speech flow
    if not text.endswith(" "):
        text = text + " "

    old_clip = None
    if restore_clipboard:
        try:
            old_clip = pyperclip.paste()
        except Exception:
            old_clip = None

    try:
        pyperclip.copy(text)
    except Exception as e:
        _log.error("Clipboard copy error: %s", e)
        return

    target_proc = get_process_name_by_hwnd(target_hwnd) if target_hwnd else "unknown"
    ensure_target_foreground(target_hwnd)
    time.sleep(0.08)

    try:
        VK_CONTROL = 0x11
        VK_V = 0x56
        _send_vk_combo(VK_CONTROL, VK_V)
        _log.info("Pasted %d chars into '%s' (hwnd=%s)", len(text), target_proc, target_hwnd)
    except Exception as e:
        _log.error("SendInput Ctrl+V failed for '%s': %s", target_proc, e)

    if restore_clipboard and old_clip is not None:
        # Wait briefly so target apps (including Electron/browsers) finish reading Ctrl+V
        time.sleep(0.18)
        try:
            pyperclip.copy(old_clip)
        except Exception:
            pass


def type_unicode_text(text, target_hwnd=None):
    """Types unicode characters directly via SendInput using the fixed 40-byte struct."""
    if not text:
        return

    if not text.endswith(" "):
        text = text + " "

    ensure_target_foreground(target_hwnd)
    time.sleep(0.04)

    for char in text:
        code = ord(char)
        # Key down
        inp_down = INPUT()
        inp_down.type = INPUT_KEYBOARD
        inp_down.u.ki.wVk = 0
        inp_down.u.ki.wScan = code
        inp_down.u.ki.dwFlags = KEYEVENTF_UNICODE

        # Key up
        inp_up = INPUT()
        inp_up.type = INPUT_KEYBOARD
        inp_up.u.ki.wVk = 0
        inp_up.u.ki.wScan = code
        inp_up.u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP

        inputs = (INPUT * 2)(inp_down, inp_up)
        user32.SendInput(2, inputs, ctypes.sizeof(INPUT))
        time.sleep(0.002)


def type_text_into_target(text, target_hwnd=None, mode="paste", restore_clipboard=True):
    """High-level dispatcher for automated text insertion."""
    if mode == "unicode":
        type_unicode_text(text, target_hwnd)
    else:
        paste_text_into_target(text, target_hwnd, restore_clipboard=restore_clipboard)


def apply_live_text_diff(old_text: str, new_text: str, target_hwnd=None):
    """
    Incrementally updates live-streamed text in the target window with zero flicker:
    keeps the longest common prefix, sends only the minimal Backspaces for changed tail chars,
    and types only the new suffix via SendInput KEYEVENTF_UNICODE (never touches clipboard).
    Uses SYNTHETIC_EXTRA_INFO (0x57545357) so LayoutSwitcher ignores these keystrokes.
    """
    if old_text == new_text:
        return

    lcp = 0
    max_len = min(len(old_text), len(new_text))
    while lcp < max_len and old_text[lcp] == new_text[lcp]:
        lcp += 1

    del_count = len(old_text) - lcp
    ins_text = new_text[lcp:]
    if del_count == 0 and not ins_text:
        return

    if target_hwnd and user32.GetForegroundWindow() != target_hwnd:
        ensure_target_foreground(target_hwnd)
        time.sleep(0.02)

    SYNTHETIC_TAG = 0x57545357
    VK_BACK = 0x08
    events = []

    for _ in range(del_count):
        down = INPUT()
        down.type = INPUT_KEYBOARD
        down.u.ki.wVk = VK_BACK
        down.u.ki.wScan = user32.MapVirtualKeyW(VK_BACK, 0)
        down.u.ki.dwFlags = 0
        down.u.ki.dwExtraInfo = SYNTHETIC_TAG

        up = INPUT()
        up.type = INPUT_KEYBOARD
        up.u.ki.wVk = VK_BACK
        up.u.ki.wScan = down.u.ki.wScan
        up.u.ki.dwFlags = KEYEVENTF_KEYUP
        up.u.ki.dwExtraInfo = SYNTHETIC_TAG
        events.extend((down, up))

    for char in ins_text:
        code = ord(char)
        down = INPUT()
        down.type = INPUT_KEYBOARD
        down.u.ki.wVk = 0
        down.u.ki.wScan = code
        down.u.ki.dwFlags = KEYEVENTF_UNICODE
        down.u.ki.dwExtraInfo = SYNTHETIC_TAG

        up = INPUT()
        up.type = INPUT_KEYBOARD
        up.u.ki.wVk = 0
        up.u.ki.wScan = code
        up.u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        up.u.ki.dwExtraInfo = SYNTHETIC_TAG
        events.extend((down, up))

    if events:
        arr = (INPUT * len(events))(*events)
        user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


# ---------------- Modern Pleasant Audio Chimes ----------------

def _generate_chime_wav(frequencies, duration=0.14, sample_rate=44100, volume=0.22):
    """Generates a soft, pleasant modern UI chime in-memory (WAV format)."""
    num_samples = int(duration * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(num_samples):
            t = float(i) / sample_rate
            # Smooth attack (first 12ms) and gentle exponential decay
            if t < 0.012:
                envelope = math.sin((t / 0.012) * (math.pi / 2))
            else:
                envelope = math.exp(-6.5 * (t - 0.012) / duration)

            sample_val = 0.0
            for f in frequencies:
                # Fundamental + soft octave harmonic
                sample_val += math.sin(2.0 * math.pi * f * t) + 0.2 * math.sin(4.0 * math.pi * f * t)

            sample_val = (sample_val / len(frequencies)) * envelope * volume
            clamped = max(-1.0, min(1.0, sample_val))
            frames.extend(struct.pack("<h", int(clamped * 32767)))
        wf.writeframes(frames)
    return buf.getvalue()

# Pre-generate modern chimes
# Start: C5 (523Hz) -> G5 (784Hz) pleasant ascending tone
_CHIME_START_WAV = _generate_chime_wav([523.25, 783.99], duration=0.12, volume=0.22)
# Stop: G5 (784Hz) -> C5 (523Hz) pleasant descending tone
_CHIME_STOP_WAV = _generate_chime_wav([783.99, 523.25], duration=0.13, volume=0.20)

def play_audio_cue(cue_type="start", volume=0.70):
    """Plays Bencho tactile UI cues asynchronously from RAM."""
    try:
        from sound_effects import play_sound
        play_sound("perk" if cue_type == "start" else "hush", volume=volume)
    except Exception as e:
        print(f"Error playing sound cue: {e}")


# ---------------- Native Windows Context Menu & Dark Mode ----------------

def apply_theme_to_window_and_menus(hwnd=None, dark=True):
    """
    Enables native Windows 10/11 dark or light mode for popup menus and window title bars.
    Uses uxtheme ordinals 135 (SetPreferredAppMode), 133 (AllowDarkModeForWindow),
    and 136 (FlushMenuThemes), plus dwmapi attribute 20 (DWMWA_USE_IMMERSIVE_DARK_MODE).
    """
    try:
        uxtheme = ctypes.windll.uxtheme
        # Mode: 2 = ForceDark, 3 = ForceLight
        set_pref = uxtheme[135]
        set_pref.argtypes = [ctypes.c_int]
        set_pref.restype = ctypes.c_int
        set_pref(2 if dark else 3)

        if hwnd and user32.IsWindow(hwnd):
            try:
                allow_dark = uxtheme[133]
                allow_dark.argtypes = [wintypes.HWND, ctypes.c_bool]
                allow_dark.restype = ctypes.c_bool
                allow_dark(hwnd, dark)

                root_hwnd = user32.GetAncestor(hwnd, GA_ROOT)
                if root_hwnd and root_hwnd != hwnd:
                    allow_dark(root_hwnd, dark)
            except Exception:
                pass

            try:
                dwmapi = ctypes.windll.dwmapi
                val = ctypes.c_int(1 if dark else 0)
                dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
                dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
                # Suppress Windows 11 DWM white border (DWMWA_BORDER_COLOR = 34 with 0xFFFFFFFE / DWMWA_COLOR_NONE)
                border_none = ctypes.c_uint(0xFFFFFFFE)
                dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_none), ctypes.sizeof(border_none))

                root_hwnd = user32.GetAncestor(hwnd, GA_ROOT)
                if root_hwnd and root_hwnd != hwnd:
                    dwmapi.DwmSetWindowAttribute(root_hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
                    dwmapi.DwmSetWindowAttribute(root_hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
                    dwmapi.DwmSetWindowAttribute(root_hwnd, 34, ctypes.byref(border_none), ctypes.sizeof(border_none))
            except Exception:
                pass

        try:
            flush_menu = uxtheme[136]
            flush_menu.restype = None
            flush_menu()
        except Exception:
            pass
    except Exception:
        pass


class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_int),
        ("AnimationId", ctypes.c_int)
    ]

class WINCOMPATTRDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t)
    ]

def apply_backdrop_blur(hwnd, enable=True, is_light=False):
    """
    Applies native hardware-accelerated Acrylic / DWM Backdrop Blur for Windows 11 & Windows 10.
    - Windows 11: DWMWA_SYSTEMBACKDROP_TYPE (attr 38) = DWMSBT_TRANSIENTWINDOW (3) for native Fluent Acrylic.
    - Windows 10: ACCENT_ENABLE_ACRYLICBLURBEHIND (4) with tinted gradient color for GPU DirectComposition.
    Eliminates drag lag, provides authentic frosted liquid glass blur as in iOS / Windows 11 Fluent.
    """
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        root_h = user32.GetAncestor(hwnd, GA_ROOT)
        targets = [hwnd]
        if root_h and root_h != hwnd:
            targets.append(root_h)

        dwmapi = ctypes.windll.dwmapi
        # Windows 11: DWMSBT_TRANSIENTWINDOW = 3 (Acrylic), DWMSBT_AUTO = 0 (disabled)
        backdrop_val = ctypes.c_int(3 if enable else 0)
        for h in targets:
            try:
                dwmapi.DwmSetWindowAttribute(h, 38, ctypes.byref(backdrop_val), ctypes.sizeof(backdrop_val))
            except Exception:
                pass

        # Windows 10 DirectComposition Acrylic policy
        accent = ACCENT_POLICY()
        if enable:
            accent.AccentState = 4  # ACCENT_ENABLE_ACRYLICBLURBEHIND
            accent.AccentFlags = 2
            # Tint format: (alpha << 24) | (b << 16) | (g << 8) | r
            if is_light:
                accent.GradientColor = (0x30 << 24) | (0xF2 << 16) | (0xE6 << 8) | 0xDC
            else:
                accent.GradientColor = (0x40 << 24) | (0x26 << 16) | (0x1D << 8) | 0x16
        else:
            accent.AccentState = 0  # ACCENT_DISABLED
            accent.AccentFlags = 0
            accent.GradientColor = 0
        accent.AnimationId = 0

        data = WINCOMPATTRDATA()
        data.Attribute = 19  # WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(accent)

        for h in targets:
            try:
                user32.SetWindowCompositionAttribute(h, ctypes.byref(data))
            except Exception:
                pass
    except Exception:
        pass


def set_window_glass_transparency(hwnd, alpha=255, colorkey=0x010101):
    """
    Applies LWA_COLORKEY on layered window for rounded corner cutouts.
    """
    if not hwnd or not user32.IsWindow(hwnd):
        return
    try:
        root_h = user32.GetAncestor(hwnd, GA_ROOT)
        targets = [hwnd]
        if root_h and root_h != hwnd:
            targets.append(root_h)

        for h in targets:
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            cur = user32.GetWindowLongW(h, GWL_EXSTYLE)
            if not (cur & WS_EX_LAYERED):
                user32.SetWindowLongW(h, GWL_EXSTYLE, cur | WS_EX_LAYERED)
            user32.SetLayeredWindowAttributes(h, colorkey, 255, 1) # LWA_COLORKEY
    except Exception:
        pass


def sample_screen_luminance(x, y, w, h):
    """
    Samples luminance of desktop background pixels immediately surrounding the widget using GDI.
    Uses photometric luminance formula ITU-R BT.709 across 8 perimeter points.
    Prevents self-sampling and ensures ultra-fast execution.
    Returns average luminance value (0.0 = pure black, 255.0 = pure white).
    """
    try:
        hdc = user32.GetDC(0)
        if not hdc:
            return 128.0
        # Sample perimeter points just outside widget boundary to accurately read wallpaper
        xs = [int(x + w * 0.2), int(x + w * 0.5), int(x + w * 0.8), max(0, int(x - 8)), int(x + w + 8)]
        ys = [max(0, int(y - 8)), int(y + h + 8), int(y + h * 0.5)]
        total_lum = 0.0
        count = 0
        for px in xs:
            for py in ys:
                cr = gdi32.GetPixel(hdc, px, py)
                if cr != 0xFFFFFFFF: # CLR_INVALID
                    r = cr & 0xFF
                    g = (cr >> 8) & 0xFF
                    b = (cr >> 16) & 0xFF
                    total_lum += (0.2126 * r + 0.7152 * g + 0.0722 * b)
                    count += 1
        user32.ReleaseDC(0, hdc)
        return (total_lum / count) if count > 0 else 128.0
    except Exception:
        return 128.0


def show_native_context_menu(hwnd, x, y, on_settings, on_reset_position, on_exit, on_toggle_visibility=None, is_visible=True, theme="dark"):
    """
    Shows a native Windows popup menu with:
    - 101: Настройки
    - 102: Сбросить позицию виджета
    - 104: Скрыть виджет / Показать виджет
    - [Separator]
    - 103: Выход
    Themed to Dark or Silver/Light mode matching the application.
    Natively dismisses when clicking ANYWHERE outside (desktop, other apps, taskbar).
    """
    is_dark = (theme in ("dark", "cyber_amber", "liquid_glass"))
    apply_theme_to_window_and_menus(hwnd, dark=is_dark)

    from i18n import tr
    hMenu = user32.CreatePopupMenu()
    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800

    user32.AppendMenuW(hMenu, MF_STRING, 101, tr("menu_settings"))
    user32.AppendMenuW(hMenu, MF_STRING, 102, tr("menu_reset_pos"))
    vis_label = tr("menu_hide_widget") if is_visible else tr("menu_show_widget")
    user32.AppendMenuW(hMenu, MF_STRING, 104, vis_label)
    user32.AppendMenuW(hMenu, MF_SEPARATOR, 0, None)
    user32.AppendMenuW(hMenu, MF_STRING, 103, tr("menu_exit"))

    user32.SetForegroundWindow(hwnd)
    TPM_RETURNCMD = 0x0100
    TPM_RIGHTBUTTON = 0x0002

    cmd = user32.TrackPopupMenu(hMenu, TPM_RETURNCMD | TPM_RIGHTBUTTON, x, y, 0, hwnd, None)
    user32.DestroyMenu(hMenu)
    user32.PostMessageW(hwnd, 0, 0, 0) # Standard Win32 WM_NULL to release menu loop

    if cmd == 101 and on_settings:
        on_settings()
    elif cmd == 102 and on_reset_position:
        on_reset_position()
    elif cmd == 104 and on_toggle_visibility:
        on_toggle_visibility()
    elif cmd == 103 and on_exit:
        on_exit()


# ---------------- Single Instance Mutex ----------------

class SingleInstance:
    """Ensures only one instance of the app runs at a time."""
    def __init__(self, mutex_name="ISayType_SingleInstance_Mutex"):
        self.mutex_name = mutex_name
        self.mutex = None
        self.already_running = False

    def acquire(self):
        self.mutex = kernel32.CreateMutexW(None, False, self.mutex_name)
        last_error = kernel32.GetLastError()
        if last_error == 183:  # ERROR_ALREADY_EXISTS
            self.already_running = True
            if self.mutex:
                kernel32.CloseHandle(self.mutex)
                self.mutex = None
            return False
        return True

    def release(self):
        if self.mutex:
            kernel32.CloseHandle(self.mutex)
            self.mutex = None


# ---------------- Global Hotkey Listener ----------------

class HotkeyListener(threading.Thread):
    """
    Native Win32 Global Hotkey listener using RegisterHotKey with dual hotkeys:
    - ID 101: Record Hotkey (e.g. F8)
    - ID 102: Show/Hide Hotkey (e.g. Ctrl+F8)
    Supports dynamic re-registration via thread message loop.
    """
    def __init__(self, on_record, on_visibility=None, hotkey_name="F8", hide_hotkey_name="Ctrl+F8"):
        super().__init__(daemon=True)
        self.on_record = on_record
        self.on_visibility = on_visibility
        self.record_hotkey_str = hotkey_name
        self.hide_hotkey_str = hide_hotkey_name
        self.running = True
        self.thread_id = None
        self.HOTKEY_RECORD_ID = 101
        self.HOTKEY_VISIBILITY_ID = 102
        self.WM_UPDATE_HOTKEYS = WM_USER + 101

    def _register_all(self):
        try:
            user32.UnregisterHotKey(None, self.HOTKEY_RECORD_ID)
        except Exception:
            pass
        try:
            user32.UnregisterHotKey(None, self.HOTKEY_VISIBILITY_ID)
        except Exception:
            pass

        mod1, vk1 = parse_hotkey(self.record_hotkey_str)
        if vk1 != 0:
            user32.RegisterHotKey(None, self.HOTKEY_RECORD_ID, mod1, vk1)

        mod2, vk2 = parse_hotkey(self.hide_hotkey_str)
        if vk2 != 0:
            user32.RegisterHotKey(None, self.HOTKEY_VISIBILITY_ID, mod2, vk2)

    def run(self):
        self.thread_id = kernel32.GetCurrentThreadId()

        # Force message queue creation
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        self._register_all()

        while self.running:
            bRet = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if bRet <= 0:
                break
            if msg.message == WM_HOTKEY:
                hk_id = msg.wParam
                if hk_id == self.HOTKEY_RECORD_ID and self.on_record:
                    self.on_record()
                elif hk_id == self.HOTKEY_VISIBILITY_ID and self.on_visibility:
                    self.on_visibility()
            elif msg.message == self.WM_UPDATE_HOTKEYS:
                self._register_all()

            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        try:
            user32.UnregisterHotKey(None, self.HOTKEY_RECORD_ID)
            user32.UnregisterHotKey(None, self.HOTKEY_VISIBILITY_ID)
        except Exception:
            pass

    def update_hotkey(self, new_record_key):
        """Backwards compatible update for record key."""
        self.update_hotkeys(record_hotkey=new_record_key)

    def update_hotkeys(self, record_hotkey=None, hide_hotkey=None):
        """Dynamically re-registers global hotkeys without restarting thread."""
        changed = False
        if record_hotkey is not None and record_hotkey != self.record_hotkey_str:
            self.record_hotkey_str = record_hotkey
            changed = True
        if hide_hotkey is not None and hide_hotkey != self.hide_hotkey_str:
            self.hide_hotkey_str = hide_hotkey
            changed = True

        if changed and self.thread_id:
            user32.PostThreadMessageW(self.thread_id, self.WM_UPDATE_HOTKEYS, 0, 0)

    def stop(self):
        self.running = False
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


# ---------------- Window Styling (WS_EX_NOACTIVATE) ----------------

def apply_window_styles(root_widget):
    """
    Applies WS_EX_NOACTIVATE (0x08000000) and WS_EX_TOOLWINDOW (0x00000080)
    to both the child canvas and top-level root window.
    """
    try:
        root_widget.update_idletasks()
        child_hwnd = root_widget.winfo_id()

        # 1. Apply to Child Window
        old_style = user32.GetWindowLongW(child_hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(child_hwnd, GWL_EXSTYLE, old_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)

        # 2. Apply to Root Window (GA_ROOT = 2)
        root_hwnd = user32.GetAncestor(child_hwnd, GA_ROOT)
        if root_hwnd and root_hwnd != child_hwnd:
            old_root_style = user32.GetWindowLongW(root_hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(root_hwnd, GWL_EXSTYLE, old_root_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)

        # 3. Apply to Parent if distinct
        parent_hwnd = user32.GetParent(child_hwnd)
        if parent_hwnd and parent_hwnd not in (child_hwnd, root_hwnd):
            old_parent_style = user32.GetWindowLongW(parent_hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(parent_hwnd, GWL_EXSTYLE, old_parent_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception as e:
        print(f"Window styles application error: {e}")
