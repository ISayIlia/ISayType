import tkinter as tk
import time
import math
import ctypes
import os
import numpy as np
from PIL import Image, ImageFilter, ImageDraw, ImageTk
from system_integrations import (
    show_native_context_menu,
    get_work_area_for_rect,
    apply_window_styles,
    apply_backdrop_blur,
    set_window_glass_transparency,
    sample_screen_luminance,
    HWND_TOPMOST
)

try:
    # Enable per-monitor DPI awareness for crystal-clear rendering
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

from ctypes import wintypes

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
WDA_EXCLUDEFROMCAPTURE = 0x00000011

class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ('biSize', wintypes.DWORD),
        ('biWidth', wintypes.LONG),
        ('biHeight', wintypes.LONG),
        ('biPlanes', wintypes.WORD),
        ('biBitCount', wintypes.WORD),
        ('biCompression', wintypes.DWORD),
        ('biSizeImage', wintypes.DWORD),
        ('biXPelsPerMeter', wintypes.LONG),
        ('biYPelsPerMeter', wintypes.LONG),
        ('biClrUsed', wintypes.DWORD),
        ('biClrImportant', wintypes.DWORD)
    ]

def hex_to_rgb(hex_str):
    if not hex_str:
        return (255, 255, 255)
    s = str(hex_str).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (255, 255, 255)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (255, 255, 255)

def rgb_to_hex(r, g, b):
    return f"#{int(max(0, min(255, r))):02X}{int(max(0, min(255, g))):02X}{int(max(0, min(255, b))):02X}"

# Themes Palette (Dark, Frosted Silver, Cyber Amber, Liquid Glass, Metal)
THEMES = {
    "dark": {
        "bg": "#18181C",
        "border": "#2E2E36",
        "border_rec": "#204260",
        "grip": "#4E4E5A",
        "separator": "#2A2A34",
        "text_main": "#EDEDF2",    # Soft muted white
        "text_label": "#F0F0F5",   # Brighter soft white for "Диктовка"
        "text_muted": "#9A9AA6",   # Secondary muted text
        "keycap_bg": "#22222A",
        "keycap_border": "#363642",
        "keycap_text": "#EDEDF2",
        "accent": "#60CDFF",        # Windows 11 Fluent Light Blue
        "accent_peak": "#9EE6FF",   # Peak overload highlight
        "icon_color": "#EDEDF2",
        "mic_head_color": "#EDEDF2",  # White mic head — same as icon_color in dark theme
    },
    "silver": {
        "bg": "#D6DAE2",           # Refined frosted silver / platinum
        "border": "#B4B9C6",        # Crisp metallic contour
        "border_rec": "#B81D24",    # Crimson contour when recording (matches accent)
        "grip": "#707684",          # Sleek titanium grip dots
        "separator": "#B8BDCA",     # Subtle metallic divider
        "text_main": "#1A1D24",     # Sharp dark titanium text
        "text_label": "#101216",    # Crisp dark for "Диктовка"
        "text_muted": "#4B5262",    # Clean dark silver muted text
        "keycap_bg": "#E8EBF2",     # High-end metallic keycap button
        "keycap_border": "#B8BDCB", # Keycap border
        "keycap_text": "#101216",
        "accent": "#B81D24",        # Unified crimson accent across widget, popup & settings
        "accent_peak": "#E02830",   # Bright crimson peak
        "icon_color": "#1A1D24",    # Crisp dark outline microphone body
        "mic_head_color": "#B81D24",  # Crimson mic head matches icon in silver theme
    },
    "cyber_amber": {
        "bg": "#15161A",           # Deep dark cyberpunk background
        "border": "#FFD600",        # Vibrant neon yellow border
        "border_rec": "#FF3D00",    # Neon red-orange contour when recording
        "grip": "#3A3C4D",          # Dark slate grip dots
        "separator": "#2A2C38",     # Dark divider
        "text_main": "#EDEDF2",     # Soft crisp white
        "text_label": "#EDEDF2",    # "Диктовка"
        "text_muted": "#8A8C9E",    # Muted secondary text
        "keycap_bg": "#181920",     # Dark keycap base
        "keycap_border": "#252631", # Subtle dark border
        "keycap_text": "#FFD600",   # Neon yellow key text
        "accent": "#FFD600",        # Neon yellow accent
        "accent_peak": "#FF3D00",   # Peak overload red-orange
        "icon_color": "#EDEDF2",    # White mic body
        "mic_head_color": "#FFD600",  # Neon yellow mic head capsule
    },
    "liquid_glass": {
        "bg": "#1E242C",           # Translucent glass base with backdrop blur
        "border": "#9DB6CF",        # Specular rim highlight border
        "border_rec": "#FF4D6D",    # Ruby glass contour when recording
        "grip": "#6C7C93",          # Glass grip dots
        "separator": "#3D4958",     # Semi-transparent divider
        "text_main": "#FFFFFF",     # Pure white text
        "text_label": "#FFFFFF",
        "text_muted": "#9DB0C6",
        "keycap_bg": "",            # Transparent container per "Single Glass Layer"
        "keycap_border": "#52647C",
        "keycap_text": "#FFFFFF",
        "accent": "#54A0FF",        # Luminous liquid blue accent
        "accent_peak": "#FF6B81",
        "icon_color": "#FFFFFF",
        "mic_head_color": "#54A0FF",
    },
    "metal": {
        "bg": "#D4AF37",           # Polished gold / metal bar
        "border": "#FFE082",        # Polished specular brass/gold highlight border
        "border_rec": "#D9381E",    # Ruby metallic contour when recording
        "grip": "#6E5A35",          # Dark bronze grip dots
        "separator": "#7A6335",     # Dark bronze divider
        "text_main": "#000000",     # Strictly black text (bold)
        "text_label": "#000000",    # Crisp black for "Диктовка"
        "text_muted": "#3D3016",    # Deep dark bronze muted text
        "keycap_bg": "#E5C658",     # Brushed gold keycap
        "keycap_border": "#8C7120", # Keycap bronze border
        "keycap_text": "#000000",   # Strictly black
        "accent": "#855F08",        # Polished gold accent
        "accent_peak": "#D9381E",   # Ruby peak
        "icon_color": "#000000",    # Black outline microphone body
        "mic_head_color": "#855F08",  # Burnished gold mic head
    }
}
# Alias "light" to "silver" for backwards compatibility
THEMES["light"] = THEMES["silver"]


class DictationWidget:
    def __init__(self, config_manager, on_toggle_recording, on_exit_app, on_open_settings=None):
        self.config = config_manager
        self.on_toggle_recording = on_toggle_recording
        self.on_exit_app = on_exit_app
        self.on_open_settings = on_open_settings

        self.theme_name = self.config.get("theme", "dark")
        self.colors = self.get_effective_colors(self.theme_name)
        self.hotkey_label = self.config.get("hotkey", "F8").upper()

        self.root = tk.Tk()
        self.root.title("Whisper Dictation")
        self.root.overrideredirect(True)
        self.root.wm_attributes("-topmost", True)

        # Apply window opacity (0.20 to 1.00)
        self.opacity = self.config.get_opacity()
        self.set_opacity(self.opacity)

        # Transparent background outside rounded pill
        self.TRANS_COLOR = "#010101"
        self.root.wm_attributes("-transparentcolor", self.TRANS_COLOR)
        self.root.configure(bg=self.TRANS_COLOR)

        self.WIDTH = 224
        self.HEIGHT = 50
        self.pill_x1 = 4
        self.pill_y1 = 2
        self.pill_x2 = 220
        self.pill_y2 = 36
        self.pill_w = self.pill_x2 - self.pill_x1  # 216
        self.pill_h = self.pill_y2 - self.pill_y1  # 34
        self.pill_r = 17.0
        self._is_topmost = True
        self.is_hidden = False
        self._excluded_for_drag = False
        self._last_drag_glass_ts = 0.0

        # Position restoration
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        work = get_work_area_for_rect(0, 0, self.WIDTH, self.HEIGHT)

        saved_x = self.config.get("widget_x", -1)
        saved_y = self.config.get("widget_y", -1)
        if saved_x >= 0 and saved_y >= 0 and saved_x < work.right and saved_y < work.bottom:
            pos_x, pos_y = saved_x, saved_y
        else:
            pos_x = work.right - self.pill_x2 - 16
            pos_y = work.bottom - self.pill_y2 - 12  # 12px air margin above taskbar (2x from 6px)

        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}+{pos_x}+{pos_y}")

        self.canvas = tk.Canvas(
            self.root,
            width=self.WIDTH,
            height=self.HEIGHT,
            bg=self.TRANS_COLOR,
            highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True)

        # Drag state
        self.offset_x = 0
        self.offset_y = 0
        self.is_dragging = False
        self._is_glass_light_mode = False
        self._last_lum_check = 0.0
        self._cached_work_area = None

        # Visual state
        self.state = "initializing"  # "initializing", "idle", "recording", "processing", "done"
        self.rec_start_time = 0
        self.raw_volume = 0.0
        self.smooth_volume = 0.0
        from i18n import tr
        self.device_info = tr("status_not_loaded")
        self.status_text = tr("widget_loading")

        # Bind events
        self.canvas.bind("<Button-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Button-3>", self._show_context_menu)
        self.canvas.bind("<Motion>", self._on_hover)

        # System close protocol
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit_app)

        # Initialize glass & metal backgrounds & precalculated refraction arrays
        self._glass_bg_photo = None
        self._metal_bg_photo = None
        self._last_glass_pos = None
        self._last_screen_sig = None

        # Precalculate optical refraction mesh for pill (inspired by bilalgursen/liquid-glass SDF lens)
        self._refract_pad = 8
        pad = self._refract_pad
        r = self.pill_r
        y_g, x_g = np.mgrid[0:self.pill_h, 0:self.pill_w].astype(np.float32)
        p_cx = np.clip(x_g, r, self.pill_w - r)
        p_cy = np.full_like(y_g, self.pill_h / 2.0 - 0.5)
        d_x = x_g - p_cx
        d_y = y_g - p_cy
        dist_g = np.hypot(d_x, d_y)

        # Smoothstep SDF lens profile: crystal-clear center, smooth optical bending at curved rim
        edge_t = np.clip((dist_g - (r - 8.5)) / 8.5, 0.0, 1.0)
        smooth_lens = edge_t * edge_t * (3.0 - 2.0 * edge_t)
        disp_base = np.sin(smooth_lens * np.pi) * 4.2
        ang_ref = np.arctan2(d_y, d_x)
        cos_a = np.cos(ang_ref)
        sin_a = np.sin(ang_ref)

        def _build_sample_coords(disp_scale):
            sx = x_g + pad + self.pill_x1 + cos_a * (disp_base * disp_scale)
            sy = y_g + pad + self.pill_y1 + sin_a * (disp_base * disp_scale)
            x0 = np.clip(np.floor(sx).astype(int), 0, self.WIDTH + 2 * pad - 2)
            y0 = np.clip(np.floor(sy).astype(int), 0, self.HEIGHT + 2 * pad - 2)
            fx = sx - x0
            fy = sy - y0
            return x0, y0, x0 + 1, y0 + 1, fx, fy

        # Subtle RGB chromatic dispersion at the lens rim (R refracts slightly more, B slightly less)
        self._refract_r = _build_sample_coords(1.16)
        self._refract_g = _build_sample_coords(1.00)
        self._refract_b = _build_sample_coords(0.84)

        # Fresnel specular glow along the rim (bright top-left, subtle bounce bottom-right)
        nx = d_x / np.maximum(dist_g, 1e-4)
        ny = d_y / np.maximum(dist_g, 1e-4)
        top_left_light = np.clip((-0.55 * nx - 0.85 * ny + 0.18) / 1.0, 0.0, 1.0) ** 1.25
        bot_right_bounce = np.clip((0.45 * nx + 0.85 * ny - 0.25) / 1.0, 0.0, 1.0) ** 1.8 * 0.28
        self._edge_fade = np.clip(top_left_light + bot_right_bounce, 0.0, 1.0)
        self._fresnel_rim = (np.clip((dist_g - (r - 3.0)) / 3.0, 0.0, 1.0) ** 2.0) * self._edge_fade

        # Precalculate soft, beautifully diffused drop shadow mask for liquid glass
        sm = Image.new("L", (self.WIDTH, self.HEIGHT), 0)
        d_sm = ImageDraw.Draw(sm)
        d_sm.rounded_rectangle(
            [self.pill_x1 + 4, self.pill_y1 + 4, self.pill_x2 - 4, self.pill_y2 + 2],
            radius=16,
            fill=48  # Soft, delicate ~19% opacity, not too black!
        )
        self._shadow_mask = sm.filter(ImageFilter.GaussianBlur(radius=3.5))

        # Precalculate capsule pill masks (full-window + local for clean rounded paste)
        pm = Image.new("L", (self.WIDTH, self.HEIGHT), 0)
        d_pm = ImageDraw.Draw(pm)
        d_pm.rounded_rectangle([self.pill_x1, self.pill_y1, self.pill_x2 - 1, self.pill_y2 - 1], radius=self.pill_r, fill=255)
        self._pill_mask = pm

        lpm = Image.new("L", (self.pill_w, self.pill_h), 0)
        ImageDraw.Draw(lpm).rounded_rectangle([0, 0, self.pill_w - 1, self.pill_h - 1], radius=self.pill_r, fill=255)
        self._local_pill_mask = lpm

        # Draw initial frame
        self._update_metal_background()
        self.redraw()

        # Respect default hidden mode when 'always_show_widget' is False
        if not self.config.get("always_show_widget", False):
            self.hide_widget()

        # Start animation loop
        self.root.after(25, self._animate_loop)

        self.root.after(50, self._update_glass_background)
        self.root.after(500, self._check_glass_timer)

    def get_hwnd(self):
        self.root.update_idletasks()
        return self.root.winfo_id()

    def get_root_hwnd(self):
        self.root.update_idletasks()
        child_hwnd = self.root.winfo_id()
        root_hwnd = user32.GetAncestor(child_hwnd, 2)  # GA_ROOT = 2
        return root_hwnd if root_hwnd else child_hwnd

    def _capture_screen_under_widget(self, wx, wy, w, h):
        """
        Captures live screen content directly underneath the widget (open windows, icons, desktop).
        During drag, WDA_EXCLUDEFROMCAPTURE stays active continuously so DWM never self-captures
        the widget (zero distortion smear). At rest, toggles WDA_EXCLUDEFROMCAPTURE + DwmFlush()
        for a clean capture and immediately restores 0 so Win+Shift+S screenshots always see it.
        """
        root_hwnd = None
        toggled_here = False
        try:
            root_hwnd = self.get_root_hwnd()
            if root_hwnd and not self._excluded_for_drag:
                user32.SetWindowDisplayAffinity(root_hwnd, WDA_EXCLUDEFROMCAPTURE)
                toggled_here = True
                try:
                    ctypes.windll.dwmapi.DwmFlush()
                except Exception:
                    pass
            hdc_screen = user32.GetDC(0)
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            hbm = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
            old_hbm = gdi32.SelectObject(hdc_mem, hbm)

            gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, wx, wy, SRCCOPY | CAPTUREBLT)

            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0

            buf = ctypes.create_string_buffer(w * h * 4)
            gdi32.GetDIBits(hdc_mem, hbm, 0, h, buf, ctypes.byref(bmi), 0)

            gdi32.SelectObject(hdc_mem, old_hbm)
            gdi32.DeleteObject(hbm)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(0, hdc_screen)

            arr = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
            return Image.fromarray(arr[:, :, [2, 1, 0]])
        except Exception:
            return None
        finally:
            if toggled_here and root_hwnd:
                try:
                    user32.SetWindowDisplayAffinity(root_hwnd, 0)
                except Exception:
                    pass

    def _generate_glass_background(self, wx, wy):
        """
        Renders true optical liquid glass with live desktop/window capture:
        1. Captures live screen under widget (open windows, desktop, icons).
        2. Applies soft drop shadow under the capsule.
        3. Applies optical lens refraction distortion along curved bevel.
        4. Applies Gaussian blur for frosted glass texture (zero color tint).
        5. Asymmetric white specular edge stroke on top & left (in both light and dark modes).
        6. Masks with transparent colorkey #010101 outside capsule and shadow.
        """
        W = self.WIDTH
        H = self.HEIGHT
        pad = self._refract_pad

        # 1. Capture live screen content under widget with margin
        screen_large = self._capture_screen_under_widget(wx - pad, wy - pad, W + 2 * pad, H + 2 * pad)
        if screen_large is None:
            screen_large = Image.new("RGB", (W + 2 * pad, H + 2 * pad), (24, 32, 44))

        # Crop corresponding to window (WxH) for base
        bg_crop = screen_large.crop((pad, pad, pad + W, pad + H)).convert("RGBA")

        # Composite soft drop shadow onto captured live screen
        shadow_black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        bg_with_shadow = Image.composite(shadow_black, bg_crop, self._shadow_mask)

        # 2. Optical SDF refraction with subtle RGB chromatic aberration & frosted blur
        arr_large = np.array(screen_large, dtype=np.float32)

        def _sample_channel(ch_idx, coords):
            x0, y0, x1, y1, fx, fy = coords
            ch = arr_large[:, :, ch_idx]
            return (
                ch[y0, x0] * (1.0 - fx) * (1.0 - fy) +
                ch[y0, x1] * fx * (1.0 - fy) +
                ch[y1, x0] * (1.0 - fx) * fy +
                ch[y1, x1] * fx * fy
            )

        refracted = np.stack([
            _sample_channel(0, self._refract_r),
            _sample_channel(1, self._refract_g),
            _sample_channel(2, self._refract_b),
        ], axis=-1).clip(0, 255).astype(np.uint8)

        pill_refracted = Image.fromarray(refracted, mode="RGB")
        pill_blurred = pill_refracted.filter(ImageFilter.GaussianBlur(radius=11)).convert("RGBA")

        # 3. Background luminance with hysteresis (matches clipboard popup threshold 142)
        small = pill_blurred.resize((1, 1))
        r, g, b, _ = small.getpixel((0, 0))
        lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
        should_be_light = (lum > 130) if self._is_glass_light_mode else (lum > 144)
        self._is_glass_light_mode = should_be_light

        # 4. Semi-transparent gradient tint (White Frost vs Color Tint) per Specification Part 3
        if self._is_glass_light_mode:
            custom_tint = self.config.get_theme_color("liquid_glass", "widgetlight")
            if not custom_tint:
                custom_tint = self.config.get_theme_color("liquid_glass", "widget")
        else:
            custom_tint = self.config.get_theme_color("liquid_glass", "widget")

        tint_hex = custom_tint if custom_tint else "#FFFFFF"
        tr, tg, tb = hex_to_rgb(tint_hex)
        is_white = (tr >= 245 and tg >= 245 and tb >= 245)

        arr_tint = np.zeros((self.pill_h, self.pill_w, 4), dtype=np.uint8)
        if is_white:
            if self._is_glass_light_mode:
                # Brighter translucent milky frost for high contrast with black text (matches clipboard popup)
                arr_tint[:, :, 0] = 255
                arr_tint[:, :, 1] = 255
                arr_tint[:, :, 2] = 255
                alphas = np.linspace(152, 118, self.pill_h, dtype=np.float32)
                arr_tint[:, :, 3] = alphas[:, None].astype(np.uint8)
                pill_blurred.alpha_composite(Image.fromarray(arr_tint, mode="RGBA"))
            else:
                # Subtle translucent smoked dark glass for high contrast with white text (matches clipboard popup)
                arr_tint[:, :, 0] = 10
                arr_tint[:, :, 1] = 14
                arr_tint[:, :, 2] = 22
                alphas = np.linspace(108, 128, self.pill_h, dtype=np.float32)
                arr_tint[:, :, 3] = alphas[:, None].astype(np.uint8)
                pill_blurred.alpha_composite(Image.fromarray(arr_tint, mode="RGBA"))

                # Delicate top glass highlight sheen to preserve liquid-glass depth
                sheen = np.zeros((self.pill_h, self.pill_w, 4), dtype=np.uint8)
                sheen[:, :, 0] = 255
                sheen[:, :, 1] = 255
                sheen[:, :, 2] = 255
                sheen_h = max(1, int(self.pill_h * 0.32))
                sheen[:sheen_h, :, 3] = np.linspace(28, 0, sheen_h, dtype=np.float32)[:, None].astype(np.uint8)
                pill_blurred.alpha_composite(Image.fromarray(sheen, mode="RGBA"))
        else:
            # Color tint preserving optical blur (matches clipboard popup)
            arr_tint[:, :, 0] = tr
            arr_tint[:, :, 1] = tg
            arr_tint[:, :, 2] = tb
            top_a = 158 if self._is_glass_light_mode else 142
            mid_a = 108 if self._is_glass_light_mode else 96
            bot_a = 132 if self._is_glass_light_mode else 118
            half = self.pill_h // 2
            top_half = np.linspace(top_a, mid_a, half, endpoint=False, dtype=np.float32)
            bot_half = np.linspace(mid_a, bot_a, self.pill_h - half, dtype=np.float32)
            alphas = np.concatenate([top_half, bot_half])
            arr_tint[:, :, 3] = alphas[:, None].astype(np.uint8)
            pill_blurred.alpha_composite(Image.fromarray(arr_tint, mode="RGBA"))

        # 5. Asymmetric rim highlight & specular edge (Accent) — always clean glass rim (no red border on recording)
        custom_accent = self.config.get_theme_color("liquid_glass", "accent")
        if custom_accent:
            ar, ag, ab = hex_to_rgb(custom_accent)
        elif not is_white:
            # Auto-calculate: lighten glass tint by 65% towards white
            ar = int(min(255, tr + (255 - tr) * 0.65))
            ag = int(min(255, tg + (255 - tg) * 0.65))
            ab = int(min(255, tb + (255 - tb) * 0.65))
        else:
            ar, ag, ab = (255, 255, 255)

        # Soft Fresnel inner bevel glow
        fresnel_layer = np.zeros((self.pill_h, self.pill_w, 4), dtype=np.uint8)
        fresnel_layer[:, :, 0] = ar
        fresnel_layer[:, :, 1] = ag
        fresnel_layer[:, :, 2] = ab
        fresnel_layer[:, :, 3] = np.clip(self._fresnel_rim * 72.0, 0, 255).astype(np.uint8)
        pill_blurred.alpha_composite(Image.fromarray(fresnel_layer, mode="RGBA"))

        stroke_img = Image.new("RGBA", (self.pill_w, self.pill_h), (0, 0, 0, 0))
        d_stroke = ImageDraw.Draw(stroke_img)
        d_stroke.rounded_rectangle(
            [1, 1, self.pill_w - 2, self.pill_h - 2],
            radius=self.pill_r,
            outline=(ar, ag, ab, 255),
            width=1
        )
        arr_stroke = np.array(stroke_img)
        arr_stroke[:, :, 3] = (arr_stroke[:, :, 3].astype(np.float32) * self._edge_fade).astype(np.uint8)
        pill_blurred.alpha_composite(Image.fromarray(arr_stroke, mode="RGBA"))

        # 6. Composite soft feathered shadow onto captured live screen
        shadow_black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        bg_with_shadow = Image.composite(shadow_black, bg_crop, self._shadow_mask)

        # Paste rounded glass pill onto bg_with_shadow using local rounded mask (no square corner overwrite)
        bg_with_shadow.paste(pill_blurred, (self.pill_x1, self.pill_y1), self._local_pill_mask)

        # 7. Clean binary colorkey compositing (avoids any dirty colorkey edge fringe)
        arr_bg_shadow = np.array(bg_with_shadow)
        arr_sm = np.array(self._shadow_mask)
        arr_pm = np.array(self._pill_mask)

        active_mask = (arr_pm > 0) | (arr_sm > 3)

        arr_final = np.full((H, W, 4), (1, 1, 1, 255), dtype=np.uint8)
        arr_final[active_mask] = arr_bg_shadow[active_mask]

        final_img = Image.fromarray(arr_final, mode="RGBA")
        return ImageTk.PhotoImage(final_img)

    def _update_glass_background(self, wx=None, wy=None):
        try:
            if wx is None:
                wx = self.root.winfo_x()
            if wy is None:
                wy = self.root.winfo_y()
            self._glass_bg_photo = self._generate_glass_background(wx, wy)
            self.redraw()
        except Exception:
            pass

    def check_adaptive_luminance(self):
        """Immediately re-evaluates background when widget position settles."""
        self._update_glass_background()

    def _check_screen_change(self):
        """Samples underlying screen to detect window movements or app switching."""
        try:
            wx = self.root.winfo_x()
            wy = self.root.winfo_y()
            thumb = self._capture_screen_under_widget(wx + 20, wy + 15, 8, 8)
            if thumb:
                sig = int(np.mean(np.array(thumb)))
                last_sig = getattr(self, "_last_screen_sig", None)
                if last_sig is not None and abs(sig - last_sig) > 4:
                    self._last_screen_sig = sig
                    self._update_glass_background()
                elif last_sig is None:
                    self._last_screen_sig = sig
        except Exception:
            pass

    def _check_glass_timer(self):
        if not self.is_hidden and not self.is_dragging:
            cur_pos = (self.root.winfo_x(), self.root.winfo_y())
            if getattr(self, "_last_glass_pos", None) != cur_pos:
                self._last_glass_pos = cur_pos
                self._update_glass_background()
            else:
                self._check_screen_change()
        self.root.after(500, self._check_glass_timer)

    def _create_text(self, x, y, **kwargs):
        return self.canvas.create_text(x, y, **kwargs)

    def set_opacity(self, opacity_val):
        """Sets overall window opacity from 0.20 (20%) to 1.00 (100%)."""
        try:
            val = max(0.20, min(1.0, float(opacity_val)))
            self.opacity = val
            self.root.wm_attributes("-alpha", val)
        except Exception:
            pass

    def get_effective_colors(self, theme_name=None):
        """Resolves palette merging factory defaults with user custom role colors."""
        if theme_name is None:
            theme_name = self.theme_name
        base = dict(THEMES.get(theme_name, THEMES["dark"]))

        if theme_name != "liquid_glass":
            # 1. Widget (цвет фона)
            custom_widget = self.config.get_theme_color(theme_name, "widget")
            if custom_widget:
                base["bg"] = custom_widget
                if theme_name in ("dark", "silver", "cyber_amber"):
                    base["keycap_bg"] = custom_widget

            # 2. Text (цвет текста)
            custom_text = self.config.get_theme_color(theme_name, "text_main")
            if custom_text:
                base["text_main"] = custom_text
                base["text_label"] = custom_text
                base["keycap_text"] = custom_text

            # 3. Mic Head (головка микрофона)
            custom_mic_head = self.config.get_theme_color(theme_name, "mic_head")
            if custom_mic_head:
                base["mic_head_color"] = custom_mic_head

            # 4. Mic Body (корпус микрофона)
            custom_mic_body = self.config.get_theme_color(theme_name, "mic_body")
            if custom_mic_body:
                base["icon_color"] = custom_mic_body
                base["mic_body_color"] = custom_mic_body

            # 5. Keycap Border (обводка кнопки F8)
            custom_keycap_border = self.config.get_theme_color(theme_name, "keycap_border")
            if custom_keycap_border:
                base["keycap_border"] = custom_keycap_border

            # 6. Accent (акцентный цвет: точка готовности справа, индикация звука)
            custom_accent = self.config.get_theme_color(theme_name, "accent")
            if custom_accent:
                base["accent"] = custom_accent
                base["accent_peak"] = custom_accent

            # 7. Border & Grip (обводка виджета и точки перемещения объединены)
            custom_border_grip = (
                self.config.get_theme_color(theme_name, "border_grip")
                or self.config.get_theme_color(theme_name, "border")
                or self.config.get_theme_color(theme_name, "grip")
            )
            if custom_border_grip:
                base["border"] = custom_border_grip
                base["grip"] = custom_border_grip

        return base

    def _generate_metal_background(self, base_hex, border_hex, is_silver=False):
        """
        Generates authentic brushed metal ingot capsule (Brushed Silver or Brushed Gold/Metal)
        with 5-point specular gradient, horizontal brushed micro-grain, and diagonal sheen.
        """
        from theme_surfaces import generate_brushed_metal_image

        W = self.WIDTH
        H = self.HEIGHT
        pw = self.pill_w
        ph = self.pill_h

        metal_img = generate_brushed_metal_image(
            pw, ph, base_hex,
            is_silver=is_silver,
            diagonal_sheen=True,
            grain_strength=4.6 if is_silver else 5.2,
            draw_bottom_chamfer=False
        )

        # Delicate inner top specular bevel line only (no dark stripe at bottom of capsule)
        br, bg, bb = hex_to_rgb(base_hex)
        d_metal = ImageDraw.Draw(metal_img)
        hl_color = (min(255, br + 72), min(255, bg + 74), min(255, bb + 78), 210)
        d_metal.line([18, 2, pw - 18, 2], fill=hl_color, width=1)

        final_canvas = Image.new("RGBA", (W, H), (1, 1, 1, 0))
        pill_mask_crop = self._pill_mask.crop((self.pill_x1, self.pill_y1, self.pill_x2, self.pill_y2))
        final_canvas.paste(metal_img, (self.pill_x1, self.pill_y1), mask=pill_mask_crop)

        # Crisp metallic border outline
        d_final = ImageDraw.Draw(final_canvas)
        b_rgb = hex_to_rgb(border_hex)
        d_final.rounded_rectangle(
            [self.pill_x1, self.pill_y1, self.pill_x2, self.pill_y2],
            radius=self.pill_r,
            outline=(b_rgb[0], b_rgb[1], b_rgb[2], 255),
            width=1
        )

        arr_final = np.array(final_canvas)
        arr_pm = np.array(self._pill_mask)
        colorkey_img = np.full((H, W, 4), (1, 1, 1, 255), dtype=np.uint8)
        colorkey_img[arr_pm > 0] = arr_final[arr_pm > 0]

        return ImageTk.PhotoImage(Image.fromarray(colorkey_img, mode="RGBA"))

    def _update_metal_background(self):
        try:
            if self.theme_name in ("metal", "silver", "light"):
                t_key = "silver" if self.theme_name in ("silver", "light") else "metal"
                is_silv = (t_key == "silver")
                base_hex = self.config.get_theme_color(t_key, "widget") or THEMES[t_key]["bg"]
                border_hex = THEMES[t_key]["border_rec"] if self.state == "recording" else (
                    self.config.get_theme_color(t_key, "border_grip")
                    or self.config.get_theme_color(t_key, "border")
                    or THEMES[t_key]["border"]
                )
                self._metal_bg_photo = self._generate_metal_background(base_hex, border_hex, is_silver=is_silv)
        except Exception as e:
            print(f"Error generating metal bg: {e}")

    def apply_theme(self, theme_name=None):
        if theme_name is not None:
            self.theme_name = theme_name
        self.colors = self.get_effective_colors(self.theme_name)
        if self.theme_name in ("metal", "silver", "light"):
            self._update_metal_background()
        elif self.theme_name == "liquid_glass":
            self._update_glass_background()
        self.redraw()

    def apply_hotkey(self, hotkey_name):
        self.hotkey_label = hotkey_name.upper()
        self.redraw()

    def set_topmost(self, is_topmost):
        """Toggles topmost state cleanly without flickering."""
        if getattr(self, "_is_topmost", None) == is_topmost:
            return
        self._is_topmost = is_topmost
        try:
            self.root.wm_attributes("-topmost", is_topmost)
            HWND_TOPMOST = -1
            HWND_NOTOPMOST = -2
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            hwnd = self.get_root_hwnd()
            target_pos = HWND_TOPMOST if is_topmost else HWND_NOTOPMOST
            user32.SetWindowPos(hwnd, target_pos, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass

    def hide_widget(self):
        """Hides the widget from screen."""
        self.is_hidden = True
        self.root.withdraw()

    def show_widget(self):
        """Restores the widget to screen and maintains styles/topmost."""
        self.is_hidden = False
        self.root.deiconify()
        apply_window_styles(self.root)
        self.set_topmost(self._is_topmost)
        if self.theme_name == "liquid_glass":
            self._update_glass_background()

    def toggle_visibility(self):
        """Toggles widget visibility between hidden and visible."""
        if self.is_hidden:
            self.show_widget()
        else:
            self.hide_widget()

    def position_bottom_center(self):
        """Positions widget cleanly at bottom-center of the active monitor's work area."""
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            work = get_work_area_for_rect(pt.x, pt.y, 1, 1)
        else:
            work = get_work_area_for_rect(self.root.winfo_x(), self.root.winfo_y(), self.WIDTH, self.HEIGHT)
        pos_x = work.left + (work.right - work.left - self.WIDTH) // 2
        pos_y = work.bottom - self.pill_y2 - 14
        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}+{int(pos_x)}+{int(pos_y)}")
        self._last_glass_pos = (int(pos_x), int(pos_y))
        if self.theme_name == "liquid_glass":
            self._update_glass_background(int(pos_x), int(pos_y))

    def reset_position(self):
        """Resets widget position to default floating coordinates."""
        work = get_work_area_for_rect(self.root.winfo_x(), self.root.winfo_y(), self.WIDTH, self.HEIGHT)
        pos_x = work.right - self.pill_x2 - 16
        pos_y = work.bottom - self.pill_y2 - 12  # 12px air margin above taskbar (2x from 6px)
        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}+{pos_x}+{pos_y}")
        self.config.set("widget_x", pos_x)
        self.config.set("widget_y", pos_y)
        if self.theme_name == "liquid_glass":
            self._update_glass_background()
        if self.is_hidden:
            self.show_widget()

    def set_state(self, state, status_text=None, device_info=None):
        old_state = self.state
        self.state = state
        if status_text:
            self.status_text = status_text
        if device_info:
            self.device_info = device_info
        if state == "recording":
            self.rec_start_time = time.time()
            self.smooth_volume = 0.0
        if self.theme_name == "liquid_glass" and ((old_state == "recording") != (state == "recording")):
            self._update_glass_background()
        if self.theme_name in ("metal", "silver", "light") and ((old_state == "recording") != (state == "recording")):
            self._update_metal_background()
        self.redraw()

    def set_volume(self, raw_vol):
        self.raw_volume = raw_vol

    def _draw_rounded_pill(self, x1, y1, x2, y2, r, fill, outline, width=1.0):
        points = [
            x1 + r, y1,
            x2 - r, y1,
            x2, y1,
            x2, y1 + r,
            x2, y2 - r,
            x2, y2,
            x2 - r, y2,
            x1 + r, y2,
            x1, y2,
            x1, y2 - r,
            x1, y1 + r,
            x1, y1
        ]
        return self.canvas.create_polygon(points, fill=fill, outline=outline, width=width, smooth=True)

    def _draw_thin_mic_icon(self, cx, cy, head_color, body_color):
        """Draws thin outline microphone with separate colors for head capsule and body (cradle+stem+foot)."""
        # Head (capsule) — rendered in head_color (blue for dark, red for silver)
        # Top arc of capsule
        self.canvas.create_arc(cx - 3.5, cy - 8, cx + 3.5, cy - 1, start=0, extent=180, outline=head_color, width=1.5, style="arc")
        # Capsule vertical lines
        self.canvas.create_line(cx - 3.5, cy - 4.5, cx - 3.5, cy + 2, fill=head_color, width=1.5)
        self.canvas.create_line(cx + 3.5, cy - 4.5, cx + 3.5, cy + 2, fill=head_color, width=1.5)
        # Bottom arc of capsule
        self.canvas.create_arc(cx - 3.5, cy - 2, cx + 3.5, cy + 5, start=180, extent=180, outline=head_color, width=1.5, style="arc")

        # Body (cradle + stem + foot) — rendered in body_color (icon_color)
        # Cradle U-arc
        self.canvas.create_arc(cx - 6.5, cy - 4, cx + 6.5, cy + 8, start=180, extent=180, outline=body_color, width=1.2, style="arc")
        # Stem
        self.canvas.create_line(cx, cy + 8, cx, cy + 11.5, fill=body_color, width=1.2)
        # Foot base line
        self.canvas.create_line(cx - 3.5, cy + 11.5, cx + 3.5, cy + 11.5, fill=body_color, width=1.2)

    def redraw(self):
        self.canvas.delete("all")
        W = self.WIDTH
        H = self.HEIGHT
        c = dict(self.colors)
        pill_x1 = getattr(self, "pill_x1", 4)
        pill_y1 = getattr(self, "pill_y1", 2)
        pill_x2 = getattr(self, "pill_x2", 220)
        pill_y2 = getattr(self, "pill_y2", 36)
        pill_r = getattr(self, "pill_r", 17)
        mid_y = (pill_y1 + pill_y2) // 2
        content_ox = pill_x1 - 2

        # 1. Base pill background & contour
        if self.theme_name == "liquid_glass":
            custom_accent = self.config.get_theme_color("liquid_glass", "accent")

            if self._is_glass_light_mode:
                text_color = self.config.get_theme_color("liquid_glass", "text_light_bg") or "#000000"
                def_accent = "#000000"
            else:
                text_color = self.config.get_theme_color("liquid_glass", "text_dark_bg") or "#FFFFFF"
                def_accent = "#FFFFFF"

            acc_color = custom_accent if custom_accent else def_accent

            c["text_main"] = text_color
            c["text_label"] = text_color
            c["text_muted"] = text_color
            c["icon_color"] = text_color
            c["keycap_text"] = text_color
            c["keycap_bg"] = ""
            c["keycap_border"] = acc_color
            c["separator"] = text_color
            c["accent"] = acc_color
            c["accent_peak"] = acc_color
            c["mic_head_color"] = acc_color
            c["grip"] = text_color

            # Individual overrides for liquid glass if user customized them
            custom_mic_head = self.config.get_theme_color("liquid_glass", "mic_head")
            if custom_mic_head:
                c["mic_head_color"] = custom_mic_head

            custom_mic_body = self.config.get_theme_color("liquid_glass", "mic_body")
            if custom_mic_body:
                c["icon_color"] = custom_mic_body

            custom_keycap_border = self.config.get_theme_color("liquid_glass", "keycap_border")
            if custom_keycap_border:
                c["keycap_border"] = custom_keycap_border

            custom_border_grip = (
                self.config.get_theme_color("liquid_glass", "border_grip")
                or self.config.get_theme_color("liquid_glass", "grip")
            )
            if custom_border_grip:
                c["grip"] = custom_border_grip

            # Draw authentic optical liquid glass pill image (refracted, blurred, colorless, with shadow)
            if hasattr(self, "_glass_bg_photo") and self._glass_bg_photo:
                self.canvas.create_image(0, 0, image=self._glass_bg_photo, anchor="nw")
            else:
                self._draw_rounded_pill(pill_x1, pill_y1, pill_x2, pill_y2, pill_r, c["bg"], c["border"], width=1.0)
        elif self.theme_name in ("metal", "silver", "light"):
            if hasattr(self, "_metal_bg_photo") and self._metal_bg_photo:
                self.canvas.create_image(0, 0, image=self._metal_bg_photo, anchor="nw")
            else:
                bg = c["bg"]
                pill_border = c["border_rec"] if self.state == "recording" else c["border"]
                self._draw_rounded_pill(pill_x1, pill_y1, pill_x2, pill_y2, pill_r, bg, pill_border, width=1.0)
        else:
            # Solid themes (Dark, Silver, Cyber Amber) - strictly NO shadow per specification
            bg = c["bg"]
            pill_border = c["border_rec"] if self.state == "recording" else c["border"]
            border_w = 1.5 if self.theme_name == "cyber_amber" else 1.0
            self._draw_rounded_pill(pill_x1, pill_y1, pill_x2, pill_y2, pill_r, bg, pill_border, width=border_w)

        # Typography style (Bold for Metal per specification)
        is_metal = (self.theme_name == "metal")
        f_norm = ("Segoe UI", 9, "bold" if is_metal else "normal")
        f_bold = ("Segoe UI", 10, "bold")
        f_small = ("Segoe UI", 9, "bold" if is_metal else "normal")

        # 2. Grip handle zone (6 dots)
        for dy in [-6, 0, 6]:
            self.canvas.create_oval(11 + content_ox, mid_y + dy - 1.0, 13 + content_ox, mid_y + dy + 1.0, fill=c["grip"], outline="")
            self.canvas.create_oval(16 + content_ox, mid_y + dy - 1.0, 18 + content_ox, mid_y + dy + 1.0, fill=c["grip"], outline="")
        if self.state != "recording":
            self.canvas.create_line(26 + content_ox, mid_y - 8, 26 + content_ox, mid_y + 8, fill=c["separator"], width=1)

        from i18n import tr

        # 3. Dynamic content
        if self.state == "idle":
            # Thin Outline Microphone — head uses accent-based color, body uses icon_color
            mic_x = 40 + content_ox
            mic_head = c.get("mic_head_color", c["accent"])
            self._draw_thin_mic_icon(mic_x, mid_y - 1, mic_head, c["icon_color"])

            # Dynamic Keycap Badge ([F8], [F4], etc.)
            badge_x = 52 + content_ox
            badge_w = max(26, len(self.hotkey_label) * 8 + 10)
            badge_y1 = mid_y - 9
            badge_y2 = mid_y + 9
            self._draw_rounded_pill(badge_x, badge_y1, badge_x + badge_w, badge_y2, 4, c["keycap_bg"], c["keycap_border"], width=1.0)
            self._create_text(badge_x + badge_w / 2, mid_y, text=self.hotkey_label, fill=c["keycap_text"], font=f_norm)

            # Localized label ("Диктовка" / "Dictate")
            label_x = badge_x + badge_w + 38
            self._create_text(label_x, mid_y, text=tr("widget_dictation"), fill=c["text_label"], font=f_norm)

            # Ready accent dot
            ready_x = pill_x2 - 14
            self.canvas.create_oval(ready_x - 2, mid_y - 2, ready_x + 2, mid_y + 2, fill=c["accent"], outline="")

        elif self.state == "recording":
            # Clean recording circle with halo (no vertical separator overlapping it)
            dot_x = 32 + content_ox
            self.canvas.create_oval(dot_x - 3, mid_y - 3, dot_x + 3, mid_y + 3, fill=c["accent"], outline="")
            self.canvas.create_oval(dot_x - 5, mid_y - 5, dot_x + 5, mid_y + 5, outline=c["accent"], width=1.0)

            # Ultra-thin 9-bar Live Audio Equalizer
            bar_start = 50 + content_ox
            bar_xs = [bar_start + i * 7 for i in range(9)]
            bar_weights = [0.4, 0.65, 0.9, 1.15, 1.35, 1.15, 0.9, 0.65, 0.4]
            t = time.time() * 15

            max_bar_h = 24
            for i, (bx, weight) in enumerate(zip(bar_xs, bar_weights)):
                wave = math.sin(t + i * 0.75) * 0.25 + 0.75
                h = 4 + max_bar_h * self.smooth_volume * weight * wave
                h = max(3, min(max_bar_h, h))

                is_peak = (h > max_bar_h * 0.7) or (self.smooth_volume > 0.4 and weight > 0.85)
                bar_color = c["accent"] if is_peak else c["text_main"]
                self.canvas.create_line(bx, mid_y - h/2, bx, mid_y + h/2, width=1.5, capstyle="round", fill=bar_color)

            # Elapsed recording timer
            elapsed = int(time.time() - self.rec_start_time)
            mins = elapsed // 60
            secs = elapsed % 60
            timer_str = f"{mins:02d}:{secs:02d}"
            timer_x = pill_x2 - 28
            self._create_text(timer_x, mid_y, text=timer_str, fill=c["text_muted"], font=f_norm)

        elif self.state == "processing":
            t = time.time() * 6
            start_dot = 36 + content_ox
            acc_col = c["accent"]
            for i, dx in enumerate([start_dot, start_dot + 9, start_dot + 18]):
                scale = math.sin(t - i * 0.8) * 0.5 + 0.5
                r = 1.2 + scale * 1.0
                self.canvas.create_oval(dx - r, mid_y - r, dx + r, mid_y + r, fill=acc_col, outline="")

            txt_x = 116 + content_ox
            self._create_text(txt_x, mid_y, text=tr("widget_processing"), fill=acc_col, font=f_norm)

        elif self.state == "done":
            chk_x = 36 + content_ox
            self._create_text(chk_x, mid_y, text="✓", fill=c["accent"], font=f_bold)
            self._create_text(chk_x + 55, mid_y, text=tr("widget_done"), fill=c["accent"], font=f_norm)

        elif self.state == "no_signal":
            dot_x = 36 + content_ox
            self._create_text(dot_x, mid_y, text="!", fill=c["accent"], font=f_bold)
            self._create_text(dot_x + 68, mid_y, text=tr("widget_no_signal"), fill=c["text_muted"], font=f_norm)

        elif self.state == "initializing":
            t = time.time() * 5
            r = 1.8 + math.sin(t) * 0.7
            dot_x = 34 + content_ox
            self.canvas.create_oval(dot_x - r, mid_y - r, dot_x + r, mid_y + r, fill=c["text_muted"], outline="")
            self._create_text(dot_x + 65, mid_y, text=self.status_text, fill=c["text_muted"], font=f_norm)

        elif self.state == "error":
            dot_x = 34 + content_ox
            self._create_text(dot_x, mid_y, text="!", fill=c["accent"], font=f_bold)
            self._create_text(dot_x + 65, mid_y, text=tr("widget_error"), fill=c["text_muted"], font=f_norm)

    def _animate_loop(self):
        if self.state == "recording":
            noise_floor = 0.002
            val = max(0.0, self.raw_volume - noise_floor)
            target = min(1.0, val * 16.0)

            if target > self.smooth_volume:
                self.smooth_volume = self.smooth_volume * 0.25 + target * 0.75
            else:
                self.smooth_volume = self.smooth_volume * 0.82 + target * 0.18
            self.redraw()
        elif self.state in ("processing", "initializing"):
            self.redraw()

        self.root.after(25, self._animate_loop)

    def _on_hover(self, event):
        ox = getattr(self, "pill_x1", 4) - 2
        if event.x <= (28 + ox):
            self.canvas.config(cursor="size_all")
        else:
            self.canvas.config(cursor="hand2")

    def _on_mouse_down(self, event):
        ox = getattr(self, "pill_x1", 4) - 2
        if event.x <= (28 + ox):
            # Grip handle clicked -> initiate dragging
            self.is_dragging = True
            self.offset_x = event.x_root - self.root.winfo_x()
            self.offset_y = event.y_root - self.root.winfo_y()
            # Cache work area at drag start for 60+ FPS butter-smooth dragging
            self._cached_work_area = get_work_area_for_rect(
                self.root.winfo_x(), self.root.winfo_y(), self.WIDTH, self.HEIGHT
            )
            if self.theme_name == "liquid_glass":
                try:
                    hwnd = self.get_root_hwnd()
                    if hwnd:
                        user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
                        self._excluded_for_drag = True
                        ctypes.windll.dwmapi.DwmFlush()
                except Exception:
                    pass
        else:
            # Action area clicked -> toggle recording
            self.is_dragging = False
            self.on_toggle_recording()

    def _on_mouse_move(self, event):
        if self.is_dragging:
            new_x = event.x_root - self.offset_x
            new_y = event.y_root - self.offset_y

            work = getattr(self, "_cached_work_area", None)
            if not work:
                work = get_work_area_for_rect(new_x, new_y, self.WIDTH, self.HEIGHT)
                self._cached_work_area = work

            # Magnetic snap to bottom Windows taskbar with 12px "air" (2x from 6px)
            target_bottom_y = work.bottom - self.pill_y2 - 12
            if abs(new_y - target_bottom_y) <= 20:
                new_y = target_bottom_y

            # Gentle snap to right edge of monitor
            target_right_x = work.right - self.pill_x2 - 16
            if abs(new_x - target_right_x) <= 16:
                new_x = target_right_x

            # Move window immediately in Win32
            hwnd = self.get_root_hwnd()
            SWP_NOSIZE = 0x0001
            SWP_NOACTIVATE = 0x0010
            SWP_NOZORDER = 0x0004
            user32.SetWindowPos(hwnd, 0, new_x, new_y, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOZORDER)
            self.root.geometry(f"+{new_x}+{new_y}")

            # Dynamic real-time update during dragging (throttled to ~60 FPS for clean DWM capture)
            if self.theme_name == "liquid_glass":
                now_t = time.perf_counter()
                if now_t - self._last_drag_glass_ts >= 0.016:
                    self._last_drag_glass_ts = now_t
                    self._update_glass_background(wx=new_x, wy=new_y)

    def _on_mouse_up(self, event):
        if self.is_dragging:
            self.is_dragging = False
            self._cached_work_area = None
            self.config.set("widget_x", self.root.winfo_x())
            self.config.set("widget_y", self.root.winfo_y())
            if self.theme_name == "liquid_glass":
                self._update_glass_background()
                if self._excluded_for_drag:
                    self._excluded_for_drag = False
                    try:
                        hwnd = self.get_root_hwnd()
                        if hwnd:
                            user32.SetWindowDisplayAffinity(hwnd, 0)
                    except Exception:
                        pass

    def _show_context_menu(self, event):
        # Native Windows context menu: 4 items themed to match widget
        show_native_context_menu(
            hwnd=self.get_root_hwnd(),
            x=event.x_root,
            y=event.y_root,
            on_settings=self.on_open_settings,
            on_reset_position=self.reset_position,
            on_exit=self.on_exit_app,
            on_toggle_visibility=self.toggle_visibility,
            is_visible=(not self.is_hidden),
            theme=self.theme_name
        )

    def destroy(self):
        try:
            self.root.destroy()
        except Exception:
            pass
