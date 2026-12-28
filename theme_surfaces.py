import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def hex_to_rgb(hex_str: str):
    if not hex_str:
        return (214, 218, 226)
    s = str(hex_str).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return (214, 218, 226)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (214, 218, 226)


def generate_brushed_metal_image(
    width: int,
    height: int,
    base_hex: str,
    is_silver: bool = False,
    diagonal_sheen: bool = True,
    grain_strength: float = 5.5,
    draw_bottom_chamfer: bool = False,
) -> Image.Image:
    """
    Generates a refined, studio-grade brushed metal surface (Brushed Silver / Anodized Gold / Titanium):
    - 5-point specular vertical metallic gradient
    - Anisotropic horizontal brushed aluminum/metal micro-grain (subtle, crisp, non-noisy)
    - Optional soft diagonal specular sheen (~28 deg)
    - Crisp 1px top specular highlight (no harsh dark stripe at bottom of pill)
    """
    w = max(2, int(width))
    h = max(2, int(height))
    br, bg, bb = hex_to_rgb(base_hex)

    if is_silver:
        # Refined platinum / brushed MacBook silver profile (smooth bottom, no dark band)
        pts = [
            (0.00, (min(255, br + 34), min(255, bg + 36), min(255, bb + 40))),
            (0.20, (min(255, br + 44), min(255, bg + 46), min(255, bb + 50))),
            (0.52, (br, bg, bb)),
            (0.84, (int(br * 0.90), int(bg * 0.91), int(bb * 0.93))),
            (1.00, (int(br * 0.85), int(bg * 0.86), int(bb * 0.88))),
        ]
    else:
        # Polished gold / brass / titanium ingot profile (smooth bottom, no harsh dark stripe)
        pts = [
            (0.00, (min(255, br + 52), min(255, bg + 52), min(255, bb + 48))),
            (0.18, (min(255, br + 68), min(255, bg + 66), min(255, bb + 58))),
            (0.50, (br, bg, bb)),
            (0.84, (int(br * 0.84), int(bg * 0.84), int(bb * 0.82))),
            (1.00, (int(br * 0.78), int(bg * 0.78), int(bb * 0.76))),
        ]

    # Build smooth vertical gradient
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
    grad = np.zeros((h, 3), dtype=np.float32)
    for i in range(len(pts) - 1):
        t0, c0 = pts[i]
        t1, c1 = pts[i + 1]
        mask = (ys >= t0) & (ys <= t1 if i == len(pts) - 2 else ys < t1)
        if np.any(mask):
            f = (ys[mask] - t0) / max(1e-5, (t1 - t0))
            for ch in range(3):
                grad[mask, ch] = c0[ch] + (c1[ch] - c0[ch]) * f

    img = np.tile(grad[:, None, :], (1, w, 1))

    # Subtle anisotropic horizontal brushed-metal micro-grain
    rng = np.random.default_rng(42)
    row_streaks = rng.normal(0.0, grain_strength * 0.62, size=(h, 1)).astype(np.float32)
    fine_noise = rng.normal(0.0, grain_strength * 0.45, size=(h, max(4, w // 6))).astype(np.float32)
    # Stretch fine noise horizontally so grain looks authentically brushed along X
    x_src = np.linspace(0.0, 1.0, fine_noise.shape[1], dtype=np.float32)
    x_dst = np.linspace(0.0, 1.0, w, dtype=np.float32)
    brushed = np.empty((h, w), dtype=np.float32)
    for row in range(h):
        brushed[row] = np.interp(x_dst, x_src, fine_noise[row]) + row_streaks[row, 0]
    img += brushed[:, :, None]

    # Soft diagonal specular sheen band
    if diagonal_sheen:
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        u = (xx / max(1.0, float(w))) * 0.85 + (yy / max(1.0, float(h))) * 0.35
        sheen1 = np.exp(-((u - 0.34) ** 2) / 0.018) * (24.0 if is_silver else 30.0)
        sheen2 = np.exp(-((u - 0.78) ** 2) / 0.025) * (12.0 if is_silver else 16.0)
        img += (sheen1 + sheen2)[:, :, None]

    arr = np.clip(img, 0, 255).astype(np.uint8)
    pil_img = Image.fromarray(arr, mode="RGB").convert("RGBA")

    # Crisp 1px top specular bevel (bottom chamfer only if explicitly requested for flat bars)
    d = ImageDraw.Draw(pil_img)
    hl = (min(255, br + 78), min(255, bg + 78), min(255, bb + 82), 205)
    d.line([(0, 0), (w - 1, 0)], fill=hl, width=1)
    if draw_bottom_chamfer:
        sh = (int(br * 0.62), int(bg * 0.62), int(bb * 0.64), 180)
        d.line([(0, h - 1), (w - 1, h - 1)], fill=sh, width=1)
    return pil_img


def generate_vista_aero_glass_image(
    width: int,
    height: int,
    tint_hex: str = "#FFFFFF",
    accent_hex: str = "#8CC8FF",
    is_header: bool = True,
) -> Image.Image:
    """
    Generates a smooth, zero-lag Windows Vista Aero / Liquid Glass frame & titlebar surface:
    - Deep smoked glass vertical gradient with crisp top half glossy reflection (classic Aero horizon)
    - Subtle diagonal crystalline light streaks across the glass
    - Delicate Fresnel top specular rim & inner glass bevel
    """
    w = max(4, int(width))
    h = max(4, int(height))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    yn = yy / max(1.0, float(h - 1))
    xn = xx / max(1.0, float(w - 1))

    # Deep smoked glass base (rich dark slate-blue, harmonious with opaque #121822 interior)
    r = 20.0 + (1.0 - yn) * 16.0
    g = 29.0 + (1.0 - yn) * 24.0
    b = 42.0 + (1.0 - yn) * 34.0

    # Classic Vista Aero upper glossy glass reflection band (top 48% of header)
    if is_header:
        gloss = np.clip((0.48 - yn) / 0.48, 0.0, 1.0) ** 0.75 * 22.0
        r += gloss
        g += gloss * 1.08
        b += gloss * 1.18

    # Subtle diagonal crystalline glass light streaks
    u = xn * 0.88 + yn * 0.32
    streak1 = np.exp(-((u - 0.24) ** 2) / 0.009) * 26.0
    streak2 = np.exp(-((u - 0.58) ** 2) / 0.022) * 14.0
    streak3 = np.exp(-((u - 0.86) ** 2) / 0.012) * 18.0
    sheen = streak1 + streak2 + streak3
    r += sheen * 0.92
    g += sheen * 1.00
    b += sheen * 1.12

    # Gentle user tint blend (if user chose a colored glass tint)
    tr, tg, tb = hex_to_rgb(tint_hex)
    is_white = (tr >= 245 and tg >= 245 and tb >= 245)
    if not is_white:
        r = r * 0.72 + tr * 0.28
        g = g * 0.72 + tg * 0.28
        b = b * 0.72 + tb * 0.28

    rgb = np.stack([r, g, b], axis=-1).clip(0, 255).astype(np.uint8)
    glass = Image.fromarray(rgb, mode="RGB").convert("RGBA")

    # Crisp 1px Fresnel specular rim & glass border
    ar, ag, ab = hex_to_rgb(accent_hex)
    rim_top = (min(255, ar + 80), min(255, ag + 80), min(255, ab + 85), 195)
    rim_edge = (min(255, ar + 40), min(255, ag + 50), min(255, ab + 65), 115)
    d = ImageDraw.Draw(glass)
    d.line([(0, 0), (w - 1, 0)], fill=rim_top, width=1)
    if is_header:
        d.line([(0, h - 1), (w - 1, h - 1)], fill=rim_edge, width=1)
    else:
        d.rectangle([0, 0, w - 1, h - 1], outline=rim_edge, width=1)
    return glass


def generate_glass_header_image(
    width: int,
    height: int,
    bg_capture: Image.Image = None,
    tint_hex: str = "#FFFFFF",
    accent_hex: str = "#8CC8FF",
) -> Image.Image:
    """
    Generates an optical liquid-glass titlebar surface inspired by bilalgursen/liquid-glass:
    - Live desktop/window refraction with subtle RGB chromatic dispersion along top/bottom bevel
    - Smooth Gaussian frosted blur
    - Subtle Fresnel top-left specular rim highlight
    """
    w = max(4, int(width))
    h = max(4, int(height))

    if bg_capture is not None:
        base = bg_capture.resize((w, h), Image.Resampling.BILINEAR).convert("RGB")
        arr = np.array(base, dtype=np.float32)
        # Optical edge lens displacement along top/bottom glass bevel
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        edge_y = np.abs((yy / max(1.0, h - 1.0)) * 2.0 - 1.0)  # 0 center -> 1 edge
        bend = (edge_y ** 2) * 3.0

        def _sample(ch, scale):
            sy = np.clip(yy + bend * scale * np.sign(yy - h * 0.5), 0, h - 1).astype(int)
            sx = np.clip(xx, 0, w - 1).astype(int)
            return arr[sy, sx, ch]

        refr = np.stack([_sample(0, 1.18), _sample(1, 1.0), _sample(2, 0.82)], axis=-1).clip(0, 255).astype(np.uint8)
        glass = Image.fromarray(refr, mode="RGB").filter(ImageFilter.GaussianBlur(radius=10)).convert("RGBA")
        # Darken slightly for crisp white title text readability
        veil = Image.new("RGBA", (w, h), (16, 24, 36, 145))
        glass.alpha_composite(veil)
    else:
        # Elegant frosted smoked-glass gradient fallback
        yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        r = (26 + (1 - yy) * 18).astype(np.uint8)
        g = (35 + (1 - yy) * 24).astype(np.uint8)
        b = (48 + (1 - yy) * 32).astype(np.uint8)
        rgb = np.stack([np.tile(r, (1, w)), np.tile(g, (1, w)), np.tile(b, (1, w))], axis=-1)
        glass = Image.fromarray(rgb, mode="RGB").convert("RGBA")

    # Apply subtle tint & Fresnel top highlight
    tr, tg, tb = hex_to_rgb(tint_hex)
    ar, ag, ab = hex_to_rgb(accent_hex)
    overlay = np.zeros((h, w, 4), dtype=np.uint8)
    overlay[:, :, 0] = tr
    overlay[:, :, 1] = tg
    overlay[:, :, 2] = tb
    alphas = np.linspace(38, 10, h, dtype=np.float32)
    overlay[:, :, 3] = alphas[:, None].astype(np.uint8)
    glass.alpha_composite(Image.fromarray(overlay, mode="RGBA"))

    # Crisp 1px Fresnel specular top rim & delicate bottom glass divider
    d = ImageDraw.Draw(glass)
    d.line([(0, 0), (w - 1, 0)], fill=(min(255, ar + 60), min(255, ag + 60), min(255, ab + 60), 185), width=1)
    d.line([(0, h - 1), (w - 1, h - 1)], fill=(ar, ag, ab, 70), width=1)
    return glass
