import tkinter as tk
from tkinter import ttk
import sounddevice as sd
import sys
import os
import ctypes
from ctypes import wintypes
from PIL import Image, ImageTk
import numpy as np
from system_integrations import apply_theme_to_window_and_menus, apply_backdrop_blur, set_window_long_ptr
from theme_surfaces import generate_brushed_metal_image, generate_vista_aero_glass_image

THEME_ORDER = ("dark", "silver", "cyber_amber", "liquid_glass", "metal")


def get_theme_display_map() -> dict:
    from i18n import tr
    return {
        "dark": tr("theme_dark"),
        "silver": tr("theme_silver"),
        "cyber_amber": tr("theme_cyber_amber"),
        "liquid_glass": tr("theme_liquid_glass"),
        "metal": tr("theme_metal"),
    }


def resolve_theme_code(display_val: str) -> str:
    dmap = get_theme_display_map()
    for code, lbl in dmap.items():
        if lbl == display_val:
            return code
    low = (display_val or "").strip().lower()
    if low in ("тёмная", "dark"):
        return "dark"
    if low in ("серебристая", "светлая", "silver", "light"):
        return "silver"
    if "cyber" in low:
        return "cyber_amber"
    if "glass" in low:
        return "liquid_glass"
    if "metal" in low:
        return "metal"
    return "dark"


THEME_DISPLAY_MAP = {
    "dark": "Тёмная",
    "silver": "Серебристая",
    "cyber_amber": "Cyber Amber",
    "liquid_glass": "Liquid Glass",
    "metal": "Metal (Золото)"
}
REV_THEME_DISPLAY_MAP = {v: k for k, v in THEME_DISPLAY_MAP.items()}
REV_THEME_DISPLAY_MAP["Светлая"] = "silver"

# Factory default role colors strictly for Whisper Dictation
THEME_ROLE_DEFAULTS = {
    "dark": {
        "widget": "#18181C",
        "text_main": "#EDEDF2",
        "mic_head": "#EDEDF2",
        "mic_body": "#EDEDF2",
        "keycap_border": "#363642",
        "accent": "#60CDFF",
        "border_grip": "#2E2E36",
    },
    "silver": {
        "widget": "#D6DAE2",
        "text_main": "#1A1D24",
        "mic_head": "#CC2020",
        "mic_body": "#1A1D24",
        "keycap_border": "#B8BDCB",
        "accent": "#CC2020",
        "border_grip": "#B4B9C6",
    },
    "cyber_amber": {
        "widget": "#15161A",
        "text_main": "#EDEDF2",
        "mic_head": "#FFD600",
        "mic_body": "#EDEDF2",
        "keycap_border": "#252631",
        "accent": "#FFD600",
        "border_grip": "#FFD600",
    },
    "metal": {
        "widget": "#D4AF37",
        "text_main": "#000000",
        "mic_head": "#855F08",
        "mic_body": "#000000",
        "keycap_border": "#8C7120",
        "accent": "#855F08",
        "border_grip": "#FFE082",
    },
    "liquid_glass": {
        "widget": "#FFFFFF",
        "widget_light": "#000000",
        "accent": "#FFFFFF",
        "text_dark_bg": "#FFFFFF",
        "text_light_bg": "#000000",
        "mic_head": "#FFFFFF",
        "mic_body": "#FFFFFF",
        "keycap_border": "#FFFFFF",
        "border_grip": "#FFFFFF",
    }
}
THEME_ROLE_DEFAULTS["light"] = THEME_ROLE_DEFAULTS["silver"]


def get_role_label(theme, role):
    from i18n import tr
    r = role.lower().replace("_", "")
    if r == "widget":
        if theme == "metal":
            return tr("role_widget_metal")
        if theme == "liquid_glass":
            return tr("role_widget_glass_dark")
        return tr("role_widget")
    elif r == "widgetlight":
        return tr("role_widget_glass_light")
    elif r == "accent":
        return tr("role_accent_glass") if theme == "liquid_glass" else tr("role_accent")
    elif r == "textdarkbg":
        return tr("role_text_dark_bg")
    elif r == "textlightbg":
        return tr("role_text_light_bg")
    elif r == "textmain":
        return tr("role_text_main")
    elif r == "michead":
        return tr("role_mic_head")
    elif r == "micbody":
        return tr("role_mic_body")
    elif r == "keycapborder":
        return tr("role_keycap_border")
    elif r in ("bordergrip", "border", "grip"):
        return tr("role_border_grip")
    return role


def get_theme_roles(theme):
    if theme == "liquid_glass":
        return [
            "widget", "widget_light", "accent",
            "text_dark_bg", "text_light_bg",
            "mic_head", "mic_body", "keycap_border", "border_grip"
        ]
    else:
        return [
            "widget", "text_main",
            "mic_head", "mic_body", "keycap_border",
            "accent", "border_grip"
        ]


class SettingsWindow:
    """
    Modern Fluent Windows 11 Settings dialog with two distinct tabs:
    - Tab 1: 'Основные настройки' (Hotkeys, Text Input, Autostart, Audio Cues, Devices, AI Engine)
    - Tab 2: 'Тема и цвета' (Theme selection, Window Opacity, and Role Color Palette Customizer)
    """
    def __init__(self, parent_root, config_manager, on_settings_changed=None, on_reset_position=None, on_pause_switcher=None, get_dict_stats=None, reset_dict=None, open_dict=None):
        self.parent = parent_root
        self.config = config_manager
        self.on_settings_changed = on_settings_changed
        self.on_reset_position = on_reset_position
        self.on_pause_switcher = on_pause_switcher
        self.get_dict_stats = get_dict_stats
        self.reset_dict = reset_dict
        self.open_dict = open_dict

        self.window = None
        self.active_tab = "dictation"  # 'dictation', 'keys', 'sound', 'appearance', 'about'
        self._capture_target = None  # (tk.StringVar, tk.Button, prev_value, palette)
        self._titlebar_photo = None
        self._body_bg_photo = None
        self._drag_ox = 0
        self._drag_oy = 0
        self._is_minimizing = False
        self.theme = self.config.get("theme", "dark")
        if self.theme not in THEME_DISPLAY_MAP and self.theme not in ("light", "silver"):
            self.theme = "dark"

    def show(self):
        if self.window is not None and self.window.winfo_exists():
            self.window.lift()
            self.window.focus_force()
            return

        self._init_form_variables()

        from i18n import tr
        self.window = tk.Toplevel(self.parent)
        self.window.title(tr("settings_title"))
        self.window.overrideredirect(True)
        w_width, w_height = 580, 650
        self._win_w = w_width
        self._win_h = w_height

        # Center on screen
        sw = self.window.winfo_screenwidth()
        sh = self.window.winfo_screenheight()
        x = (sw - w_width) // 2
        y = max(20, (sh - w_height) // 2)
        self.window.geometry(f"{w_width}x{w_height}+{x}+{y}")

        # Ensure frameless settings window appears cleanly in Windows taskbar
        try:
            self.window.update_idletasks()
            u32 = ctypes.windll.user32
            hwnd = u32.GetParent(self.window.winfo_id()) or self.window.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            ex = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ex = (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
            set_window_long_ptr(hwnd, GWL_EXSTYLE, ex)
        except Exception:
            pass

        # Set window icon if exists
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_icon.ico")
        if os.path.exists(icon_path):
            try:
                self.window.iconbitmap(icon_path)
            except Exception:
                pass

        self.window.bind("<Map>", self._on_window_mapped)
        self._build_ui()
        self.window.protocol("WM_DELETE_WINDOW", self._on_close)
        self.window.focus_force()

    def _on_window_mapped(self, event=None):
        if self._is_minimizing and self.window and self.window.winfo_exists():
            self._is_minimizing = False
            self.window.overrideredirect(True)

    def _minimize_window(self):
        if self.window and self.window.winfo_exists():
            self._is_minimizing = True
            self.window.overrideredirect(False)
            self.window.iconify()

    def _init_form_variables(self):
        self.theme = self.config.get("theme", "dark")
        if self.theme not in THEME_DISPLAY_MAP and self.theme not in ("light", "silver"):
            self.theme = "dark"

        from i18n import tr
        current_hotkey = self.config.get("hotkey", "F8").upper()
        current_hide_hotkey = self.config.get("hide_hotkey", "Ctrl+F8")
        current_mode = self.config.get("typing_mode", "paste")
        saved_dev = self.config.get("input_device", "")
        current_compute = self.config.get("compute_device", "cpu")
        dmap = get_theme_display_map()
        current_theme_display = dmap.get(self.theme, dmap["dark"])

        self.hotkey_var = tk.StringVar(value=current_hotkey)
        self.hide_hotkey_var = tk.StringVar(value=current_hide_hotkey)
        self.typing_var = tk.StringVar(value=tr("typing_paste") if current_mode == "paste" else tr("typing_unicode"))
        self.autostart_var = tk.BooleanVar(value=self.config.is_autostart_enabled())
        self.sound_var = tk.BooleanVar(value=self.config.get("sound_enabled", True))
        self.sound_vol_var = tk.IntVar(value=int(round(float(self.config.get("sound_volume", 0.70)) * 100)))
        self.sound_dict_var = tk.BooleanVar(value=self.config.get("sound_dictation", True))
        self.sound_sw_var = tk.BooleanVar(value=self.config.get("sound_switcher", True))
        self.sound_clip_var = tk.BooleanVar(value=self.config.get("sound_clipboard", True))
        self.clean_disfluencies_var = tk.BooleanVar(value=self.config.get("clean_disfluencies", True))
        self.restore_clipboard_var = tk.BooleanVar(value=self.config.get("restore_clipboard", True))
        self.always_show_widget_var = tk.BooleanVar(value=self.config.get("always_show_widget", False))
        self.custom_vocab_var = tk.StringVar(value=self.config.get("custom_vocabulary", ""))

        ui_lang_map = {"auto": "Auto", "ru": "Русский", "en": "English"}
        self.ui_lang_var = tk.StringVar(value=ui_lang_map.get(self.config.get("ui_language", "auto"), "Auto"))

        dict_lang_map = {
            "auto": "Auto", "ru": "Русский (ru)", "en": "English (en)",
            "de": "Deutsch (de)", "es": "Español (es)", "fr": "Français (fr)", "uk": "Українська (uk)"
        }
        self.dict_lang_var = tk.StringVar(value=dict_lang_map.get(self.config.get("language", "auto"), "Auto"))

        from transcriber import resolve_model_name
        resolved_m = resolve_model_name(self.config.get("whisper_model", "auto"))
        self.whisper_model_var = tk.StringVar(value=self._model_code_to_label(resolved_m))

        # Layout switcher variables (3 clean hotkey slots)
        self.switcher_enabled_var = tk.BooleanVar(value=self.config.get("switcher_enabled", True))
        self.switcher_auto_var = tk.BooleanVar(value=self.config.get("switcher_auto", True))
        self.switcher_live_var = tk.BooleanVar(value=self.config.get("switcher_live_switch", True))
        self.switcher_auto_edu_var = tk.BooleanVar(value=self.config.get("switcher_auto_education", True))
        self.switcher_hk_word_var = tk.StringVar(value=self.config.get("switcher_hotkey_word", "Pause"))
        self.switcher_hk_nosw_var = tk.StringVar(
            value=self.config.get("switcher_hotkey_noswitch")
            or self.config.get("switcher_hotkey_selection_noswitch", "RShift+Pause")
        )
        self.switcher_hk_case_var = tk.StringVar(value=self.config.get("switcher_hotkey_case", "RShift+Up"))
        self.switcher_excl_apps_var = tk.StringVar(value=self.config.get("switcher_excluded_apps", "cmd.exe, powershell.exe, pwsh.exe, wt.exe, windowsterminal.exe, conhost.exe"))
        self.switcher_excl_words_var = tk.StringVar(value=self.config.get("switcher_excluded_words", ""))

        # Clipboard history variables
        self.clip_enabled_var = tk.BooleanVar(value=self.config.get("clipboard_history_enabled", True))
        self.clip_after_paste_var = tk.BooleanVar(value=self.config.get("clipboard_show_after_paste", True))
        self.clip_ignore_pwd_var = tk.BooleanVar(value=self.config.get("clipboard_ignore_passwords", True))
        self.clip_hotkey_var = tk.StringVar(value=self.config.get("clipboard_hotkey", "Alt+V"))
        cur_timeout = int(self.config.get("clipboard_clear_minutes", 30))
        self.clip_timeout_var = tk.StringVar(value=self._timeout_to_label(cur_timeout))

        devices = self._get_input_devices()
        default_dev_display = saved_dev if saved_dev in devices else tr("mic_default")
        self.mic_var = tk.StringVar(value=default_dev_display)
        self.compute_var = tk.StringVar(value=tr("compute_cpu") if current_compute == "cpu" else tr("compute_cuda"))
        self.theme_var = tk.StringVar(value=current_theme_display)

    def _get_theme_palette(self):
        if self.theme == "cyber_amber":
            return {
                "bg": "#121317",
                "card_bg": "#181920",
                "card_border": "#2A2C38",
                "card_title": "#FFD600",
                "text_main": "#EDEDF2",
                "text_muted": "#989BB0",
                "accent": "#FFD600",
                "entry_bg": "#1F2029",
                "btn_bg": "#242632",
                "btn_fg": "#EDEDF2",
                "btn_active": "#323546",
                "btn_accent_bg": "#FFD600",
                "btn_accent_fg": "#111216",
                "list_bg": "#181920",
                "list_fg": "#EDEDF2",
                "list_sel_bg": "#FFD600",
                "list_sel_fg": "#111216",
                "chk_select": "#181920",
                "tab_active_fg": "#FFD600",
            }
        elif self.theme == "liquid_glass":
            return {
                "bg": "#121822",
                "card_bg": "#192230",
                "card_border": "#364A63",
                "card_title": "#DCEBFF",
                "text_main": "#F4F8FF",
                "text_muted": "#98AEC7",
                "accent": "#6FA8DC",
                "entry_bg": "#212D3E",
                "btn_bg": "#243144",
                "btn_fg": "#F4F8FF",
                "btn_active": "#2E4059",
                "btn_accent_bg": "#2B4C73",
                "btn_accent_fg": "#F4F8FF",
                "list_bg": "#192230",
                "list_fg": "#F4F8FF",
                "list_sel_bg": "#2B4C73",
                "list_sel_fg": "#FFFFFF",
                "chk_select": "#192230",
                "tab_active_fg": "#A8CFEF",
            }
        elif self.theme == "metal":
            return {
                "bg": "#121215",
                "card_bg": "#1C1B20",
                "card_border": "#423A27",
                "card_title": "#E0BE52",
                "text_main": "#F2F1EC",
                "text_muted": "#9E9B92",
                "accent": "#D4AF37",
                "entry_bg": "#24232A",
                "btn_bg": "#28272F",
                "btn_fg": "#F2F1EC",
                "btn_active": "#383428",
                "btn_accent_bg": "#D4AF37",
                "btn_accent_fg": "#11100C",
                "list_bg": "#1C1B20",
                "list_fg": "#F2F1EC",
                "list_sel_bg": "#D4AF37",
                "list_sel_fg": "#11100C",
                "chk_select": "#1C1B20",
                "tab_active_fg": "#E0BE52",
            }
        elif self.theme in ("silver", "light"):
            return {
                "bg": "#D8DCE4",
                "card_bg": "#E6EAF2",
                "card_border": "#B8C0CC",
                "card_title": "#1C2029",
                "text_main": "#14171F",
                "text_muted": "#4F5766",
                "accent": "#B81D24",
                "entry_bg": "#F2F5FA",
                "btn_bg": "#CCD2DE",
                "btn_fg": "#14171F",
                "btn_active": "#BAC2CF",
                "btn_accent_bg": "#B81D24",
                "btn_accent_fg": "#FFFFFF",
                "list_bg": "#E6EAF2",
                "list_fg": "#14171F",
                "list_sel_bg": "#B81D24",
                "list_sel_fg": "#FFFFFF",
                "chk_select": "#F2F5FA",
                "tab_active_fg": "#14171F",
            }
        else:  # dark
            return {
                "bg": "#141418",
                "card_bg": "#1E1E24",
                "card_border": "#30303C",
                "card_title": "#D8E8F8",
                "text_main": "#EDEDF2",
                "text_muted": "#9898A8",
                "accent": "#60CDFF",
                "entry_bg": "#26262F",
                "btn_bg": "#2A2A35",
                "btn_fg": "#EDEDF2",
                "btn_active": "#363645",
                "btn_accent_bg": "#2563EB",
                "btn_accent_fg": "#FFFFFF",
                "list_bg": "#1E1E24",
                "list_fg": "#EDEDF2",
                "list_sel_bg": "#2563EB",
                "list_sel_fg": "#FFFFFF",
                "chk_select": "#1E1E24",
                "tab_active_fg": "#60CDFF",
            }

    def _style_combobox(self, combo, palette):
        """Ensures combobox popup listbox matches theme palette and is 100% readable."""
        def _apply():
            try:
                popdown = combo.tk.eval(f"ttk::combobox::PopdownWindow {combo}")
                listbox = f"{popdown}.f.l"
                combo.tk.call(listbox, "configure",
                    "-background", palette["list_bg"],
                    "-foreground", palette["list_fg"],
                    "-selectbackground", palette["list_sel_bg"],
                    "-selectforeground", palette["list_sel_fg"],
                    "-highlightthickness", 0,
                    "-borderwidth", 1,
                    "-relief", "flat"
                )
            except Exception:
                pass

        _apply()
        combo.bind("<Button-1>", lambda e: self.window.after(10, _apply), add="+")
        combo.bind("<FocusIn>", lambda e: self.window.after(10, _apply), add="+")

    def _switch_tab(self, tab_name):
        alias = {"general": "dictation", "switcher": "keys", "theme": "appearance"}
        tab_name = alias.get(tab_name, tab_name)
        if self.active_tab != tab_name:
            self._cancel_hotkey_capture()
            self.active_tab = tab_name
            self._build_ui()

    def _capture_header_bg(self, wx, wy, w, h):
        """Captures live desktop behind the settings titlebar for Liquid Glass optical refraction."""
        try:
            u32 = ctypes.windll.user32
            g32 = ctypes.windll.gdi32
            hdc_screen = u32.GetDC(0)
            hdc_mem = g32.CreateCompatibleDC(hdc_screen)
            hbm = g32.CreateCompatibleBitmap(hdc_screen, w, h)
            old_hbm = g32.SelectObject(hdc_mem, hbm)
            g32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, int(wx), int(wy), 0x00CC0020 | 0x40000000)

            class _BMIH(ctypes.Structure):
                _fields_ = [
                    ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
                ]

            bmi = _BMIH()
            bmi.biSize = ctypes.sizeof(_BMIH)
            bmi.biWidth = w
            bmi.biHeight = -h
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            buf = ctypes.create_string_buffer(w * h * 4)
            g32.GetDIBits(hdc_mem, hbm, 0, h, buf, ctypes.byref(bmi), 0)
            g32.SelectObject(hdc_mem, old_hbm)
            g32.DeleteObject(hbm)
            g32.DeleteDC(hdc_mem)
            u32.ReleaseDC(0, hdc_screen)
            arr = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
            return Image.fromarray(arr[:, :, [2, 1, 0]])
        except Exception:
            return None

    def _render_custom_titlebar(self, parent_frame, palette):
        """Renders a sleek, theme-accurate custom titlebar (Brushed Metal / Liquid Glass / Fluent Dark)."""
        tb_h = 38
        tb_w = getattr(self, "_win_w", 544) - 2
        self._title_canvas = tk.Canvas(
            parent_frame,
            height=tb_h,
            bg=palette["bg"],
            highlightthickness=0,
            bd=0
        )
        self._title_canvas.pack(side="top", fill="x")
        self._titlebar_palette = palette
        self._titlebar_hover = None  # 'min' or 'close'

        def _redraw_tb(bg_refresh=False):
            if not self._title_canvas.winfo_exists():
                return
            w = max(tb_w, self._title_canvas.winfo_width())
            self._title_canvas.delete("all")

            # 1. Surface backdrop matching theme
            if self.theme in ("metal", "silver", "light"):
                t_key = "silver" if self.theme in ("silver", "light") else "metal"
                is_silv = (t_key == "silver")
                base_hex = self.config.get_theme_color(t_key, "widget") or ("#CFD5DF" if is_silv else "#D4AF37")
                img = generate_brushed_metal_image(w, tb_h, base_hex, is_silver=is_silv, diagonal_sheen=True, grain_strength=5.0, draw_bottom_chamfer=True)
                self._titlebar_photo = ImageTk.PhotoImage(img)
                self._title_canvas.create_image(0, 0, image=self._titlebar_photo, anchor="nw")
                title_fg = "#12151A"
                btn_fg = "#12151A"
            elif self.theme == "liquid_glass":
                tint = self.config.get_theme_color("liquid_glass", "widget") or "#FFFFFF"
                acc = self.config.get_theme_color("liquid_glass", "accent") or "#8CC8FF"
                img = generate_vista_aero_glass_image(w, tb_h, tint_hex=tint, accent_hex=acc, is_header=True)
                self._titlebar_photo = ImageTk.PhotoImage(img)
                self._title_canvas.create_image(0, 0, image=self._titlebar_photo, anchor="nw")
                title_fg = "#F4F8FF"
                btn_fg = "#DCE9F7"
            else:
                self._title_canvas.create_rectangle(0, 0, w, tb_h, fill=palette["card_bg"], outline="")
                div_col = palette["accent"] if self.theme == "cyber_amber" else palette["card_border"]
                self._title_canvas.create_line(0, tb_h - 1, w, tb_h - 1, fill=div_col, width=1)
                title_fg = palette["text_main"]
                btn_fg = palette["text_muted"]

            # 2. Title label (crisp typography)
            from i18n import tr
            self._title_canvas.create_text(
                14, tb_h // 2,
                text=tr("settings_title"),
                font=("Segoe UI Semibold", 10),
                fill=title_fg,
                anchor="w"
            )

            # 3. Window control buttons (Minimize & Close) with restrained hover states
            btn_w = 42
            x_close = w - btn_w
            x_min = w - 2 * btn_w

            # Minimize button
            if self._titlebar_hover == "min":
                hov_col = "#B4BAC6" if self.theme in ("silver", "light") else ("#B5942E" if self.theme == "metal" else palette["btn_active"])
                self._title_canvas.create_rectangle(x_min, 1, x_close, tb_h - 1, fill=hov_col, outline="")
            self._title_canvas.create_line(x_min + 15, tb_h // 2 + 1, x_min + 27, tb_h // 2 + 1, fill=btn_fg, width=1.4)

            # Close button
            if self._titlebar_hover == "close":
                self._title_canvas.create_rectangle(x_close, 1, w, tb_h - 1, fill="#C42B1C", outline="")
                close_fg = "#FFFFFF"
            else:
                close_fg = btn_fg
            cx, cy = x_close + btn_w // 2, tb_h // 2
            self._title_canvas.create_line(cx - 5, cy - 5, cx + 5, cy + 5, fill=close_fg, width=1.4)
            self._title_canvas.create_line(cx + 5, cy - 5, cx - 5, cy + 5, fill=close_fg, width=1.4)

        def _hit_zone(ex):
            w = max(tb_w, self._title_canvas.winfo_width())
            if ex >= w - 42:
                return "close"
            if ex >= w - 84:
                return "min"
            return None

        def _on_motion(e):
            z = _hit_zone(e.x)
            if z != self._titlebar_hover:
                self._titlebar_hover = z
                self._title_canvas.configure(cursor="hand2" if z else "fleur")
                _redraw_tb(False)

        def _on_leave(e):
            if self._titlebar_hover is not None:
                self._titlebar_hover = None
                _redraw_tb(False)

        def _on_down(e):
            z = _hit_zone(e.x)
            if z == "close":
                self._on_close()
            elif z == "min":
                self._minimize_window()
            else:
                self._drag_ox = e.x_root - self.window.winfo_x()
                self._drag_oy = e.y_root - self.window.winfo_y()

        def _on_drag(e):
            if self._titlebar_hover is None:
                nx = e.x_root - self._drag_ox
                ny = e.y_root - self._drag_oy
                self.window.geometry(f"+{nx}+{ny}")

        def _on_up(e):
            if self.theme == "liquid_glass" and self._titlebar_hover is None:
                _redraw_tb(bg_refresh=True)
                self._refresh_glass_frame()

        self._title_canvas.bind("<Motion>", _on_motion)
        self._title_canvas.bind("<Leave>", _on_leave)
        self._title_canvas.bind("<Button-1>", _on_down)
        self._title_canvas.bind("<B1-Motion>", _on_drag)
        self._title_canvas.bind("<ButtonRelease-1>", _on_up)
        self._title_canvas.bind("<Configure>", lambda e: _redraw_tb(False))
        self.window.after(30, lambda: _redraw_tb(bg_refresh=True))

    def _refresh_glass_frame(self):
        """Renders the smooth Windows Vista Aero / Liquid Glass outer border around the opaque settings interior."""
        if self.theme != "liquid_glass":
            return
        if not hasattr(self, "_glass_frame_canvas") or not self._glass_frame_canvas.winfo_exists():
            return
        try:
            w = max(getattr(self, "_win_w", 544), self.window.winfo_width())
            h = max(getattr(self, "_win_h", 704), self.window.winfo_height())
            tint = self.config.get_theme_color("liquid_glass", "widget") or "#FFFFFF"
            acc = self.config.get_theme_color("liquid_glass", "accent") or "#8CC8FF"
            img = generate_vista_aero_glass_image(w, h, tint_hex=tint, accent_hex=acc, is_header=False)
            self._body_bg_photo = ImageTk.PhotoImage(img)
            self._glass_frame_canvas.delete("all")
            self._glass_frame_canvas.create_image(0, 0, image=self._body_bg_photo, anchor="nw")
        except Exception:
            pass

    def _build_ui(self):
        for widget in self.window.winfo_children():
            widget.destroy()

        palette = self._get_theme_palette()
        # Clean subtle outer border (never a harsh yellow box around Cyber Amber titlebar!)
        border_col = palette["card_border"]
        self.window.configure(bg=border_col)

        # Keep interior 100% opaque & crystal-readable in ALL themes (including Liquid Glass!)
        try:
            self.window.wm_attributes("-alpha", 1.0)
            apply_backdrop_blur(self.window.winfo_id(), enable=False)
        except Exception:
            pass

        # Enable Windows 11 native dark/light mode for menus
        is_dark_theme = self.theme in ("dark", "cyber_amber", "liquid_glass", "metal")
        apply_theme_to_window_and_menus(self.window.winfo_id(), dark=is_dark_theme)

        if self.theme == "liquid_glass":
            # Real optical Liquid Glass outer frame (5px rim) + Liquid Glass titlebar, opaque smoked-glass interior
            self._glass_frame_canvas = tk.Canvas(self.window, bg=palette["bg"], highlightthickness=0, bd=0)
            self._glass_frame_canvas.place(x=0, y=0, relwidth=1.0, relheight=1.0)
            self.window.after(20, self._refresh_glass_frame)

            # Titlebar sits flush at top of glass frame
            self._render_custom_titlebar(self.window, palette)

            # Opaque smoked-glass interior inset by 5px so the optical glass rim frames the whole window
            outer = tk.Frame(self.window, bg=palette["bg"], highlightbackground="#425874", highlightthickness=1)
            outer.pack(fill="both", expand=True, padx=5, pady=(0, 5))
        else:
            # 1px crisp outer frame so frameless window has refined edges
            outer = tk.Frame(self.window, bg=palette["bg"])
            outer.pack(fill="both", expand=True, padx=1, pady=1)

            # 0. Custom Themed Titlebar (Brushed Silver / Brushed Gold / Cyber Amber / Dark)
            self._render_custom_titlebar(outer, palette)

        # Configure Tk option database for combobox dropdowns
        self.window.option_add('*TCombobox*Listbox.background', palette["list_bg"])
        self.window.option_add('*TCombobox*Listbox.foreground', palette["list_fg"])
        self.window.option_add('*TCombobox*Listbox.selectBackground', palette["list_sel_bg"])
        self.window.option_add('*TCombobox*Listbox.selectForeground', palette["list_sel_fg"])
        self.window.option_add('*TCombobox*Listbox.font', ('Segoe UI', 9))

        # Configure ttk styles
        style = ttk.Style(self.window)
        style.theme_use("clam")
        style.configure("TCombobox",
            fieldbackground=palette["entry_bg"],
            background=palette["card_bg"],
            foreground=palette["text_main"],
            darkcolor=palette["card_border"],
            lightcolor=palette["card_border"],
            bordercolor=palette["card_border"],
            arrowcolor=palette["accent"],
            insertcolor=palette["text_main"]
        )
        style.map("TCombobox",
            fieldbackground=[("readonly", palette["entry_bg"])],
            background=[("readonly", palette["card_bg"])],
            foreground=[("readonly", palette["text_main"])],
            arrowcolor=[("readonly", palette["accent"])],
            bordercolor=[("focus", palette["accent"])]
        )
        # 2. Sliders (Horizontal.TScale) matching theme colors
        style.configure("Horizontal.TScale",
            troughcolor=palette["entry_bg"],
            background=palette["accent"],
            bordercolor=palette["card_border"],
            lightcolor=palette["accent"],
            darkcolor=palette["accent"],
            sliderlength=22,
            sliderthickness=14
        )
        style.map("Horizontal.TScale",
            background=[("active", palette["accent"]), ("pressed", palette["accent"])],
            bordercolor=[("active", palette["accent"])]
        )

        # 3. Scrollbars (Vertical.TScrollbar) matching theme colors
        style.configure("Vertical.TScrollbar",
            troughcolor=palette["bg"],
            background=palette["btn_bg"],
            bordercolor=palette["bg"],
            lightcolor=palette["card_border"],
            darkcolor=palette["card_border"],
            arrowcolor=palette["accent"]
        )
        style.map("Vertical.TScrollbar",
            background=[("active", palette["accent"]), ("pressed", palette["accent"])],
            arrowcolor=[("active", palette["accent"])]
        )

        from i18n import tr

        # 1. Fixed Bottom Action Buttons
        bottom_frame = tk.Frame(outer, bg=palette["bg"], padx=18, pady=8)
        bottom_frame.pack(side="bottom", fill="x")

        btn_reset_pos = tk.Button(
            bottom_frame,
            text=tr("btn_reset_pos"),
            command=self._on_reset_position_click,
            font=("Segoe UI", 9),
            bg=palette["btn_bg"],
            fg=palette["text_muted"],
            activebackground=palette["btn_active"],
            activeforeground=palette["text_main"],
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2"
        )
        btn_reset_pos.pack(side="left")

        # Refined primary button with subtle top specular highlight line (bevel sheen)
        save_wrap = tk.Frame(bottom_frame, bg=palette["accent"], padx=0, pady=0)
        save_wrap.pack(side="right")
        sheen_col = "#FFFFFF" if self.theme in ("silver", "liquid_glass", "metal") else palette["accent"]
        tk.Frame(save_wrap, bg=sheen_col, height=1).pack(fill="x", side="top")

        btn_save = tk.Button(
            save_wrap,
            text=tr("btn_save"),
            command=self._save_settings,
            font=("Segoe UI", 9, "bold"),
            bg=palette["btn_accent_bg"],
            fg=palette["btn_accent_fg"],
            activebackground=palette["accent"],
            activeforeground="#FFFFFF",
            relief="flat",
            padx=16,
            pady=5,
            cursor="hand2"
        )
        btn_save.pack()

        # 2. Clean 5-Tab Bar with uniform Windows 11 monochrome icons (no redundant header!)
        top_frame = tk.Frame(outer, bg=palette["bg"], padx=16)
        top_frame.pack(side="top", fill="x", pady=(10, 4))

        tab_bar = tk.Frame(
            top_frame, bg=palette["card_bg"],
            highlightbackground=palette["card_border"], highlightthickness=1
        )
        tab_bar.pack(fill="x")

        # Uniform 11pt Segoe MDL2 Assets monochrome glyphs (built into Windows 10/11)
        tabs_spec = (
            ("dictation", "\uE720", tr("tab_dictation")),
            ("keys", "\uE765", tr("tab_keys")),
            ("sound", "\uE767", tr("tab_sound")),
            ("appearance", "\uE790", tr("tab_appearance")),
            ("about", "\uE946", tr("tab_about")),
        )
        for tab_id, glyph, tab_label in tabs_spec:
            is_act = (self.active_tab == tab_id)
            tab_bg = palette["entry_bg"] if is_act else palette["card_bg"]
            tab_fg = palette.get("tab_active_fg", palette["accent"]) if is_act else palette["text_muted"]

            cell = tk.Frame(tab_bar, bg=tab_bg, cursor="hand2")
            cell.pack(side="left", fill="x", expand=True)

            inner_row = tk.Frame(cell, bg=tab_bg, cursor="hand2")
            inner_row.pack(pady=(6, 4))

            lbl_ico = tk.Label(
                inner_row, text=glyph, font=("Segoe MDL2 Assets", 10),
                fg=tab_fg, bg=tab_bg, cursor="hand2"
            )
            lbl_ico.pack(side="left", padx=(0, 5))

            lbl_txt = tk.Label(
                inner_row, text=tab_label, font=("Segoe UI", 9, "bold" if is_act else "normal"),
                fg=tab_fg, bg=tab_bg, cursor="hand2"
            )
            lbl_txt.pack(side="left")

            bar_col = palette["accent"] if is_act else tab_bg
            tk.Frame(cell, bg=bar_col, height=2).pack(fill="x", side="bottom")

            for w in (cell, inner_row, lbl_ico, lbl_txt):
                w.bind("<Button-1>", lambda e, tid=tab_id: self._switch_tab(tid))

        # 3. Scrollable Canvas with auto-hiding scrollbar (zero dead scrollbar when content fits!)
        canvas_container = tk.Frame(outer, bg=palette["bg"])
        canvas_container.pack(side="top", fill="both", expand=True)

        self._canvas = tk.Canvas(canvas_container, bg=palette["bg"], highlightthickness=0)
        scrollbar = ttk.Scrollbar(canvas_container, orient="vertical", command=self._canvas.yview)
        scrollable_frame = tk.Frame(self._canvas, bg=palette["bg"], padx=16, pady=6)

        def _sync_scroll(e=None):
            if not self._canvas.winfo_exists():
                return
            bbox = self._canvas.bbox("all")
            if not bbox:
                return
            self._canvas.configure(scrollregion=bbox)
            content_h = bbox[3] - bbox[1]
            view_h = self._canvas.winfo_height()
            if content_h > view_h + 4:
                if not scrollbar.winfo_ismapped():
                    scrollbar.pack(side="right", fill="y")
            else:
                if scrollbar.winfo_ismapped():
                    scrollbar.pack_forget()
                self._canvas.yview_moveto(0.0)

        scrollable_frame.bind("<Configure>", _sync_scroll)
        canvas_window = self._canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")

        def _on_canvas_configure(e):
            self._canvas.itemconfig(canvas_window, width=e.width)
            _sync_scroll()

        self._canvas.bind("<Configure>", _on_canvas_configure)
        self._canvas.configure(yscrollcommand=scrollbar.set)
        self._canvas.pack(side="left", fill="both", expand=True)

        def _on_mousewheel(event):
            if self.window and self.window.winfo_exists() and hasattr(self, "_canvas"):
                if scrollbar.winfo_ismapped():
                    self._canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self.window.bind_all("<MouseWheel>", _on_mousewheel)

        # 4. Render Active Tab Content (5 clean tabs)
        if self.active_tab == "dictation":
            self._render_dictation_tab(scrollable_frame, palette)
        elif self.active_tab == "keys":
            self._render_keys_tab(scrollable_frame, palette)
        elif self.active_tab == "sound":
            self._render_sound_tab(scrollable_frame, palette)
        elif self.active_tab == "appearance":
            self._render_appearance_tab(scrollable_frame, palette)
        else:
            self._render_about_tab(scrollable_frame, palette)

    def _model_code_to_label(self, code: str) -> str:
        from i18n import tr
        from transcriber import recommend_whisper_model
        rec = recommend_whisper_model()
        base_map = {
            "tinyasr": tr("model_tinyasr"),
            "small": tr("model_fast"),
            "medium": tr("model_balanced"),
            "large-v3-turbo": tr("model_quality"),
        }
        lbl = base_map.get(code, base_map["small"])
        if code == rec:
            lbl += tr("model_recommended_tag")
        return lbl

    def _model_label_to_code(self, label: str) -> str:
        s = (label or "").lower()
        if "tinyasr" in s:
            return "tinyasr"
        if "turbo" in s or "large" in s:
            return "large-v3-turbo"
        if "medium" in s:
            return "medium"
        return "small"

    def _timeout_to_label(self, mins: int) -> str:
        from i18n import tr, get_ui_language
        if mins <= 0:
            return tr("clip_timeout_off")
        unit = "мин" if get_ui_language() == "ru" else "min"
        return f"{mins} {unit}"

    def _label_to_timeout(self, label: str) -> int:
        s = (label or "").strip().lower()
        for num in (5, 15, 30, 60):
            if s.startswith(f"{num} "):
                return num
        return 0

    def _on_ui_language_changed(self, event=None):
        from i18n import set_ui_language
        ui_rev = {"Auto": "auto", "Русский": "ru", "English": "en"}
        code = ui_rev.get(self.ui_lang_var.get(), "auto")
        self.config.set("ui_language", code)
        set_ui_language(code)
        self._build_ui()
        if self.on_settings_changed:
            self.on_settings_changed({"ui_language": code})

    def _render_dictation_tab(self, parent, palette):
        """Tab 1: Speech Recognition, Microphone, Whisper Model (auto-recommended) & Official CUDA."""
        import threading
        from i18n import tr

        # Card 1: Speech Recognition
        card_sp = self._create_card(parent, palette, tr("card_speech"))

        row_lang = tk.Frame(card_sp, bg=palette["card_bg"])
        row_lang.pack(fill="x", pady=3)
        tk.Label(row_lang, text=tr("lbl_dictation_lang"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        dict_combo = ttk.Combobox(
            row_lang, textvariable=self.dict_lang_var,
            values=["Auto", "Русский (ru)", "English (en)", "Deutsch (de)", "Español (es)", "Français (fr)", "Українська (uk)"],
            state="readonly", width=22
        )
        dict_combo.pack(side="right")
        self._style_combobox(dict_combo, palette)

        row_typing = tk.Frame(card_sp, bg=palette["card_bg"])
        row_typing.pack(fill="x", pady=3)
        tk.Label(row_typing, text=tr("lbl_typing_mode"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        typing_combo = ttk.Combobox(
            row_typing, textvariable=self.typing_var,
            values=[tr("typing_paste"), tr("typing_unicode")], state="readonly", width=22
        )
        typing_combo.pack(side="right")
        self._style_combobox(typing_combo, palette)

        tk.Checkbutton(
            card_sp, text=tr("chk_clean_disf"), variable=self.clean_disfluencies_var,
            font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"],
            activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
        ).pack(anchor="w", pady=(4, 1))

        tk.Checkbutton(
            card_sp, text=tr("chk_restore_clip"), variable=self.restore_clipboard_var,
            font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"],
            activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
        ).pack(anchor="w", pady=(1, 4))

        row_vocab = tk.Frame(card_sp, bg=palette["card_bg"])
        row_vocab.pack(fill="x", pady=(3, 2))
        tk.Label(row_vocab, text=tr("lbl_vocab"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        self._vocab_entry_ctrl = self._create_word_list_input(row_vocab, palette, "custom_vocabulary", width=26, side="right")

        # Card 2: Microphone, Whisper Model & Official CUDA Downloader
        card_hw = self._create_card(parent, palette, tr("card_hw"))

        row_mic = tk.Frame(card_hw, bg=palette["card_bg"])
        row_mic.pack(fill="x", pady=3)
        tk.Label(row_mic, text=tr("lbl_mic"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        devices = self._get_input_devices()
        device_names = [tr("mic_default")] + list(devices.keys())
        mic_combo = ttk.Combobox(row_mic, textvariable=self.mic_var, values=device_names, state="readonly", width=34)
        mic_combo.pack(side="right")
        self._style_combobox(mic_combo, palette)

        from transcriber import (
            get_available_models, is_model_downloaded, download_whisper_model,
            get_active_device_info, get_last_cuda_error, recommend_whisper_model,
            recommend_whisper_only_model, has_nvidia_cuda_gpu
        )
        from cuda_installer import is_cuda_installed, install_cuda_runtime

        has_nv_gpu = has_nvidia_cuda_gpu()
        rec_model = recommend_whisper_model()
        whisper_rec = recommend_whisper_only_model()
        model_labels = [self._model_code_to_label(m) for m in get_available_models()]
        cur_m_code = self._model_label_to_code(self.whisper_model_var.get())
        self.whisper_model_var.set(self._model_code_to_label(cur_m_code))

        row_model = tk.Frame(card_hw, bg=palette["card_bg"])
        row_model.pack(fill="x", pady=3)

        model_lbl_wrap = tk.Frame(row_model, bg=palette["card_bg"])
        model_lbl_wrap.pack(side="left")
        tk.Label(model_lbl_wrap, text=tr("lbl_model"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")

        # Subtle circular "?" info badge with themed hover tooltip explaining TinyASR & Whisper models
        help_cv = tk.Canvas(model_lbl_wrap, width=16, height=16, bg=palette["card_bg"], highlightthickness=0, bd=0, cursor="hand2")
        help_cv.pack(side="left", padx=(5, 0), pady=(1, 0))
        help_cv.create_oval(1, 1, 14, 14, outline=palette["text_muted"], fill=palette["btn_bg"], width=1)
        help_cv.create_text(8, 8, text="?", font=("Segoe UI", 8, "bold"), fill=palette["text_muted"])
        self._attach_tooltip(help_cv, tr("model_tooltip"), palette)

        model_right = tk.Frame(row_model, bg=palette["card_bg"])
        model_right.pack(side="right")

        model_combo = ttk.Combobox(model_right, textvariable=self.whisper_model_var, values=model_labels, state="readonly", width=23)
        model_combo.pack(side="left", padx=(0, 6))
        self._style_combobox(model_combo, palette)

        m_ready = is_model_downloaded(cur_m_code)
        btn_dl_model = tk.Button(
            model_right,
            text=tr("model_ready") if m_ready else tr("btn_download_model"),
            font=("Segoe UI", 8), bg=palette["btn_bg"],
            fg=palette["text_muted"] if m_ready else (palette["text_main"] if self.theme in ("silver", "light") else palette["accent"]),
            disabledforeground=palette["text_muted"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", padx=10, pady=2,
            cursor="arrow" if m_ready else "hand2",
            state="disabled" if m_ready else "normal"
        )
        btn_dl_model.pack(side="left")

        if has_nv_gpu and rec_model == "tinyasr":
            rec_hint_txt = tr(
                "lbl_model_rec_hint_gpu",
                rec=self._model_code_to_label(rec_model),
                whisper_rec=self._model_code_to_label(whisper_rec).replace(tr("model_recommended_tag"), ""),
            )
        else:
            rec_hint_txt = tr("lbl_model_rec_hint", rec=self._model_code_to_label(rec_model))

        tk.Label(
            card_hw, text=rec_hint_txt,
            font=("Segoe UI", 8), fg=palette["text_muted"], bg=palette["card_bg"], anchor="w"
        ).pack(fill="x", pady=(0, 4))

        row_comp = tk.Frame(card_hw, bg=palette["card_bg"])
        row_comp.pack(fill="x", pady=3)
        tk.Label(row_comp, text=tr("lbl_compute"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")

        comp_right = tk.Frame(row_comp, bg=palette["card_bg"])
        comp_right.pack(side="right")

        if has_nv_gpu:
            comp_values = [tr("compute_cpu"), tr("compute_cuda")]
        else:
            comp_values = [tr("compute_cpu")]
            self.compute_var.set(tr("compute_cpu"))

        comp_combo = ttk.Combobox(
            comp_right, textvariable=self.compute_var,
            values=comp_values, state="readonly", width=20
        )
        comp_combo.pack(side="left", padx=(0, 6) if has_nv_gpu else (0, 0))
        self._style_combobox(comp_combo, palette)

        btn_cuda = None
        if has_nv_gpu:
            cuda_ok = is_cuda_installed()
            btn_cuda = tk.Button(
                comp_right,
                text=tr("cuda_installed") if cuda_ok else tr("btn_install_cuda"),
                font=("Segoe UI", 8), bg=palette["btn_bg"],
                fg=palette["text_muted"] if cuda_ok else (palette["text_main"] if self.theme in ("silver", "light") else palette["accent"]),
                disabledforeground=palette["text_muted"],
                activebackground=palette["btn_active"], activeforeground=palette["text_main"],
                relief="flat", padx=10, pady=2,
                cursor="arrow" if cuda_ok else "hand2",
                state="disabled" if cuda_ok else "normal"
            )
            btn_cuda.pack(side="left")

        dl_status_lbl = tk.Label(
            card_hw, text=tr("lbl_active_status", status=get_active_device_info()),
            font=("Segoe UI", 8), fg=palette["text_muted"],
            bg=palette["card_bg"], justify="left", anchor="w"
        )
        dl_status_lbl.pack(fill="x", pady=(4, 0))

        def _refresh_model_btn(event=None):
            m = self._model_label_to_code(self.whisper_model_var.get())
            if btn_dl_model.winfo_exists():
                ready = is_model_downloaded(m)
                btn_dl_model.configure(
                    text=tr("model_ready") if ready else tr("btn_download_model"),
                    fg=palette["text_muted"] if ready else (palette["text_main"] if self.theme in ("silver", "light") else palette["accent"]),
                    state="disabled" if ready else "normal",
                    cursor="arrow" if ready else "hand2"
                )

        def _on_download_model():
            m = self._model_label_to_code(self.whisper_model_var.get())
            if is_model_downloaded(m):
                _refresh_model_btn()
                return
            btn_dl_model.configure(text="...", state="disabled", cursor="arrow")
            if dl_status_lbl.winfo_exists():
                dl_status_lbl.configure(text=tr("model_downloading_msg", model=m), fg=palette["accent"])
            def _worker():
                ok, msg = download_whisper_model(m)
                if self.window and self.window.winfo_exists():
                    def _done():
                        if btn_dl_model.winfo_exists():
                            btn_dl_model.configure(
                                text=tr("model_ready") if ok else tr("btn_download_model"),
                                fg=palette["text_muted"] if ok else (palette["text_main"] if self.theme in ("silver", "light") else palette["accent"]),
                                state="disabled" if ok else "normal",
                                cursor="arrow" if ok else "hand2"
                            )
                        if dl_status_lbl.winfo_exists():
                            dl_status_lbl.configure(text=f"{m}: {tr('model_ready')}" if ok else msg, fg=palette["text_muted"] if ok else "#FF6B6B")
                    self.window.after(0, _done)
            threading.Thread(target=_worker, daemon=True).start()

        def _on_install_cuda():
            if not has_nv_gpu or is_cuda_installed():
                if btn_cuda is not None and btn_cuda.winfo_exists():
                    btn_cuda.configure(text=tr("cuda_installed"), state="disabled", cursor="arrow", fg=palette["text_muted"])
                return
            btn_cuda.configure(text="...", state="disabled", cursor="arrow")
            def _prog(pct, msg):
                if self.window and self.window.winfo_exists() and dl_status_lbl.winfo_exists():
                    self.window.after(0, lambda: dl_status_lbl.configure(text=f"{pct}% · {msg}", fg=palette["accent"]))
            def _worker():
                ok, msg = install_cuda_runtime(progress_callback=_prog)
                if ok:
                    self.config.set("compute_device", "cuda")
                    if self.on_settings_changed:
                        self.on_settings_changed({"compute_device": "cuda"})
                if self.window and self.window.winfo_exists():
                    def _done():
                        if btn_cuda is not None and btn_cuda.winfo_exists():
                            btn_cuda.configure(
                                text=tr("cuda_installed") if ok else tr("btn_install_cuda"),
                                fg=palette["text_muted"] if ok else (palette["text_main"] if self.theme in ("silver", "light") else palette["accent"]),
                                state="disabled" if ok else "normal",
                                cursor="arrow" if ok else "hand2"
                            )
                        if dl_status_lbl.winfo_exists():
                            dl_status_lbl.configure(
                                text=tr("cuda_installed") if ok else msg,
                                fg=palette["text_muted"] if ok else "#E0A83B"
                            )
                    self.window.after(0, _done)
            threading.Thread(target=_worker, daemon=True).start()

        model_combo.bind("<<ComboboxSelected>>", _refresh_model_btn)
        btn_dl_model.configure(command=_on_download_model)
        if btn_cuda is not None:
            btn_cuda.configure(command=_on_install_cuda)

    def _render_keys_tab(self, parent, palette):
        """Tab 2: All Hotkeys in one place + Layout Switcher + Clipboard History."""
        from i18n import tr

        # Card 1: All Hotkeys unified
        card_hk = self._create_card(parent, palette, tr("card_all_hotkeys"))

        row_rec = tk.Frame(card_hk, bg=palette["card_bg"])
        row_rec.pack(fill="x", pady=2)
        tk.Label(row_rec, text=tr("lbl_hotkey"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        hk_rec_combo = ttk.Combobox(
            row_rec, textvariable=self.hotkey_var,
            values=["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12", "PAUSE", "SCROLLLOCK", "INSERT"],
            state="readonly", width=16
        )
        hk_rec_combo.pack(side="right")
        self._style_combobox(hk_rec_combo, palette)

        row_hide = tk.Frame(card_hk, bg=palette["card_bg"])
        row_hide.pack(fill="x", pady=2)
        tk.Label(row_hide, text=tr("lbl_hide_hotkey"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        hk_hide_combo = ttk.Combobox(
            row_hide, textvariable=self.hide_hotkey_var,
            values=["Ctrl+F8", "Shift+F8", "Alt+F8", "F7", "Ctrl+F7", "F9", "Ctrl+F9", "F6", "Ctrl+H", "PAUSE", "INSERT"],
            state="readonly", width=16
        )
        hk_hide_combo.pack(side="right")
        self._style_combobox(hk_hide_combo, palette)

        custom_hk_rows = [
            (tr("lbl_clip_hotkey"), self.clip_hotkey_var),
            (tr("hk_word"), self.switcher_hk_word_var),
            (tr("hk_noswitch"), self.switcher_hk_nosw_var),
            (tr("hk_case"), self.switcher_hk_case_var),
        ]
        for label_text, var in custom_hk_rows:
            r = tk.Frame(card_hk, bg=palette["card_bg"])
            r.pack(fill="x", pady=2)
            tk.Label(r, text=label_text, font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
            rf = tk.Frame(r, bg=palette["card_bg"])
            rf.pack(side="right")
            btn_hk = tk.Button(
                rf, text=var.get() or tr("hk_off"), font=("Consolas", 8, "bold"), width=15,
                bg=palette["entry_bg"], fg=palette["text_main"],
                activebackground=palette["btn_active"], activeforeground=palette["accent"],
                relief="solid", bd=1, pady=2, cursor="hand2"
            )
            btn_hk.configure(command=lambda v=var, b=btn_hk, p=palette: self._start_hotkey_capture(v, b, p))
            btn_hk.pack(side="left", padx=(0, 4))
            tk.Button(
                rf, text="✕", font=("Segoe UI", 8), width=2,
                bg=palette["btn_bg"], fg=palette["text_muted"],
                activebackground=palette["btn_active"], activeforeground=palette["text_main"],
                relief="flat", cursor="hand2",
                command=lambda v=var, b=btn_hk, p=palette: self._clear_captured_hotkey(v, b, p)
            ).pack(side="left")

        # Card 2: Layout Switcher + Exclusions
        card_sw = self._create_card(parent, palette, tr("card_sw_main"))

        for lbl_key, var, is_bold in (
            ("chk_sw_enabled", self.switcher_enabled_var, True),
            ("chk_sw_auto", self.switcher_auto_var, False),
            ("chk_sw_live", self.switcher_live_var, False),
            ("chk_sw_edu", self.switcher_auto_edu_var, False),
        ):
            tk.Checkbutton(
                card_sw, text=tr(lbl_key), variable=var,
                font=("Segoe UI", 9, "bold" if is_bold else "normal"),
                fg=palette["text_main"], bg=palette["card_bg"],
                activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
            ).pack(anchor="w", pady=1)

        edu_cnt, excl_cnt = self.get_dict_stats() if self.get_dict_stats else (0, 0)
        row_dict = tk.Frame(card_sw, bg=palette["card_bg"])
        row_dict.pack(fill="x", pady=(4, 4))
        self._dict_stats_lbl = tk.Label(
            row_dict, text=tr("lbl_dict_stats", edu=edu_cnt, excl=excl_cnt),
            font=("Segoe UI", 8), fg=palette["text_muted"], bg=palette["card_bg"], anchor="w"
        )
        self._dict_stats_lbl.pack(side="left")

        def _on_reset_dict():
            if self.reset_dict:
                self.reset_dict()
            if hasattr(self, "_dict_stats_lbl") and self._dict_stats_lbl.winfo_exists():
                self._dict_stats_lbl.configure(text=tr("lbl_dict_stats", edu=0, excl=0))

        tk.Button(
            row_dict, text=tr("btn_reset_dict"), command=_on_reset_dict,
            font=("Segoe UI", 8), bg=palette["btn_bg"], fg=palette["text_muted"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", padx=8, pady=1, cursor="hand2"
        ).pack(side="right", padx=(4, 0))

        if self.open_dict:
            tk.Button(
                row_dict, text=tr("btn_open_dict"), command=self.open_dict,
                font=("Segoe UI", 8), bg=palette["btn_bg"],
                fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
                activebackground=palette["btn_active"], activeforeground=palette["text_main"],
                relief="flat", padx=8, pady=1, cursor="hand2"
            ).pack(side="right")

        tk.Label(card_sw, text=tr("lbl_excl_apps"), font=("Segoe UI", 8), fg=palette["text_muted"], bg=palette["card_bg"], anchor="w").pack(fill="x", pady=(2, 2))
        ent_apps = tk.Entry(
            card_sw, textvariable=self.switcher_excl_apps_var, font=("Consolas", 8),
            bg=palette["entry_bg"], fg=palette["text_main"], insertbackground=palette["text_main"], relief="solid", bd=1
        )
        ent_apps.pack(fill="x", pady=(0, 4))
        self._enhance_entry(ent_apps, palette)

        tk.Label(card_sw, text=tr("lbl_excl_words"), font=("Segoe UI", 8), fg=palette["text_muted"], bg=palette["card_bg"], anchor="w").pack(fill="x", pady=(2, 2))
        row_excl_w = tk.Frame(card_sw, bg=palette["card_bg"])
        row_excl_w.pack(fill="x", pady=(0, 2))
        self._excl_words_entry_ctrl = self._create_word_list_input(row_excl_w, palette, "switcher_excluded_words", width=0, side="fill")

        # Card 3: Clipboard History
        card_clip = self._create_card(parent, palette, tr("card_clipboard"))
        for lbl_key, var in (
            ("chk_clip_enabled", self.clip_enabled_var),
            ("chk_clip_after_paste", self.clip_after_paste_var),
            ("chk_clip_ignore_pwd", self.clip_ignore_pwd_var),
        ):
            tk.Checkbutton(
                card_clip, text=tr(lbl_key), variable=var,
                font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"],
                activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
            ).pack(anchor="w", pady=1)

        row_to = tk.Frame(card_clip, bg=palette["card_bg"])
        row_to.pack(fill="x", pady=(4, 0))
        tk.Label(row_to, text=tr("lbl_clip_timeout"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        timeout_opts = [self._timeout_to_label(m) for m in (5, 15, 30, 60, 0)]
        self.clip_timeout_var.set(self._timeout_to_label(self._label_to_timeout(self.clip_timeout_var.get())))
        clip_to_combo = ttk.Combobox(row_to, textvariable=self.clip_timeout_var, values=timeout_opts, state="readonly", width=14)
        clip_to_combo.pack(side="right")
        self._style_combobox(clip_to_combo, palette)

    def _render_sound_tab(self, parent, palette):
        """Tab 3: Tactile Bencho sound effects (background actions only — zero settings click sounds)."""
        from i18n import tr
        from sound_effects import play_sound

        card_m = self._create_card(parent, palette, tr("card_sound_main"))

        tk.Checkbutton(
            card_m, text=tr("chk_sound_master"), variable=self.sound_var,
            font=("Segoe UI", 9, "bold"), fg=palette["text_main"], bg=palette["card_bg"],
            activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
        ).pack(anchor="w", pady=(0, 6))

        row_vol = tk.Frame(card_m, bg=palette["card_bg"])
        row_vol.pack(fill="x", pady=2)
        tk.Label(row_vol, text=tr("lbl_sound_volume"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")

        vol_pct_lbl = tk.Label(
            row_vol, text=f"{self.sound_vol_var.get()} %",
            font=("Consolas", 9, "bold"), fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
            bg=palette["card_bg"], width=5, anchor="e"
        )
        vol_pct_lbl.pack(side="right")

        def _on_vol_change(v):
            iv = max(0, min(100, int(round(float(v) / 5.0) * 5)))
            self.sound_vol_var.set(iv)
            vol_pct_lbl.configure(text=f"{iv} %")

        scale_vol = ttk.Scale(row_vol, from_=0, to=100, value=self.sound_vol_var.get(), command=_on_vol_change)
        scale_vol.pack(side="right", fill="x", expand=True, padx=(12, 8))

        # Card 2: Per-event toggles & preview buttons
        card_ev = self._create_card(parent, palette, tr("card_sound_events"))

        def _preview_pair(s1, s2=None, scale1=1.0, scale2=1.0):
            v = max(0.05, self.sound_vol_var.get() / 100.0)
            play_sound(s1, volume=v * scale1)
            if s2 and self.window and self.window.winfo_exists():
                self.window.after(260, lambda: play_sound(s2, volume=v * scale2))

        event_rows = [
            (tr("chk_snd_dictation"), self.sound_dict_var, lambda: _preview_pair("perk", "hush", 1.0, 1.0)),
            (tr("chk_snd_switcher"), self.sound_sw_var, lambda: _preview_pair("glint", None, 0.55)),
            (tr("chk_snd_clipboard"), self.sound_clip_var, lambda: _preview_pair("wisp", "plop", 0.75, 0.85)),
        ]
        for text_lbl, var, preview_fn in event_rows:
            r = tk.Frame(card_ev, bg=palette["card_bg"])
            r.pack(fill="x", pady=3)
            tk.Checkbutton(
                r, text=text_lbl, variable=var,
                font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"],
                activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
            ).pack(side="left")
            tk.Button(
                r, text="▶", command=preview_fn,
                font=("Segoe UI", 8), width=3, bg=palette["btn_bg"],
                fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
                activebackground=palette["btn_active"], activeforeground=palette["text_main"],
                relief="flat", pady=2, cursor="hand2"
            ).pack(side="right")

    def _render_appearance_tab(self, parent, palette):
        """Tab 4: Interface Language, System startup, Theme, Opacity & Role Colors."""
        from i18n import tr

        # Card 1: System & Interface
        card_sys = self._create_card(parent, palette, tr("card_system"))

        row_ui = tk.Frame(card_sys, bg=palette["card_bg"])
        row_ui.pack(fill="x", pady=2)
        tk.Label(row_ui, text=tr("lbl_ui_lang"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        ui_combo = ttk.Combobox(row_ui, textvariable=self.ui_lang_var, values=["Auto", "Русский", "English"], state="readonly", width=18)
        ui_combo.pack(side="right")
        self._style_combobox(ui_combo, palette)
        ui_combo.bind("<<ComboboxSelected>>", self._on_ui_language_changed)

        tk.Checkbutton(
            card_sys, text=tr("chk_autostart"), variable=self.autostart_var,
            font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"],
            activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
        ).pack(anchor="w", pady=(3, 1))

        tk.Checkbutton(
            card_sys, text=tr("chk_always_show"), variable=self.always_show_widget_var,
            font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"],
            activebackground=palette["card_bg"], activeforeground=palette["text_main"], selectcolor=palette["chk_select"]
        ).pack(anchor="w", pady=1)

        # Card 2: Theme & Opacity
        card_theme = self._create_card(parent, palette, tr("card_theme_style"))

        row_theme = tk.Frame(card_theme, bg=palette["card_bg"])
        row_theme.pack(fill="x", pady=2)
        tk.Label(row_theme, text=tr("lbl_theme"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")
        dmap = get_theme_display_map()
        self.theme_var.set(dmap.get(self.theme, dmap["dark"]))
        theme_combo = ttk.Combobox(row_theme, textvariable=self.theme_var, values=[dmap[k] for k in THEME_ORDER], state="readonly", width=18)
        theme_combo.pack(side="right")
        self._style_combobox(theme_combo, palette)
        theme_combo.bind("<<ComboboxSelected>>", self._on_theme_selection_changed)

        row_opacity = tk.Frame(card_theme, bg=palette["card_bg"])
        row_opacity.pack(fill="x", pady=(6, 2))
        tk.Label(row_opacity, text=tr("lbl_opacity"), font=("Segoe UI", 9), fg=palette["text_main"], bg=palette["card_bg"]).pack(side="left")

        cur_pct = int(round(self.config.get_opacity() * 100))
        self.opacity_val_lbl = tk.Label(
            row_opacity, text=f"{cur_pct} %", font=("Consolas", 9, "bold"),
            fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
            bg=palette["card_bg"], width=5, anchor="e"
        )
        self.opacity_val_lbl.pack(side="right")

        def _on_opacity_change(v):
            val = max(20, min(100, int(round(float(v) / 5.0) * 5)))
            self.opacity_val_lbl.configure(text=f"{val} %")
            float_val = val / 100.0
            self.config.set_opacity(float_val)
            if self.on_settings_changed:
                self.on_settings_changed({"opacity": float_val})

        ttk.Scale(row_opacity, from_=20, to=100, value=cur_pct, command=_on_opacity_change).pack(
            side="right", fill="x", expand=True, padx=(12, 8)
        )

        # Card 3: Theme Colors
        card_colors = self._create_card(parent, palette, f"{tr('card_colors')} ({dmap.get(self.theme, self.theme)})")
        self.color_rows_container = tk.Frame(card_colors, bg=palette["card_bg"])
        self.color_rows_container.pack(fill="x", pady=1)
        self._refresh_color_card(palette)

        row_reset = tk.Frame(card_colors, bg=palette["card_bg"])
        row_reset.pack(fill="x", pady=(6, 0))
        tk.Button(
            row_reset, text=tr("btn_reset_colors"), command=lambda: self._reset_all_theme_colors(self.theme),
            font=("Segoe UI", 8), bg=palette["btn_bg"], fg=palette["text_muted"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", padx=10, pady=3, cursor="hand2"
        ).pack(anchor="w")

    def _render_about_tab(self, parent, palette):
        """Tab 5: About & Support (Variant B) + Diagnostics."""
        import webbrowser
        from i18n import tr, get_ui_language, APP_VERSION
        from app_logger import open_bug_report_email, open_log_folder
        from transcriber import get_active_device_info

        lang = get_ui_language()
        card = self._create_card(parent, palette, tr("card_about"))

        tk.Label(
            card, text=tr("about_heading"), font=("Segoe UI Semibold", 11),
            fg=palette["text_main"], bg=palette["card_bg"], anchor="w"
        ).pack(fill="x", pady=(0, 4))

        tk.Label(
            card, text=tr("about_body"), font=("Segoe UI", 9),
            fg=palette["text_muted"], bg=palette["card_bg"],
            wraplength=500, justify="left", anchor="w"
        ).pack(fill="x", pady=(0, 10))

        link_fg = palette["text_main"] if self.theme in ("silver", "light") else palette["accent"]

        def _add_link_row(label_text, text, url):
            row = tk.Frame(card, bg=palette["card_bg"])
            row.pack(fill="x", pady=2)
            tk.Label(
                row, text=label_text, font=("Segoe UI", 9),
                fg=palette["text_main"], bg=palette["card_bg"], width=22, anchor="w"
            ).pack(side="left")
            tk.Button(
                row, text=text, command=lambda u=url: webbrowser.open(u),
                font=("Segoe UI", 9, "underline"), fg=link_fg, bg=palette["card_bg"],
                activebackground=palette["card_bg"], activeforeground=palette["text_main"],
                relief="flat", bd=0, padx=2, cursor="hand2"
            ).pack(side="left")

        if lang == "ru":
            _add_link_row(tr("about_site_lbl"), "shagai-nablydai.ru", "https://shagai-nablydai.ru/")
            _add_link_row(tr("about_support_lbl"), "Boosty", "https://boosty.to/shagai")
            _add_link_row("", "CloudTips", "https://pay.cloudtips.ru/p/13ae970b")
        else:
            _add_link_row(tr("about_site_lbl"), "walkandobserve.com", "https://walkandobserve.com/")
            _add_link_row(tr("about_support_lbl"), "Patreon", "https://www.patreon.com/c/shagai4")

        _add_link_row(tr("about_contact_lbl"), "shagai.soft@gmail.com", "mailto:shagai.soft@gmail.com")

        tk.Label(
            card, text=tr("about_version", ver=APP_VERSION), font=("Segoe UI", 8),
            fg=palette["text_muted"], bg=palette["card_bg"], anchor="w"
        ).pack(fill="x", pady=(10, 0))

        # Card 2: Updates & Diagnostics
        import threading
        from updater import get_cached_update, check_for_updates, download_and_launch_update

        card_diag = self._create_card(parent, palette, tr("card_diag"))

        row_upd = tk.Frame(card_diag, bg=palette["card_bg"])
        row_upd.pack(fill="x", pady=(0, 6))

        upd_lbl = tk.Label(
            row_upd, text="", font=("Segoe UI", 8),
            fg=palette["text_muted"], bg=palette["card_bg"], anchor="w"
        )
        upd_lbl.pack(side="left", fill="x", expand=True)

        btn_upd = tk.Button(
            row_upd, text=tr("btn_check_updates"),
            font=("Segoe UI", 8), bg=palette["btn_bg"],
            fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", padx=10, pady=3, cursor="hand2"
        )
        btn_upd.pack(side="right")

        state_dl_url = [None]

        def _apply_upd_result(res):
            if not (self.window and self.window.winfo_exists() and upd_lbl.winfo_exists() and btn_upd.winfo_exists()):
                return
            st = res.get("status")
            if st == "update_available":
                ver = res.get("latest_version", "")
                state_dl_url[0] = res.get("download_url")
                upd_lbl.configure(text=tr("upd_available", ver=ver), fg=palette["accent"])
                btn_upd.configure(text=tr("btn_install_update", ver=ver), state="normal", command=_on_download_update)
            elif st in ("up_to_date", "no_releases"):
                upd_lbl.configure(text=tr("upd_up_to_date"), fg=palette["text_muted"])
                btn_upd.configure(text=tr("btn_check_updates"), state="normal", command=_on_check_updates)
            else:
                upd_lbl.configure(text=tr("upd_error"), fg=palette["text_muted"])
                btn_upd.configure(text=tr("btn_check_updates"), state="normal", command=_on_check_updates)

        def _on_download_update():
            url = state_dl_url[0]
            if not url:
                return
            btn_upd.configure(text="...", state="disabled")
            def _prog(pct, msg):
                if self.window and self.window.winfo_exists() and upd_lbl.winfo_exists():
                    self.window.after(0, lambda: upd_lbl.configure(text=f"{pct}% · {msg}", fg=palette["accent"]))
            def _worker():
                ok, msg = download_and_launch_update(url, progress_callback=_prog)
                if self.window and self.window.winfo_exists():
                    def _done():
                        if ok:
                            self._on_close()
                        elif upd_lbl.winfo_exists() and btn_upd.winfo_exists():
                            upd_lbl.configure(text=tr("upd_error"), fg="#E0A83B")
                            btn_upd.configure(state="normal")
                    self.window.after(0, _done)
            threading.Thread(target=_worker, daemon=True).start()

        def _on_check_updates():
            btn_upd.configure(state="disabled")
            upd_lbl.configure(text=tr("upd_checking"), fg=palette["text_muted"])
            def _worker():
                res = check_for_updates(APP_VERSION)
                if self.window and self.window.winfo_exists():
                    self.window.after(0, lambda r=res: _apply_upd_result(r))
            threading.Thread(target=_worker, daemon=True).start()

        btn_upd.configure(command=_on_check_updates)
        cached_upd = get_cached_update()
        if cached_upd:
            _apply_upd_result(cached_upd)

        row_diag = tk.Frame(card_diag, bg=palette["card_bg"])
        row_diag.pack(fill="x", pady=2)

        tk.Button(
            row_diag, text=tr("btn_send_bug"),
            command=lambda: open_bug_report_email(get_active_device_info()),
            font=("Segoe UI", 9), bg=palette["btn_bg"],
            fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", padx=12, pady=4, cursor="hand2"
        ).pack(side="left")

        tk.Button(
            row_diag, text=tr("btn_open_logs"), command=open_log_folder,
            font=("Segoe UI", 9), bg=palette["btn_bg"], fg=palette["text_muted"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", padx=12, pady=4, cursor="hand2"
        ).pack(side="right")

    def _refresh_color_card(self, palette=None):
        if palette is None:
            palette = self._get_theme_palette()
        if not hasattr(self, "color_rows_container") or not self.color_rows_container.winfo_exists():
            return
        for w in self.color_rows_container.winfo_children():
            w.destroy()

        theme = self.theme
        roles = get_theme_roles(theme)
        for role in roles:
            label_text = get_role_label(theme, role)
            self._create_color_row(self.color_rows_container, palette, theme, role, label_text)

    def _create_color_row(self, parent, palette, theme, role, label_text):
        row = tk.Frame(parent, bg=palette["card_bg"])
        row.pack(fill="x", pady=1.5)

        lbl = tk.Label(
            row,
            text=label_text,
            font=("Segoe UI", 9),
            fg=palette["text_main"],
            bg=palette["card_bg"],
            anchor="w"
        )
        lbl.pack(side="left", fill="x", expand=True)

        right_f = tk.Frame(row, bg=palette["card_bg"])
        right_f.pack(side="right")

        custom_hex = self.config.get_theme_color(theme, role)
        default_hex = THEME_ROLE_DEFAULTS.get(theme, {}).get(role.lower(), "#888888")
        display_hex = custom_hex if custom_hex else default_hex
        is_custom = bool(custom_hex)

        picker_box = tk.Frame(
            right_f,
            bg=palette["entry_bg"],
            highlightbackground=palette["card_border"],
            highlightthickness=1,
            cursor="hand2"
        )
        picker_box.pack(side="left", padx=(0, 4))

        swatch = tk.Canvas(
            picker_box,
            width=18,
            height=13,
            bg=display_hex,
            highlightthickness=1,
            highlightbackground=palette["card_border"],
            cursor="hand2"
        )
        swatch.pack(side="left", padx=(4, 5), pady=2)

        from i18n import tr
        hex_text = display_hex if is_custom else f"{display_hex} ({tr('color_auto')})"
        txt_hex = tk.Label(
            picker_box,
            text=hex_text,
            font=("Consolas", 8),
            fg=palette["text_main"],
            bg=palette["entry_bg"],
            cursor="hand2"
        )
        txt_hex.pack(side="left", padx=(0, 5), pady=2)

        btn_reset = tk.Button(
            right_f,
            text="✕",
            font=("Segoe UI", 8),
            width=2,
            height=1,
            bg=palette["btn_bg"],
            fg=palette["accent"] if is_custom else palette["text_muted"],
            activebackground=palette["btn_active"],
            activeforeground=palette["text_main"],
            relief="flat",
            cursor="hand2" if is_custom else "arrow",
            state="normal" if is_custom else "disabled"
        )
        btn_reset.pack(side="left")

        def _on_pick(e=None):
            from tkinter import colorchooser
            cur = self.config.get_theme_color(theme, role) or default_hex
            res = colorchooser.askcolor(initialcolor=cur, parent=self.window)
            if res and res[1]:
                new_hex = str(res[1]).upper()
                self.config.set_theme_color(theme, role, new_hex)
                if role == "border_grip":
                    self.config.set_theme_color(theme, "border", new_hex)
                    self.config.set_theme_color(theme, "grip", new_hex)
                self._on_color_updated(theme)

        def _on_reset():
            self.config.set_theme_color(theme, role, "")
            if role == "border_grip":
                self.config.set_theme_color(theme, "border", "")
                self.config.set_theme_color(theme, "grip", "")
            self._on_color_updated(theme)

        picker_box.bind("<Button-1>", _on_pick)
        swatch.bind("<Button-1>", _on_pick)
        txt_hex.bind("<Button-1>", _on_pick)
        btn_reset.configure(command=_on_reset)

    def _on_color_updated(self, theme):
        self._refresh_color_card()
        if self.on_settings_changed:
            self.on_settings_changed({"theme": theme, "theme_updated": True})

    def _reset_all_theme_colors(self, theme):
        self.config.reset_theme_colors(theme)
        self._on_color_updated(theme)

    def _create_card(self, parent, palette, title):
        """Clean Windows 11 flat card with 1px subtle border and consistent internal padding."""
        card = tk.Frame(
            parent,
            bg=palette["card_bg"],
            highlightbackground=palette["card_border"],
            highlightthickness=1,
            padx=14,
            pady=10
        )
        card.pack(fill="x", pady=(0, 8))
        if title:
            tk.Label(
                card,
                text=title,
                font=("Segoe UI Semibold", 9),
                fg=palette.get("card_title", palette["accent"]),
                bg=palette["card_bg"],
                anchor="w"
            ).pack(fill="x", pady=(0, 6))
        return card

    def _get_input_devices(self):
        import time
        now = time.time()
        cached = getattr(self, "_cached_input_devices", None)
        if cached is not None and (now - getattr(self, "_cached_input_devices_ts", 0.0)) < 15.0:
            return cached
        result = {}
        try:
            for idx, d in enumerate(sd.query_devices()):
                if d.get("max_input_channels", 0) > 0:
                    name = d.get("name", f"Microphone {idx}")
                    result[name] = idx
        except Exception:
            pass
        self._cached_input_devices = result
        self._cached_input_devices_ts = now
        return result

    def _play_test_sound(self):
        from system_integrations import play_audio_cue
        play_audio_cue("start")
        self.window.after(350, lambda: play_audio_cue("stop"))

    def _on_theme_selection_changed(self, event=None):
        new_theme = resolve_theme_code(self.theme_var.get())
        if new_theme != self.theme:
            self.theme = new_theme
            self.config.set("theme", self.theme)
            self._build_ui()
            if self.on_settings_changed:
                self.on_settings_changed({"theme": self.theme, "theme_updated": True})

    def _enhance_entry(self, entry: tk.Entry, palette: dict, on_before_paste=None):
        """
        Enables layout-independent Ctrl+V / Ctrl+C / Ctrl+X / Ctrl+A (works even on Russian layout!)
        and adds a clean themed right-click context menu (Cut / Copy / Paste / Select All).
        """
        from i18n import tr

        def _do_paste():
            if callable(on_before_paste):
                try:
                    on_before_paste()
                except Exception:
                    pass
            try:
                txt = entry.clipboard_get()
            except Exception:
                try:
                    import pyperclip
                    txt = pyperclip.paste()
                except Exception:
                    txt = ""
            if not txt:
                return
            try:
                if entry.selection_present():
                    entry.delete("sel.first", "sel.last")
            except Exception:
                pass
            entry.insert(tk.INSERT, txt)

        def _do_copy():
            try:
                if entry.selection_present():
                    sel = entry.selection_get()
                    entry.clipboard_clear()
                    entry.clipboard_append(sel)
            except Exception:
                pass

        def _do_cut():
            _do_copy()
            try:
                if entry.selection_present():
                    entry.delete("sel.first", "sel.last")
            except Exception:
                pass

        def _do_select_all():
            entry.selection_range(0, tk.END)
            entry.icursor(tk.END)

        def _on_ctrl_key(event):
            kc = int(getattr(event, "keycode", 0))
            if kc == 0x56:  # V
                _do_paste()
                return "break"
            elif kc == 0x43:  # C
                _do_copy()
                return "break"
            elif kc == 0x58:  # X
                _do_cut()
                return "break"
            elif kc == 0x41:  # A
                _do_select_all()
                return "break"
            return None

        def _show_ctx_menu(event):
            entry.focus_set()
            menu = tk.Menu(
                entry, tearoff=0,
                bg=palette["card_bg"], fg=palette["text_main"],
                activebackground=palette["btn_active"], activeforeground=palette["text_main"],
                font=("Segoe UI", 9), bd=1, relief="solid"
            )
            menu.add_command(label=tr("ctx_cut"), command=_do_cut)
            menu.add_command(label=tr("ctx_copy"), command=_do_copy)
            menu.add_command(label=tr("ctx_paste"), command=_do_paste)
            menu.add_separator()
            menu.add_command(label=tr("ctx_select_all"), command=_do_select_all)
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        entry.bind("<Control-KeyPress>", _on_ctrl_key)
        entry.bind("<Button-3>", _show_ctx_menu)

    def _create_word_list_input(self, parent, palette: dict, config_key: str, width: int = 26, side: str = "right"):
        """
        Clean Enter-to-add word list input:
        - User types comma-separated words and presses Enter -> saved to .txt file, input clears!
        - Shows live count badge + pencil edit button (Segoe MDL2 Assets) that opens the .txt document.
        """
        from i18n import tr
        placeholder = tr("ph_words_comma")

        wrap = tk.Frame(parent, bg=palette["card_bg"])
        if side == "fill":
            wrap.pack(fill="x", expand=True)
        else:
            wrap.pack(side="right")

        ent_kwargs = dict(
            font=("Segoe UI", 9),
            bg=palette["entry_bg"],
            fg=palette["text_muted"],
            insertbackground=palette["text_main"],
            relief="solid",
            bd=1,
        )
        if width > 0:
            ent_kwargs["width"] = width
        ent = tk.Entry(wrap, **ent_kwargs)
        if side == "fill":
            ent.pack(side="left", fill="x", expand=True, padx=(0, 6))
        else:
            ent.pack(side="left", padx=(0, 6))

        is_ph = [True]
        ent.insert(0, placeholder)

        count_now = len(self.config.load_word_list(config_key))
        lbl_cnt = tk.Label(
            wrap, text=str(count_now), font=("Consolas", 8, "bold"),
            fg=palette["text_muted"], bg=palette["card_bg"], width=3, anchor="e"
        )
        lbl_cnt.pack(side="left", padx=(0, 4))

        btn_edit = tk.Button(
            wrap, text="\uE70F", font=("Segoe MDL2 Assets", 9),
            width=3, bg=palette["btn_bg"],
            fg=palette["text_main"] if self.theme in ("silver", "light") else palette["accent"],
            activebackground=palette["btn_active"], activeforeground=palette["text_main"],
            relief="flat", pady=2, cursor="hand2",
            command=lambda k=config_key: self.config.open_word_list_file(k)
        )
        btn_edit.pack(side="left")
        self._attach_tooltip(btn_edit, tr("tip_edit_list"), palette)

        def _clear_ph(e=None):
            if is_ph[0]:
                ent.delete(0, tk.END)
                ent.configure(fg=palette["text_main"])
                is_ph[0] = False

        def _restore_ph(e=None):
            if not ent.get().strip():
                ent.delete(0, tk.END)
                ent.insert(0, placeholder)
                ent.configure(fg=palette["text_muted"])
                is_ph[0] = True

        def _commit_pending(e=None):
            if is_ph[0]:
                return "break"
            raw = ent.get().strip()
            if not raw:
                return "break"
            added, total = self.config.add_words_to_list(config_key, raw)
            ent.delete(0, tk.END)
            if lbl_cnt.winfo_exists():
                if added > 0:
                    lbl_cnt.configure(text=f"+{added}", fg=palette["accent"])
                    self.window.after(1400, lambda t=total: lbl_cnt.winfo_exists() and lbl_cnt.configure(text=str(t), fg=palette["text_muted"]))
                else:
                    lbl_cnt.configure(text=str(total), fg=palette["text_muted"])
            if self.on_settings_changed:
                self.on_settings_changed({config_key: self.config.get(config_key, "")})
            return "break"

        ent.bind("<FocusIn>", _clear_ph)
        ent.bind("<FocusOut>", _restore_ph)
        ent.bind("<Return>", _commit_pending)
        self._enhance_entry(ent, palette, on_before_paste=_clear_ph)

        return _commit_pending

    def _on_reset_position_click(self):
        if self.on_reset_position:
            self.on_reset_position()

    def _save_settings(self):
        theme = resolve_theme_code(self.theme_var.get()) if hasattr(self, "theme_var") else self.theme
        hotkey = self.hotkey_var.get().upper() if hasattr(self, "hotkey_var") else self.config.get("hotkey", "F8")
        hide_hotkey = self.hide_hotkey_var.get() if hasattr(self, "hide_hotkey_var") else self.config.get("hide_hotkey", "Ctrl+F8")
        sound = self.sound_var.get() if hasattr(self, "sound_var") else self.config.get("sound_enabled", True)
        sound_volume = round((self.sound_vol_var.get() / 100.0), 2) if hasattr(self, "sound_vol_var") else float(self.config.get("sound_volume", 0.70))
        sound_dict = self.sound_dict_var.get() if hasattr(self, "sound_dict_var") else self.config.get("sound_dictation", True)
        sound_sw = self.sound_sw_var.get() if hasattr(self, "sound_sw_var") else self.config.get("sound_switcher", True)
        sound_clip = self.sound_clip_var.get() if hasattr(self, "sound_clip_var") else self.config.get("sound_clipboard", True)
        clean_disfluencies = self.clean_disfluencies_var.get() if hasattr(self, "clean_disfluencies_var") else self.config.get("clean_disfluencies", True)
        restore_clipboard = self.restore_clipboard_var.get() if hasattr(self, "restore_clipboard_var") else self.config.get("restore_clipboard", True)
        # Flush any words still typed in the Enter-to-add inputs before saving
        for fn_attr in ("_vocab_entry_ctrl", "_excl_words_entry_ctrl"):
            fn = getattr(self, fn_attr, None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
        custom_vocab = self.config.get("custom_vocabulary", "")
        autostart = self.autostart_var.get() if hasattr(self, "autostart_var") else self.config.is_autostart_enabled()
        always_show_widget = self.always_show_widget_var.get() if hasattr(self, "always_show_widget_var") else self.config.get("always_show_widget", False)

        ui_rev = {"Auto": "auto", "Русский": "ru", "English": "en"}
        ui_language = ui_rev.get(self.ui_lang_var.get(), "auto") if hasattr(self, "ui_lang_var") else self.config.get("ui_language", "auto")

        dict_rev = {
            "Auto": "auto", "Русский (ru)": "ru", "English (en)": "en",
            "Deutsch (de)": "de", "Español (es)": "es", "Français (fr)": "fr", "Українська (uk)": "uk"
        }
        dict_language = dict_rev.get(self.dict_lang_var.get(), "auto") if hasattr(self, "dict_lang_var") else self.config.get("language", "auto")
        whisper_model = self._model_label_to_code(self.whisper_model_var.get()) if hasattr(self, "whisper_model_var") else self.config.get("whisper_model", "auto")

        sw_enabled = self.switcher_enabled_var.get() if hasattr(self, "switcher_enabled_var") else self.config.get("switcher_enabled", True)
        sw_auto = self.switcher_auto_var.get() if hasattr(self, "switcher_auto_var") else self.config.get("switcher_auto", True)
        sw_live = self.switcher_live_var.get() if hasattr(self, "switcher_live_var") else self.config.get("switcher_live_switch", True)
        sw_auto_edu = self.switcher_auto_edu_var.get() if hasattr(self, "switcher_auto_edu_var") else self.config.get("switcher_auto_education", True)
        sw_hk_word = self.switcher_hk_word_var.get() if hasattr(self, "switcher_hk_word_var") else self.config.get("switcher_hotkey_word", "Pause")
        sw_hk_nosw = self.switcher_hk_nosw_var.get() if hasattr(self, "switcher_hk_nosw_var") else self.config.get("switcher_hotkey_noswitch", "RShift+Pause")
        sw_hk_case = self.switcher_hk_case_var.get() if hasattr(self, "switcher_hk_case_var") else self.config.get("switcher_hotkey_case", "RShift+Up")
        sw_excl_apps = self.switcher_excl_apps_var.get() if hasattr(self, "switcher_excl_apps_var") else self.config.get("switcher_excluded_apps", "")
        sw_excl_words = self.config.get("switcher_excluded_words", "")

        clip_enabled = self.clip_enabled_var.get() if hasattr(self, "clip_enabled_var") else self.config.get("clipboard_history_enabled", True)
        clip_after_paste = self.clip_after_paste_var.get() if hasattr(self, "clip_after_paste_var") else self.config.get("clipboard_show_after_paste", True)
        clip_ignore_pwd = self.clip_ignore_pwd_var.get() if hasattr(self, "clip_ignore_pwd_var") else self.config.get("clipboard_ignore_passwords", True)
        clip_hotkey = self.clip_hotkey_var.get() if hasattr(self, "clip_hotkey_var") else self.config.get("clipboard_hotkey", "Alt+V")
        clip_timeout = self._label_to_timeout(self.clip_timeout_var.get()) if hasattr(self, "clip_timeout_var") else int(self.config.get("clipboard_clear_minutes", 30))

        typing_mode = self.config.get("typing_mode", "paste")
        if hasattr(self, "typing_var"):
            typing_mode = "paste" if "Ctrl+V" in self.typing_var.get() else "unicode"

        from i18n import tr
        mic = self.config.get("input_device", "")
        if hasattr(self, "mic_var"):
            mic_val = self.mic_var.get()
            mic = "" if mic_val in (tr("mic_default"), "По умолчанию (системный)", "System default") else mic_val

        from transcriber import has_nvidia_cuda_gpu
        compute = self.config.get("compute_device", "cpu")
        if not has_nvidia_cuda_gpu():
            compute = "cpu"
        elif hasattr(self, "compute_var"):
            compute = "cpu" if "CPU" in self.compute_var.get() else "cuda"

        self.config.set("theme", theme)
        self.config.set("hotkey", hotkey)
        self.config.set("hide_hotkey", hide_hotkey)
        self.config.set("ui_language", ui_language)
        self.config.set("language", dict_language)
        self.config.set("whisper_model", whisper_model)
        self.config.set("custom_vocabulary", custom_vocab)
        self.config.set("sound_enabled", sound)
        self.config.set("sound_volume", sound_volume)
        self.config.set("sound_dictation", sound_dict)
        self.config.set("sound_switcher", sound_sw)
        self.config.set("sound_clipboard", sound_clip)
        self.config.set("clean_disfluencies", clean_disfluencies)
        self.config.set("restore_clipboard", restore_clipboard)
        self.config.set("clipboard_history_enabled", clip_enabled)
        self.config.set("clipboard_show_after_paste", clip_after_paste)
        self.config.set("clipboard_ignore_passwords", clip_ignore_pwd)
        self.config.set("clipboard_hotkey", clip_hotkey)
        self.config.set("clipboard_clear_minutes", clip_timeout)
        self.config.set("typing_mode", typing_mode)
        self.config.set("input_device", mic)
        self.config.set("compute_device", compute)
        self.config.set("always_show_widget", always_show_widget)
        self.config.set("switcher_enabled", sw_enabled)
        self.config.set("switcher_auto", sw_auto)
        self.config.set("switcher_live_switch", sw_live)
        self.config.set("switcher_auto_education", sw_auto_edu)
        self.config.set("switcher_hotkey_word", sw_hk_word)
        self.config.set("switcher_hotkey_noswitch", sw_hk_nosw)
        self.config.set("switcher_hotkey_case", sw_hk_case)
        self.config.set("switcher_excluded_apps", sw_excl_apps)
        self.config.set("switcher_excluded_words", sw_excl_words)
        self.config.set_autostart(autostart)

        if self.on_settings_changed:
            self.on_settings_changed({
                "theme": theme,
                "hotkey": hotkey,
                "hide_hotkey": hide_hotkey,
                "ui_language": ui_language,
                "language": dict_language,
                "whisper_model": whisper_model,
                "custom_vocabulary": custom_vocab,
                "sound_enabled": sound,
                "sound_volume": sound_volume,
                "sound_dictation": sound_dict,
                "sound_switcher": sound_sw,
                "sound_clipboard": sound_clip,
                "restore_clipboard": restore_clipboard,
                "clipboard_history_enabled": clip_enabled,
                "clipboard_show_after_paste": clip_after_paste,
                "clipboard_ignore_passwords": clip_ignore_pwd,
                "clipboard_hotkey": clip_hotkey,
                "clipboard_clear_minutes": clip_timeout,
                "typing_mode": typing_mode,
                "input_device": mic,
                "compute_device": compute,
                "always_show_widget": always_show_widget,
                "switcher_enabled": sw_enabled,
                "switcher_auto": sw_auto,
                "switcher_live_switch": sw_live,
                "switcher_auto_education": sw_auto_edu,
                "switcher_hotkey_word": sw_hk_word,
                "switcher_hotkey_noswitch": sw_hk_nosw,
                "switcher_hotkey_case": sw_hk_case,
                "switcher_excluded_apps": sw_excl_apps,
                "switcher_excluded_words": sw_excl_words,
                "theme_updated": True
            })

        self._on_close()

    def _cancel_hotkey_capture(self):
        from i18n import tr
        if self._capture_target is not None:
            var, btn, prev_val, pal = self._capture_target
            self._capture_target = None
            try:
                if btn.winfo_exists():
                    btn.configure(text=prev_val or tr("hk_off"), fg=pal["text_main"], bg=pal["entry_bg"])
            except Exception:
                pass
        if self.window and self.window.winfo_exists():
            try:
                self.window.unbind("<KeyPress>")
            except Exception:
                pass
        if self.on_pause_switcher:
            self.on_pause_switcher(False)

    def _clear_captured_hotkey(self, var, btn, palette):
        from i18n import tr
        self._cancel_hotkey_capture()
        var.set(tr("hk_off"))
        btn.configure(text=tr("hk_off"), fg=palette["text_muted"], bg=palette["entry_bg"])

    def _start_hotkey_capture(self, var, btn, palette):
        from i18n import tr
        self._cancel_hotkey_capture()
        prev_val = var.get()
        self._capture_target = (var, btn, prev_val, palette)
        btn.configure(text=tr("hk_press"), fg=palette["accent"], bg=palette["btn_active"])
        if self.on_pause_switcher:
            self.on_pause_switcher(True)
        self.window.focus_force()
        self.window.bind("<KeyPress>", self._on_hotkey_capture_keypress)

    def _on_hotkey_capture_keypress(self, event):
        if self._capture_target is None:
            return "break"
        import ctypes
        u32 = ctypes.windll.user32
        vk = int(event.keycode)

        # Esc cancels capture
        if vk == 0x1B:
            self._cancel_hotkey_capture()
            return "break"

        # Ignore lone modifier key presses while user is still holding them
        if vk in (0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x14):
            return "break"

        vk_names = {
            0x13: "Pause", 0x26: "Up", 0x28: "Down", 0x25: "Left", 0x27: "Right",
            0x24: "Home", 0x23: "End", 0x21: "PgUp", 0x22: "PgDn",
            0x2D: "Insert", 0x2E: "Delete", 0x20: "Space", 0x09: "Tab", 0x08: "Backspace",
            0x6B: "Num+", 0x6D: "Num-", 0x6A: "Num*", 0x6F: "Num/",
            0xDB: "[", 0xDD: "]", 0xBA: ";", 0xDE: "'", 0xBC: ",", 0xBE: ".",
            0xBF: "/", 0xDC: "\\", 0xC0: "`", 0xBD: "-", 0xBB: "=",
            0x91: "ScrollLock",
            0x70: "F1", 0x71: "F2", 0x72: "F3", 0x73: "F4", 0x74: "F5", 0x75: "F6",
            0x76: "F7", 0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7B: "F12",
        }
        key_name = vk_names.get(vk)
        if not key_name:
            if (0x41 <= vk <= 0x5A) or (0x30 <= vk <= 0x39):
                key_name = chr(vk)
            else:
                return "break"

        mods = []
        if u32.GetAsyncKeyState(0xA3) & 0x8000:
            mods.append("RCtrl")
        elif u32.GetAsyncKeyState(0xA2) & 0x8000 or (u32.GetAsyncKeyState(0x11) & 0x8000):
            mods.append("Ctrl")

        if u32.GetAsyncKeyState(0xA5) & 0x8000:
            mods.append("RAlt")
        elif u32.GetAsyncKeyState(0xA4) & 0x8000 or (u32.GetAsyncKeyState(0x12) & 0x8000):
            mods.append("Alt")

        if u32.GetAsyncKeyState(0xA1) & 0x8000:
            mods.append("RShift")
        elif u32.GetAsyncKeyState(0xA0) & 0x8000 or (u32.GetAsyncKeyState(0x10) & 0x8000):
            mods.append("LShift")

        combo = "+".join(mods + [key_name])
        var, btn, _, pal = self._capture_target
        self._capture_target = None
        var.set(combo)
        try:
            btn.configure(text=combo, fg=pal["text_main"], bg=pal["entry_bg"])
            self.window.unbind("<KeyPress>")
        except Exception:
            pass
        if self.on_pause_switcher:
            self.on_pause_switcher(False)
        return "break"

    def _attach_tooltip(self, widget, text: str, palette: dict):
        """Attaches a clean themed hover tooltip popup to a widget (e.g. circular '?' info icon)."""
        tip_win = [None]

        def _show(event=None):
            if tip_win[0] is not None or not (self.window and self.window.winfo_exists()):
                return
            try:
                tw = tk.Toplevel(self.window)
                tw.overrideredirect(True)
                tw.attributes("-topmost", True)
                tw.configure(bg=palette["card_border"])
                inner = tk.Frame(tw, bg=palette["card_bg"], padx=10, pady=8)
                inner.pack(padx=1, pady=1)
                tk.Label(
                    inner, text=text, font=("Segoe UI", 8),
                    fg=palette["text_main"], bg=palette["card_bg"],
                    justify="left", anchor="w"
                ).pack()
                tw.update_idletasks()
                rx = widget.winfo_rootx() + 18
                ry = widget.winfo_rooty() + 20
                sw = tw.winfo_screenwidth()
                sh = tw.winfo_screenheight()
                w = tw.winfo_reqwidth()
                h = tw.winfo_reqheight()
                if rx + w > sw - 12:
                    rx = max(12, sw - w - 12)
                if ry + h > sh - 12:
                    ry = max(12, widget.winfo_rooty() - h - 6)
                tw.geometry(f"+{rx}+{ry}")
                tip_win[0] = tw
            except Exception:
                tip_win[0] = None

        def _hide(event=None):
            if tip_win[0] is not None:
                try:
                    tip_win[0].destroy()
                except Exception:
                    pass
                tip_win[0] = None

        widget.bind("<Enter>", _show)
        widget.bind("<Leave>", _hide)
        widget.bind("<Destroy>", _hide)

    def _on_close(self):
        self._cancel_hotkey_capture()
        if self.window:
            try:
                self.window.unbind_all("<MouseWheel>")
            except Exception:
                pass
            self.window.destroy()
            self.window = None
