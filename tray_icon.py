import ctypes
from ctypes import wintypes
import threading
import os
import sys

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32
kernel32 = ctypes.windll.kernel32

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
TRAY_WATCHDOG_TIMER_ID = 9001
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010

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
        ("hIconSm", wintypes.HICON)
    ]

class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uTimeoutOrVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]

user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
]
user32.CreateWindowExW.restype = wintypes.HWND

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_longlong

user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None

user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT

user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t

user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL


class TrayIcon(threading.Thread):
    """
    Native Win32 System Tray Icon with:
    - Single left-click: toggles widget visibility / restores it
    - Right-click: opens native context menu (Настройки, Сбросить позицию, Скрыть/Показать, Выход)
    """
    def __init__(self, icon_path, tooltip, on_open_settings, on_reset_position, on_exit, on_toggle_visibility=None, is_widget_visible=None, get_theme=None):
        super().__init__(daemon=True)
        self.icon_path = icon_path
        self.tooltip = tooltip
        self.on_open_settings = on_open_settings
        self.on_reset_position = on_reset_position
        self.on_exit = on_exit
        self.on_toggle_visibility = on_toggle_visibility
        self.is_widget_visible = is_widget_visible
        self.get_theme = get_theme

        self.hwnd = None
        self.hIcon = None
        self.nid = None
        self._wm_taskbar_created = 0
        self.running = True
        self.ready_event = threading.Event()

    def _add_tray_icon(self) -> bool:
        if not self.nid or not self.hwnd:
            return False
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.nid)))

    def _ensure_tray_icon(self):
        if not self.nid or not self.hwnd:
            return
        # NIM_MODIFY fails if Explorer dropped the icon or restarted; re-add immediately
        if not shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self.nid)):
            shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.nid))

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if self._wm_taskbar_created and msg == self._wm_taskbar_created:
            # Windows Explorer restarted or taskbar reinitialized -> re-register tray icon
            self._add_tray_icon()
            return 0

        if msg == WM_TIMER and wparam == TRAY_WATCHDOG_TIMER_ID:
            self._ensure_tray_icon()
            return 0

        if msg == WM_TRAYICON:
            if lparam == WM_LBUTTONUP:
                # Single left-click on tray icon -> Toggle widget visibility
                if self.on_toggle_visibility:
                    self.on_toggle_visibility()
                elif self.on_open_settings:
                    self.on_open_settings()
                return 0

            elif lparam == WM_RBUTTONUP:
                # Right-click on tray icon -> Show context menu
                self._show_tray_menu(hwnd)
                return 0

        elif msg == WM_CLOSE:
            user32.PostQuitMessage(0)
            return 0

        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_tray_menu(self, hwnd):
        from system_integrations import show_native_context_menu

        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))

        current_theme = self.get_theme() if self.get_theme else "dark"
        is_vis = self.is_widget_visible() if self.is_widget_visible else True
        show_native_context_menu(
            hwnd=hwnd,
            x=pt.x,
            y=pt.y,
            on_settings=self.on_open_settings,
            on_reset_position=self.on_reset_position,
            on_exit=self.on_exit,
            on_toggle_visibility=self.on_toggle_visibility,
            is_visible=is_vis,
            theme=current_theme
        )

    def run(self):
        import time
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"ISayTypeTray_{id(self)}"
        self._wm_taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

        self.wnd_proc_delegate = WNDPROC(self._wnd_proc)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self.wnd_proc_delegate
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        self.hwnd = user32.CreateWindowExW(
            0, class_name, "ISayTypeTrayMessageWnd",
            0, 0, 0, 0, 0, 0, 0, hinst, None
        )

        # Load Icon (with multi-path resolution and DPI-scaled size)
        resolved_icon_path = None
        candidates = [
            self.icon_path,
            os.path.join(os.path.dirname(self.icon_path) if self.icon_path else "", "_internal", "app_icon.ico"),
            os.path.join(getattr(sys, "_MEIPASS", ""), "app_icon.ico"),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico"),
            os.path.join(os.getcwd(), "app_icon.ico")
        ]
        for cand in candidates:
            if cand and os.path.isfile(cand):
                resolved_icon_path = cand
                break

        SM_CXSMICON = 49
        SM_CYSMICON = 50
        cx = user32.GetSystemMetrics(SM_CXSMICON)
        cy = user32.GetSystemMetrics(SM_CYSMICON)
        if cx <= 0: cx = 16
        if cy <= 0: cy = 16

        self.hIcon = None
        if resolved_icon_path:
            self.hIcon = user32.LoadImageW(None, resolved_icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)

        if not self.hIcon:
            hinst_exe = kernel32.GetModuleHandleW(None)
            self.hIcon = user32.LoadIconW(hinst_exe, 1)
            if not self.hIcon:
                self.hIcon = user32.LoadIconW(0, 32512)

        # Register Tray Icon
        self.nid = NOTIFYICONDATAW()
        self.nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        self.nid.hWnd = self.hwnd
        self.nid.uID = 1
        self.nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self.nid.uCallbackMessage = WM_TRAYICON
        self.nid.hIcon = self.hIcon
        self.nid.szTip = self.tooltip[:127]

        # Register Tray Icon with retry on Windows boot (Explorer taskbar may start slightly later)
        for _ in range(15):
            if self._add_tray_icon():
                break
            time.sleep(1.0)
        # Periodic 10s watchdog so the icon stays visible even after silent Explorer restarts
        user32.SetTimer(self.hwnd, TRAY_WATCHDOG_TIMER_ID, 10000, None)
        self.ready_event.set()

        # Message Loop
        msg = wintypes.MSG()
        while self.running:
            bRet = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if bRet <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        # Cleanup
        if self.hwnd:
            user32.KillTimer(self.hwnd, TRAY_WATCHDOG_TIMER_ID)
        if self.nid:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
        if self.hIcon:
            user32.DestroyIcon(self.hIcon)
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)

    def stop(self):
        self.running = False
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
