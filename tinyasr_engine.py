"""
TinyASR (TelegramMessenger/TinyASR) native Windows engine wrapper via ctypes.
- Uses compiled tinyasr.dll (Rust core, AVX2/AVX-512 SIMD, zero external runtime deps).
- Auto-detects installed Windows keyboard layouts and downloads only the needed ~30-38 MB packs
  (+ silero_vad.onnx 1.9 MB + tinylid.bin 3.9 MB) from Hugging Face with automatic hf-mirror.com fallback.
- Uses built-in tinylid to auto-detect spoken language among the user's installed languages.
- Supports context biasing from ISayType's custom_vocabulary.
"""
import ctypes
import gzip
import io
import json
import os
import sys
import threading
import time
import urllib.request
import wave
import numpy as np
from app_logger import get_logger

logger = get_logger("tinyasr")

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Language code -> HuggingFace pack filename (without .gz)
LANG_TO_PACK = {
    "en": "en-ru-uk.tzf",
    "ru": "en-ru-uk.tzf",
    "uk": "en-ru-uk.tzf",
    "fr": "fr-de.tzf",
    "de": "fr-de.tzf",
    "es": "en-es-it-pt.tzf",
    "it": "en-es-it-pt.tzf",
    "pt": "en-es-it-pt.tzf",
    "pl": "pl-cs-sk.tzf",
    "cs": "pl-cs-sk.tzf",
    "sk": "pl-cs-sk.tzf",
    "nl": "nl-sv-no-da-is-af.tzf",
    "sv": "nl-sv-no-da-is-af.tzf",
    "no": "nl-sv-no-da-is-af.tzf",
    "da": "nl-sv-no-da-is-af.tzf",
    "is": "nl-sv-no-da-is-af.tzf",
    "af": "nl-sv-no-da-is-af.tzf",
    "bg": "bg-sr-hr-bs-sl-mk.tzf",
    "sr": "bg-sr-hr-bs-sl-mk.tzf",
    "hr": "bg-sr-hr-bs-sl-mk.tzf",
    "bs": "bg-sr-hr-bs-sl-mk.tzf",
    "sl": "bg-sr-hr-bs-sl-mk.tzf",
    "mk": "bg-sr-hr-bs-sl-mk.tzf",
    "tr": "tr-az.tzf",
    "az": "tr-az.tzf",
    "kk": "kk-ky.tzf",
    "ky": "kk-ky.tzf",
    "hu": "hu-fi-et.tzf",
    "fi": "hu-fi-et.tzf",
    "et": "hu-fi-et.tzf",
    "ro": "ro-sq.tzf",
    "sq": "ro-sq.tzf",
    "lt": "lt-lv.tzf",
    "lv": "lt-lv.tzf",
    "ka": "ka-hy.tzf",
    "hy": "ka-hy.tzf",
    "id": "id-ms.tzf",
    "ms": "id-ms.tzf",
    "hi": "hi-mr-ur.tzf",
    "mr": "hi-mr-ur.tzf",
    "ur": "hi-mr-ur.tzf",
    "th": "th-lo.tzf",
    "lo": "th-lo.tzf",
    "tt": "tt-ba.tzf",
    "ba": "tt-ba.tzf",
    "be": "be.tzf",
    "el": "el.tzf",
    "ar": "ar.tzf",
    "he": "he.tzf",
    "fa": "fa.tzf",
    "ja": "ja.tzf",
    "ko": "ko.tzf",
    "zh": "zh.tzf",
    "vi": "vi.tzf",
    "uz": "uz.tzf",
    "mn": "mn.tzf",
    "tg": "tg.tzf",
    "tk": "tk.tzf",
    "am": "am.tzf",
    "bn": "bn.tzf",
    "my": "my.tzf",
}

HF_BASE_URLS = (
    "https://huggingface.co/TelegramMessenger/TinyASR/resolve/main/models",
    "https://hf-mirror.com/TelegramMessenger/TinyASR/resolve/main/models",
)


def find_tinyasr_dll() -> str | None:
    meipass = getattr(sys, "_MEIPASS", "") or ""
    for cand in (
        os.path.join(BASE_DIR, "tinyasr.dll"),
        os.path.join(BASE_DIR, "_internal", "tinyasr.dll"),
        os.path.join(meipass, "tinyasr.dll") if meipass else "",
    ):
        if cand and os.path.isfile(cand):
            return cand
    return None


def is_tinyasr_available() -> bool:
    return find_tinyasr_dll() is not None


def get_tinyasr_models_dir() -> str:
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(local_app, "ISayType", "tinyasr_models")
    os.makedirs(d, exist_ok=True)
    return d


def get_system_preferred_languages() -> list[str]:
    """
    Detects installed Windows keyboard layouts and maps them to supported TinyASR language codes.
    Always ensures at least ['ru', 'en'] or ['en'] as fallback.
    """
    langs = []
    try:
        from layout_switcher import get_installed_layouts
        for _, code, _ in get_installed_layouts():
            c = (code or "").strip().lower()
            if c in LANG_TO_PACK and c not in langs:
                langs.append(c)
    except Exception:
        pass
    if not langs:
        langs = ["ru", "en"]
    elif "en" not in langs:
        langs.append("en")
    return langs


def get_required_packs_for_languages(langs: list[str]) -> list[str]:
    packs = []
    for c in langs:
        p = LANG_TO_PACK.get((c or "").lower())
        if p and p not in packs:
            packs.append(p)
    if not packs:
        packs = ["en-ru-uk.tzf"]
    return packs


def is_tinyasr_downloaded(langs: list[str] | None = None) -> bool:
    if not is_tinyasr_available():
        return False
    d = get_tinyasr_models_dir()
    if not os.path.isfile(os.path.join(d, "silero_vad.onnx")):
        return False
    if not os.path.isfile(os.path.join(d, "tinylid.bin")):
        return False
    target_langs = langs or get_system_preferred_languages()
    for pack in get_required_packs_for_languages(target_langs):
        if not os.path.isfile(os.path.join(d, pack)):
            return False
    return True


def _download_and_gunzip(filename_no_gz: str, dest_dir: str) -> str:
    """
    Ensures `dest_dir/filename_no_gz` exists by downloading `<filename_no_gz>.gz`
    from Hugging Face (with automatic hf-mirror.com fallback on 429/network error).
    Also reuses local dev `_tinyasr_build/models/` cache if present.
    """
    out_path = os.path.join(dest_dir, filename_no_gz)
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 1024:
        return out_path

    gz_name = filename_no_gz + ".gz"
    tmp_path = out_path + ".part"

    # Check if already present in local dev build folder (instant offline copy during local tests)
    dev_gz = os.path.join(BASE_DIR, "_tinyasr_build", "models", gz_name)
    if os.path.isfile(dev_gz):
        logger.info("Extracting local TinyASR file %s...", gz_name)
        with gzip.open(dev_gz, "rb") as f_in, open(tmp_path, "wb") as f_out:
            while True:
                chunk = f_in.read(256 * 1024)
                if not chunk:
                    break
                f_out.write(chunk)
        os.replace(tmp_path, out_path)
        return out_path

    last_err = None
    for base_url in HF_BASE_URLS:
        url = f"{base_url}/{gz_name}"
        try:
            logger.info("Downloading TinyASR file: %s", url)
            req = urllib.request.Request(url, headers={"User-Agent": "ISayType/2.1"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                gz_bytes = resp.read()
            raw = gzip.decompress(gz_bytes)
            with open(tmp_path, "wb") as f_out:
                f_out.write(raw)
            os.replace(tmp_path, out_path)
            logger.info("Saved TinyASR file %s (%.1f MB)", filename_no_gz, len(raw) / (1024 * 1024))
            return out_path
        except Exception as e:
            last_err = e
            logger.warning("Download from %s failed: %s", url, e)
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass

    raise RuntimeError(f"Failed to download TinyASR file {gz_name}: {last_err}")


def download_tinyasr_for_system(langs: list[str] | None = None, status_callback=None) -> tuple[bool, str]:
    try:
        d = get_tinyasr_models_dir()
        target_langs = langs or get_system_preferred_languages()
        packs = get_required_packs_for_languages(target_langs)
        files = ["silero_vad.onnx", "tinylid.bin"] + packs
        for i, fname in enumerate(files, 1):
            if status_callback:
                status_callback(f"TinyASR ({i}/{len(files)}): {fname}")
            _download_and_gunzip(fname, d)
        return True, d
    except Exception as e:
        logger.exception("TinyASR download failed: %s", e)
        return False, str(e)


class TinyASREngine:
    """
    Thread-safe wrapper around tinyasr.dll supporting multiple loaded packs + tinylid auto-language detection.
    """
    def __init__(self):
        self._lib = None
        self._lock = threading.Lock()
        self._models_by_pack = {}  # pack_name -> c_void_p
        self._lang_to_model = {}   # lang_code -> (pack_name, c_void_p)
        self._lid = None
        self._loaded_langs = []
        self._threads = min(4, max(2, (os.cpu_count() or 4) // 2))

    def _init_dll(self):
        if self._lib is not None:
            return
        dll_path = find_tinyasr_dll()
        if not dll_path:
            raise FileNotFoundError("tinyasr.dll not found")
        lib = ctypes.CDLL(dll_path)

        lib.tinyasr_version.argtypes = []
        lib.tinyasr_version.restype = ctypes.c_uint32

        lib.tinyasr_load_file.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
        lib.tinyasr_load_file.restype = ctypes.c_void_p

        lib.tinyasr_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_free.restype = None

        lib.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
        lib.tinyasr_lang_count.restype = ctypes.c_uint32

        lib.tinyasr_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_lang.restype = ctypes.c_char_p

        lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_set_threads.restype = None

        lib.tinyasr_file_new.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
        lib.tinyasr_file_new.restype = ctypes.c_void_p

        lib.tinyasr_file_set_context.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_float]
        lib.tinyasr_file_set_context.restype = None

        lib.tinyasr_file_push.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t]
        lib.tinyasr_file_push.restype = None

        lib.tinyasr_file_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_finish.restype = None

        lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_next.restype = ctypes.c_char_p

        lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_free.restype = None

        # Live streaming session C API
        lib.tinyasr_session_new.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t
        ]
        lib.tinyasr_session_new.restype = ctypes.c_void_p

        lib.tinyasr_session_set_context.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_float
        ]
        lib.tinyasr_session_set_context.restype = None

        lib.tinyasr_session_push.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t]
        lib.tinyasr_session_push.restype = ctypes.c_char_p

        lib.tinyasr_session_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_finish.restype = ctypes.c_char_p

        lib.tinyasr_session_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_free.restype = None

        # tinylid C API
        lib.tinylid_load.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.tinylid_load.restype = ctypes.c_void_p

        lib.tinylid_free.argtypes = [ctypes.c_void_p]
        lib.tinylid_free.restype = None

        lib.tinylid_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinylid_set_threads.restype = None

        lib.tinylid_set_vad.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        lib.tinylid_set_vad.restype = ctypes.c_int32

        lib.tinylid_detect.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_float), ctypes.c_size_t,
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_float)
        ]
        lib.tinylid_detect.restype = ctypes.c_int32

        self._lib = lib
        logger.info("Loaded tinyasr.dll (API v%d)", lib.tinyasr_version())

    def load_for_languages(self, langs: list[str] | None = None, status_callback=None) -> list[str]:
        with self._lock:
            self._init_dll()
            target_langs = langs or get_system_preferred_languages()
            packs = get_required_packs_for_languages(target_langs)
            d = get_tinyasr_models_dir()

            vad_path = _download_and_gunzip("silero_vad.onnx", d)
            lid_path = _download_and_gunzip("tinylid.bin", d)

            # Load tinylid once
            if self._lid is None:
                with open(lid_path, "rb") as f:
                    lid_bytes = f.read()
                with open(vad_path, "rb") as f:
                    vad_bytes = f.read()
                lid_ptr = self._lib.tinylid_load(lid_bytes, len(lid_bytes))
                if lid_ptr:
                    self._lib.tinylid_set_threads(lid_ptr, self._threads)
                    self._lib.tinylid_set_vad(lid_ptr, vad_bytes, len(vad_bytes))
                    self._lid = lid_ptr
                    logger.info("Loaded tinylid (threads=%d)", self._threads)

            # Load required packs
            err_buf = ctypes.create_string_buffer(512)
            for pack in packs:
                if pack in self._models_by_pack:
                    continue
                if status_callback:
                    status_callback(f"TinyASR: {pack}")
                pack_path = _download_and_gunzip(pack, d)
                m_ptr = self._lib.tinyasr_load_file(
                    pack_path.encode("utf-8"),
                    vad_path.encode("utf-8"),
                    err_buf,
                    len(err_buf),
                )
                if not m_ptr:
                    raise RuntimeError(f"tinyasr_load_file({pack}) failed: {err_buf.value.decode('utf-8', 'ignore')}")
                self._lib.tinyasr_set_threads(m_ptr, self._threads)
                self._models_by_pack[pack] = m_ptr

                cnt = self._lib.tinyasr_lang_count(m_ptr)
                pack_langs = []
                for i in range(cnt):
                    lc = self._lib.tinyasr_lang(m_ptr, i).decode("utf-8", "ignore").lower()
                    if lc:
                        pack_langs.append(lc)
                        if lc not in self._lang_to_model:
                            self._lang_to_model[lc] = (pack, m_ptr)
                logger.info("Loaded TinyASR pack '%s' (langs=%s, threads=%d)", pack, pack_langs, self._threads)

            self._loaded_langs = [l for l in target_langs if l in self._lang_to_model]
            if not self._loaded_langs:
                self._loaded_langs = list(self._lang_to_model.keys())[:2]
            return list(self._loaded_langs)

    def _ensure_language_loaded(self, lang: str):
        lc = (lang or "").strip().lower()
        if lc in self._lang_to_model:
            return lc
        if lc in LANG_TO_PACK:
            self.load_for_languages(list(set(self._loaded_langs + [lc])))
            if lc in self._lang_to_model:
                return lc
        return self._loaded_langs[0] if self._loaded_langs else None

    def transcribe_wav_bytes(self, wav_bytes: bytes, language: str = "auto", custom_vocabulary: str = "") -> tuple[str, str]:
        """
        Transcribes 16kHz mono PCM WAV bytes. Returns (text, detected_lang).
        """
        if not wav_bytes:
            return "", ""

        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

        if pcm.size < 800:  # < 50ms
            return "", ""

        pcm = np.ascontiguousarray(pcm, dtype=np.float32)
        pcm_ptr = pcm.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        n_samples = int(pcm.size)

        with self._lock:
            if not self._lang_to_model:
                self.load_for_languages()

            req_lang = (language or "auto").strip().lower()
            chosen_lang = None

            if req_lang != "auto":
                chosen_lang = self._ensure_language_loaded(req_lang)
            else:
                # Auto-detect spoken language among user's installed keyboard languages using tinylid
                candidates = self._loaded_langs or list(self._lang_to_model.keys())
                if len(candidates) == 1:
                    chosen_lang = candidates[0]
                elif self._lid is not None and candidates:
                    cand_str = ",".join(candidates).encode("utf-8")
                    lang_out = ctypes.create_string_buffer(32)
                    prob = ctypes.c_float(0.0)
                    rc = self._lib.tinylid_detect(
                        self._lid, pcm_ptr, n_samples, cand_str, lang_out, len(lang_out), ctypes.byref(prob)
                    )
                    if rc == 1:
                        det = lang_out.value.decode("utf-8", "ignore").strip().lower()
                        if det in self._lang_to_model:
                            chosen_lang = det
                            logger.debug("tinylid detected '%s' (p=%.2f) from [%s]", det, prob.value, ",".join(candidates))
                if not chosen_lang:
                    chosen_lang = candidates[0] if candidates else None

            if not chosen_lang or chosen_lang not in self._lang_to_model:
                return "", ""

            _, m_ptr = self._lang_to_model[chosen_lang]
            err_buf = ctypes.create_string_buffer(512)
            f_ptr = self._lib.tinyasr_file_new(
                m_ptr, chosen_lang.encode("utf-8"), 4, err_buf, len(err_buf)
            )
            if not f_ptr:
                logger.error("tinyasr_file_new(%s) failed: %s", chosen_lang, err_buf.value.decode("utf-8", "ignore"))
                return "", chosen_lang

            try:
                if custom_vocabulary and custom_vocabulary.strip():
                    self._lib.tinyasr_file_set_context(
                        f_ptr, custom_vocabulary.strip().encode("utf-8"), None, None, ctypes.c_float(1.5)
                    )

                self._lib.tinyasr_file_push(f_ptr, pcm_ptr, n_samples)
                self._lib.tinyasr_file_finish(f_ptr)

                words = []
                while True:
                    res_c = self._lib.tinyasr_file_next(f_ptr)
                    if not res_c:
                        break
                    chunk_json = res_c.decode("utf-8", "ignore")
                    try:
                        items = json.loads(chunk_json)
                        for it in items:
                            w = (it.get("text") or "").strip()
                            if w:
                                words.append(w)
                    except Exception:
                        pass

                text = " ".join(words).strip()
                return text, chosen_lang
            finally:
                self._lib.tinyasr_file_free(f_ptr)

    def create_streaming_session(self, language: str = "auto", custom_vocabulary: str = ""):
        """Creates a real-time streaming session (words appear as you speak)."""
        return TinyASRStreamingSession(self, language=language, custom_vocabulary=custom_vocabulary)

    def close(self):
        with self._lock:
            if self._lib:
                for m_ptr in self._models_by_pack.values():
                    try:
                        self._lib.tinyasr_free(m_ptr)
                    except Exception:
                        pass
                if self._lid:
                    try:
                        self._lib.tinylid_free(self._lid)
                    except Exception:
                        pass
            self._models_by_pack.clear()
            self._lang_to_model.clear()
            self._lid = None


class TinyASRStreamingSession:
    """
    Real-time streaming session over tinyasr_session_*:
    - Starts immediately when language is fixed, or detects language via tinylid
      after ~0.75s of speech when language == 'auto'.
    - Emits incrementally updated full text on every push() and final text on finish().
    """
    def __init__(self, engine: TinyASREngine, language: str = "auto", custom_vocabulary: str = ""):
        self.engine = engine
        self.req_lang = (language or "auto").strip().lower()
        self.custom_vocabulary = (custom_vocabulary or "").strip()
        self._sess = None
        self.detected_lang = ""
        self._pre_buf = []
        self._pre_samples = 0
        self._pre_speech_samples = 0
        self._committed_words = []
        self._partial_words = []
        self._closed = False

        if self.req_lang != "auto":
            self._open_session(self.req_lang)

    def _open_session(self, lang_code: str):
        with self.engine._lock:
            if not self.engine._lang_to_model:
                self.engine.load_for_languages()
            chosen = self.engine._ensure_language_loaded(lang_code)
            if not chosen or chosen not in self.engine._lang_to_model:
                return False
            _, m_ptr = self.engine._lang_to_model[chosen]
            err_buf = ctypes.create_string_buffer(512)
            s_ptr = self.engine._lib.tinyasr_session_new(
                m_ptr, chosen.encode("utf-8"), None, 4, 0, err_buf, len(err_buf)
            )
            if not s_ptr:
                logger.error("tinyasr_session_new(%s) failed: %s", chosen, err_buf.value.decode("utf-8", "ignore"))
                return False
            if self.custom_vocabulary:
                self.engine._lib.tinyasr_session_set_context(
                    s_ptr, self.custom_vocabulary.encode("utf-8"), None, None, ctypes.c_float(1.5)
                )
            self._sess = s_ptr
            self.detected_lang = chosen
            return True

    def _detect_and_open_auto(self, force: bool = False):
        if self._sess is not None:
            return True
        if not self._pre_buf:
            return False
        # Wait for ~0.75s of speech (or 1.2s total) before running tinylid, unless forced on finish()
        if not force and self._pre_speech_samples < 12000 and self._pre_samples < 19200:
            return False

        pcm_all = np.ascontiguousarray(np.concatenate(self._pre_buf, axis=0), dtype=np.float32)
        self._pre_buf.clear()
        self._pre_samples = 0
        self._pre_speech_samples = 0

        chosen = None
        with self.engine._lock:
            if not self.engine._lang_to_model:
                self.engine.load_for_languages()
            candidates = self.engine._loaded_langs or list(self.engine._lang_to_model.keys())
            if len(candidates) == 1:
                chosen = candidates[0]
            elif self.engine._lid is not None and candidates and pcm_all.size >= 1600:
                cand_str = ",".join(candidates).encode("utf-8")
                lang_out = ctypes.create_string_buffer(32)
                prob = ctypes.c_float(0.0)
                pcm_ptr = pcm_all.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
                rc = self.engine._lib.tinylid_detect(
                    self.engine._lid, pcm_ptr, int(pcm_all.size), cand_str, lang_out, len(lang_out), ctypes.byref(prob)
                )
                if rc == 1:
                    det = lang_out.value.decode("utf-8", "ignore").strip().lower()
                    if det in self.engine._lang_to_model:
                        chosen = det
                        logger.debug("Live tinylid detected '%s' (p=%.2f)", det, prob.value)
            if not chosen and candidates:
                chosen = candidates[0]

        if not chosen or not self._open_session(chosen):
            return False

        # Feed buffered initial audio immediately into the newly opened session
        self._push_pcm_to_session(pcm_all)
        return True

    def _consume_events_json(self, res_c):
        if not res_c:
            return
        raw = res_c.decode("utf-8", "ignore")
        if not raw:
            return
        try:
            events = json.loads(raw)
        except Exception:
            return
        for ev in events:
            et = ev.get("type")
            if et == "commit":
                for w in ev.get("words") or []:
                    t = (w.get("text") or "").strip()
                    if t:
                        self._committed_words.append(t)
                self._partial_words = []
            elif et == "replace":
                self._committed_words = [
                    (w.get("text") or "").strip()
                    for w in (ev.get("words") or [])
                    if (w.get("text") or "").strip()
                ]
                self._partial_words = []
            elif et == "partial":
                pw = []
                for w in (ev.get("open") or []) + (ev.get("tail") or []):
                    t = (w.get("text") or "").strip()
                    if t.endswith("..."):
                        t = t[:-3].strip()
                    if t:
                        pw.append(t)
                self._partial_words = pw

    def _push_pcm_to_session(self, pcm: np.ndarray):
        if self._sess is None or pcm.size == 0:
            return
        pcm_c = np.ascontiguousarray(pcm, dtype=np.float32)
        ptr = pcm_c.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        with self.engine._lock:
            res_c = self.engine._lib.tinyasr_session_push(self._sess, ptr, int(pcm_c.size))
        self._consume_events_json(res_c)

    def get_current_text(self) -> str:
        parts = self._committed_words + self._partial_words
        return " ".join(parts).strip()

    def push(self, pcm16k: np.ndarray) -> str:
        if self._closed or pcm16k is None or pcm16k.size == 0:
            return self.get_current_text()
        # Gentle per-chunk gain clamp (preserve natural dynamics for VAD)
        chunk = np.clip(pcm16k.astype(np.float32, copy=False), -1.0, 1.0)
        if self._sess is None:
            self._pre_buf.append(chunk)
            self._pre_samples += int(chunk.size)
            rms = float(np.sqrt(np.mean(np.square(chunk))))
            if rms > 0.008:
                self._pre_speech_samples += int(chunk.size)
            self._detect_and_open_auto(force=False)
            return self.get_current_text()

        self._push_pcm_to_session(chunk)
        return self.get_current_text()

    def finish(self) -> str:
        if self._closed:
            return self.get_current_text()
        self._closed = True
        try:
            if self._sess is None:
                self._detect_and_open_auto(force=True)
            if self._sess is not None:
                with self.engine._lock:
                    res_c = self.engine._lib.tinyasr_session_finish(self._sess)
                self._consume_events_json(res_c)
                self._partial_words = []
        finally:
            if self._sess is not None:
                try:
                    with self.engine._lock:
                        self.engine._lib.tinyasr_session_free(self._sess)
                except Exception:
                    pass
                self._sess = None
        return " ".join(self._committed_words).strip()
