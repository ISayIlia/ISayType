"""
Synthesized tactile UI micro-interaction sound effects for ISayType,
based on the MIT-licensed Bencho sound library (https://bencho.dev/sounds).
Uses Python + NumPy synthesis, in-memory WAV caching, and winsound.PlaySound
(SND_MEMORY | SND_ASYNC) — zero external audio files, zero latency.
"""
import io
import math
import wave
import winsound
import numpy as np

SAMPLE_RATE = 44100

# Exact declarative note definitions from bencho-sounds/references/sounds.ts
# Boosted cleanly via master_gain so cues are crisp yet unobtrusive on Windows speakers.
BENCHO_SOUNDS = {
    # Recording start — warm, gentle ascending perk
    "perk": [
        {"hz": 330.0, "to": 440.0, "ms": 140, "gain": 0.28, "wave": "sine", "cut": 1200.0, "atk": 18, "glide": 80},
        {"hz": 660.0, "ms": 110, "gain": 0.14, "wave": "sine", "cut": 1800.0, "at": 45, "atk": 10},
    ],
    # Recording stop — soft descending hush
    "hush": [
        {"hz": 330.0, "to": 247.0, "ms": 105, "gain": 0.26, "wave": "sine", "cut": 900.0, "atk": 8},
    ],
    # Layout auto-correct — quiet crisp glint
    "glint": [
        {"hz": 2270.0, "to": 2080.0, "ms": 30, "gain": 0.16, "atk": 1, "glide": 10},
        {"hz": 3370.0, "to": 3100.0, "ms": 26, "gain": 0.12, "atk": 1},
        {"hz": 4200.0, "ms": 18, "gain": 0.12, "noise": "bandpass", "q": 1.2, "atk": 1},
        {"hz": 520.0, "to": 420.0, "ms": 30, "gain": 0.05, "atk": 1},
    ],
    # Clipboard popup appear — airy subtle wisp
    "wisp": [
        {"hz": 660.0, "to": 740.0, "ms": 48, "gain": 0.20, "wave": "sine", "atk": 4},
    ],
    # Clipboard item picked/inserted — tactile plop
    "plop": [
        {"hz": 480.0, "to": 300.0, "glide": 18, "ms": 26, "gain": 0.28, "atk": 1},
        {"hz": 600.0, "to": 900.0, "glide": 40, "ms": 62, "gain": 0.14, "atk": 10},
        {"hz": 960.0, "to": 600.0, "glide": 18, "ms": 20, "gain": 0.10, "atk": 1},
    ],
}

_WAV_CACHE: dict[tuple[str, float, float], bytes] = {}
_PCM_CACHE: dict[tuple[str, float, float], np.ndarray] = {}


def _biquad_filter(x: np.ndarray, mode: str, freq: float, q: float = 0.707) -> np.ndarray:
    """Lightweight 2nd-order RBJ biquad filter (lowpass or bandpass) in pure NumPy/Python."""
    n = len(x)
    if n == 0 or freq <= 0 or freq >= SAMPLE_RATE * 0.49:
        return x
    q = max(0.25, float(q))
    w0 = 2.0 * math.pi * freq / SAMPLE_RATE
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)

    if mode == "bandpass":
        b0 = alpha
        b1 = 0.0
        b2 = -alpha
    else:  # lowpass
        b0 = (1.0 - cos_w0) * 0.5
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) * 0.5

    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha

    b0 /= a0
    b1 /= a0
    b2 /= a0
    a1 /= a0
    a2 /= a0

    y = np.empty(n, dtype=np.float64)
    x1 = x2 = y1 = y2 = 0.0
    for i in range(n):
        x0 = float(x[i])
        y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        y[i] = y0
        x2, x1 = x1, x0
        y2, y1 = y1, y0
    return y


def _render_note(note: dict, pitch: float = 1.0) -> tuple[int, np.ndarray]:
    sr = SAMPLE_RATE
    start_sample = int((note.get("at", 0.0) / 1000.0) * sr)
    dur_ms = float(note.get("ms", 40.0))
    n = max(1, int((dur_ms / 1000.0) * sr))
    t = np.arange(n, dtype=np.float64) / sr

    hz_start = float(note.get("hz", 440.0)) * pitch
    hz_end = float(note.get("to", note.get("hz", 440.0))) * pitch
    glide_ms = float(note.get("glide", dur_ms))
    glide_n = max(1, min(n, int((glide_ms / 1000.0) * sr)))

    if "noise" in note:
        rng = np.random.default_rng(42)
        raw = rng.uniform(-1.0, 1.0, size=n)
        mid_hz = math.sqrt(max(20.0, hz_start) * max(20.0, hz_end))
        sig = _biquad_filter(raw, note["noise"], mid_hz, q=float(note.get("q", 1.0)))
    else:
        if abs(hz_end - hz_start) > 1e-3:
            freqs = np.full(n, hz_end, dtype=np.float64)
            freqs[:glide_n] = np.geomspace(max(20.0, hz_start), max(20.0, hz_end), glide_n)
        else:
            freqs = np.full(n, hz_start, dtype=np.float64)
        phase = 2.0 * math.pi * np.cumsum(freqs) / sr
        wtype = note.get("wave", "sine")
        if wtype == "triangle":
            sig = (2.0 / math.pi) * np.arcsin(np.sin(phase))
        elif wtype == "square":
            sig = np.sign(np.sin(phase))
        else:
            sig = np.sin(phase)

        if "cut" in note and note["cut"]:
            sig = _biquad_filter(sig, "lowpass", float(note["cut"]), q=0.707)

    # Envelope: attack -> exponential decay
    atk_ms = max(0.5, float(note.get("atk", 2.0)))
    atk_n = max(1, min(n - 1, int((atk_ms / 1000.0) * sr)))
    env = np.empty(n, dtype=np.float64)
    if note.get("lin"):
        env[:atk_n] = np.linspace(0.0, 1.0, atk_n, endpoint=False)
    else:
        env[:atk_n] = np.geomspace(0.001, 1.0, atk_n)
    rem = n - atk_n
    if rem > 0:
        env[atk_n:] = np.geomspace(1.0, 0.001, rem)

    # Smooth 2ms tail fade to prevent any click
    fade_n = min(n, int(0.002 * sr))
    if fade_n > 1:
        env[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)

    gain = float(note.get("gain", 0.15))
    return start_sample, sig * env * gain


def _synthesize_pcm(sound_name: str, volume: float = 0.7, pitch: float = 1.0) -> np.ndarray:
    vol = max(0.0, min(1.0, float(volume)))
    pit = max(0.5, min(2.0, float(pitch)))
    key = (sound_name, round(vol, 2), round(pit, 2))
    cached = _PCM_CACHE.get(key)
    if cached is not None:
        return cached

    notes = BENCHO_SOUNDS.get(sound_name)
    if not notes:
        return np.zeros(0, dtype=np.float32)

    rendered = [_render_note(n, pitch=pit) for n in notes]
    total_len = max((start + len(arr) for start, arr in rendered), default=1)
    mix = np.zeros(total_len, dtype=np.float64)
    for start, arr in rendered:
        mix[start:start + len(arr)] += arr

    # Apply user volume with clean headroom limiting (clearly audible on headphones & speakers)
    mix = np.tanh(mix * vol * 2.4).astype(np.float32)
    _PCM_CACHE[key] = mix
    return mix


def synthesize_wav(sound_name: str, volume: float = 0.7, pitch: float = 1.0) -> bytes:
    """Synthesizes and caches a 16-bit mono 44.1 kHz WAV in RAM."""
    vol = max(0.0, min(1.0, float(volume)))
    pit = max(0.5, min(2.0, float(pitch)))
    key = (sound_name, round(vol, 2), round(pit, 2))
    cached = _WAV_CACHE.get(key)
    if cached is not None:
        return cached

    mix = _synthesize_pcm(sound_name, volume=vol, pitch=pit)
    if mix.size == 0:
        return b""
    pcm = np.clip(mix * 32767.0, -32767, 32767).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    wav_bytes = buf.getvalue()
    _WAV_CACHE[key] = wav_bytes
    return wav_bytes


def play_sound(sound_name: str, volume: float = 0.7, pitch: float = 1.0):
    """
    Plays a synthesized Bencho sound asynchronously from RAM.
    Uses sounddevice (PortAudio -> actual Windows default headphones/speakers, unaffected by muted
    System Sounds), with winsound.PlaySound as a fallback.
    """
    if volume <= 0.01:
        return
    try:
        import sounddevice as sd
        pcm = _synthesize_pcm(sound_name, volume=volume, pitch=pitch)
        if pcm.size > 0:
            sd.play(pcm, samplerate=SAMPLE_RATE, blocking=False)
            return
    except Exception:
        pass
    try:
        wav_bytes = synthesize_wav(sound_name, volume=volume, pitch=pitch)
        if wav_bytes:
            winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass


def play_event_sound(config, event_key: str):
    """
    Plays a background event sound respecting `sound_enabled`, per-event toggles, and `sound_volume`.
    Events:
      - 'rec_start'     -> perk
      - 'rec_stop'      -> hush
      - 'layout_fix'    -> glint (extra quiet)
      - 'clip_open'     -> wisp
      - 'clip_pick'     -> plop
    """
    if config is None or not config.get("sound_enabled", True):
        return
    try:
        master_vol = float(config.get("sound_volume", 0.70))
    except (TypeError, ValueError):
        master_vol = 0.70
    if master_vol <= 0.01:
        return

    if event_key == "rec_start":
        if config.get("sound_dictation", True):
            play_sound("perk", volume=master_vol)
    elif event_key == "rec_stop":
        if config.get("sound_dictation", True):
            play_sound("hush", volume=master_vol)
    elif event_key == "layout_fix":
        if config.get("sound_switcher", True):
            play_sound("glint", volume=master_vol * 0.55)
    elif event_key == "clip_open":
        if config.get("sound_clipboard", True):
            play_sound("wisp", volume=master_vol * 0.75)
    elif event_key == "clip_pick":
        if config.get("sound_clipboard", True):
            play_sound("plop", volume=master_vol * 0.85)
