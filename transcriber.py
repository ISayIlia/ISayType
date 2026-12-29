import os
import sys
import time
import threading
import ctypes
import tempfile
import wave
import numpy as np
from faster_whisper import WhisperModel
from app_logger import get_logger

logger = get_logger("transcriber")

# Determine base directory of the current application
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Global model instance and active device info
_model_instance = None
_active_device_info = ""
_current_device_preference = None
_current_model_name = None
_last_cuda_error = ""
_dll_dir_handles = []  # Keep references so Windows does not garbage-collect added DLL dirs
_model_load_lock = threading.Lock()  # Prevents concurrent downloads/loads from freezing the app

WHISPER_MODELS = ("small", "medium", "large-v3-turbo")


def is_tinyasr_supported() -> bool:
    try:
        from tinyasr_engine import is_tinyasr_available
        return is_tinyasr_available()
    except Exception:
        return False


def get_available_models() -> tuple[str, ...]:
    if is_tinyasr_supported():
        return ("tinyasr", "small", "medium", "large-v3-turbo")
    return WHISPER_MODELS


def _get_system_ram_gb() -> float:
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return st.ullTotalPhys / (1024 ** 3)
    except Exception:
        pass
    return 8.0


_has_nvidia_gpu_cache = None


def has_nvidia_cuda_gpu() -> bool:
    """Returns True iff ctranslate2 detects at least one NVIDIA CUDA GPU on this PC."""
    global _has_nvidia_gpu_cache
    if _has_nvidia_gpu_cache is not None:
        return _has_nvidia_gpu_cache
    try:
        import ctranslate2
        _has_nvidia_gpu_cache = bool(ctranslate2.get_cuda_device_count() > 0)
    except Exception:
        _has_nvidia_gpu_cache = False
    return _has_nvidia_gpu_cache


def recommend_whisper_model() -> str:
    """
    Auto-selects the optimal speech model:
    - Default for all PCs when TinyASR is bundled -> 'tinyasr' (live real-time streaming, ~35 MB, fast on any CPU)
    - Fallback when TinyASR is absent -> 'large-v3-turbo' on NVIDIA CUDA, 'medium' on >=16T CPU, else 'small'
    """
    if is_tinyasr_supported():
        return "tinyasr"
    if has_nvidia_cuda_gpu():
        return "large-v3-turbo"
    cores = os.cpu_count() or 4
    ram_gb = _get_system_ram_gb()
    if cores >= 16 and ram_gb >= 24.0:
        return "medium"
    return "small"


def recommend_whisper_only_model() -> str:
    """Returns which Whisper model fits this PC best (for tooltip/hint when user wants Whisper)."""
    if has_nvidia_cuda_gpu():
        return "large-v3-turbo"
    cores = os.cpu_count() or 4
    ram_gb = _get_system_ram_gb()
    if cores >= 16 and ram_gb >= 24.0:
        return "medium"
    return "small"


def resolve_model_name(model_pref: str) -> str:
    m = (model_pref or "auto").strip().lower()
    avail = get_available_models()
    if m == "auto" or m not in avail:
        return recommend_whisper_model()
    return m


def get_models_dir() -> str:
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(local_app, "ISayType", "models")
    os.makedirs(d, exist_ok=True)
    return d


def is_model_downloaded(model_name: str) -> bool:
    """Checks if the selected AI speech model is already cached locally."""
    m = (model_name or "small").strip().lower()
    if m == "tinyasr":
        try:
            from tinyasr_engine import is_tinyasr_downloaded
            return is_tinyasr_downloaded()
        except Exception:
            return False
    if m == "small":
        for cand in (
            os.path.join(BASE_DIR, "model"),
            os.path.join(BASE_DIR, "_internal", "model"),
            getattr(sys, "_MEIPASS", "") and os.path.join(getattr(sys, "_MEIPASS", ""), "model"),
        ):
            if cand and os.path.exists(os.path.join(cand, "model.bin")):
                return True

    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    for root in (
        os.path.join(local_app, "ISayType", "models"),
        os.path.join(local_app, "WalkType", "models"),
        os.path.join(local_app, "WhisperDictation", "models"),
    ):
        if not os.path.isdir(root):
            continue
        if os.path.isfile(os.path.join(root, m, "model.bin")):
            return True
        for entry in os.listdir(root):
            if m in entry.lower() and os.path.isdir(os.path.join(root, entry)):
                snaps = os.path.join(root, entry, "snapshots")
                if os.path.isdir(snaps) and os.listdir(snaps):
                    return True
    return False


def _download_with_mirror_fallback(model_name: str, cache_dir: str):
    """Downloads a faster-whisper model from Hugging Face, falling back to hf-mirror.com on 429/network errors."""
    from faster_whisper.utils import download_model
    try:
        return download_model(model_name, cache_dir=cache_dir)
    except Exception as first_err:
        err_str = str(first_err)
        if any(tok in err_str.lower() for tok in ("429", "too many requests", "timeout", "connection", "localentrynotfound")):
            logger.warning("Primary Hugging Face download failed (%s); retrying via hf-mirror.com...", err_str[:120])
            prev_ep = os.environ.get("HF_ENDPOINT")
            try:
                os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                return download_model(model_name, cache_dir=cache_dir)
            finally:
                if prev_ep is None:
                    os.environ.pop("HF_ENDPOINT", None)
                else:
                    os.environ["HF_ENDPOINT"] = prev_ep
        raise


def download_whisper_model(model_name: str, status_callback=None) -> tuple[bool, str]:
    """Downloads the requested official Whisper or TinyASR model into %LOCALAPPDATA%\ISayType."""
    m = resolve_model_name(model_name)
    if m == "tinyasr":
        with _model_load_lock:
            from tinyasr_engine import download_tinyasr_for_system
            return download_tinyasr_for_system(status_callback=status_callback)
    models_dir = get_models_dir()
    with _model_load_lock:
        try:
            if status_callback:
                status_callback(f"Downloading {m}...")
            out_path = _download_with_mirror_fallback(m, cache_dir=models_dir)
            logger.info("Downloaded Whisper model '%s' to %s", m, out_path)
            return True, str(out_path)
        except Exception as e:
            logger.exception("Failed to download Whisper model '%s': %s", m, e)
            return False, str(e)


def get_active_device_info() -> str:
    if not _active_device_info:
        from i18n import tr
        return tr("status_not_loaded")
    return _active_device_info


def get_last_cuda_error() -> str:
    return _last_cuda_error


def setup_cuda_dll_paths():
    """Ensures CUDA / cuBLAS / cuDNN DLLs are found by Windows and ctranslate2 (both dev and frozen)."""
    meipass = getattr(sys, "_MEIPASS", "") or ""
    internal_dir = os.path.join(BASE_DIR, "_internal")
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")

    candidate_dirs = [
        os.path.join(local_app, "ISayType", "cuda_libs"),
        os.path.join(local_app, "WalkType", "cuda_libs"),
        BASE_DIR,
        internal_dir,
        os.path.join(internal_dir, "ctranslate2"),
        meipass,
        os.path.join(meipass, "ctranslate2") if meipass else "",
    ]

    # Check bundled frozen nvidia/*/bin directories
    for root_dir in (BASE_DIR, internal_dir, meipass):
        if root_dir:
            nv_base = os.path.join(root_dir, "nvidia")
            if os.path.isdir(nv_base):
                for sub in os.listdir(nv_base):
                    candidate_dirs.append(os.path.join(nv_base, sub, "bin"))

    # Check site-packages/nvidia/*/bin (dev environment)
    try:
        import site
        sp_dirs = site.getsitepackages() if hasattr(site, "getsitepackages") else []
        for sp in sp_dirs:
            nv_base = os.path.join(sp, "nvidia")
            if os.path.isdir(nv_base):
                for sub in os.listdir(nv_base):
                    candidate_dirs.append(os.path.join(nv_base, sub, "bin"))
    except Exception:
        pass

    try:
        nv_base = os.path.join(sys.prefix, "Lib", "site-packages", "nvidia")
        if os.path.isdir(nv_base):
            for sub in os.listdir(nv_base):
                candidate_dirs.append(os.path.join(nv_base, sub, "bin"))
    except Exception:
        pass

    added = []
    seen = set()
    for d in candidate_dirs:
        if not d:
            continue
        norm = os.path.normpath(d)
        if norm in seen or not os.path.isdir(norm):
            continue
        seen.add(norm)
        try:
            if hasattr(os, "add_dll_directory"):
                handle = os.add_dll_directory(norm)
                _dll_dir_handles.append(handle)
            if norm not in os.environ.get("PATH", ""):
                os.environ["PATH"] = norm + ";" + os.environ.get("PATH", "")
            added.append(norm)
        except Exception as e:
            logger.debug("Could not add DLL dir %s: %s", norm, e)

    if added:
        logger.debug("Registered CUDA DLL search dirs: %s", added)


setup_cuda_dll_paths()


def get_model_source_and_download_root(model_name="small"):
    """
    Determines the self-contained model location for `model_name`:
    1. Bundled 'small' model inside app folder (if present)
    2. Persistent %LOCALAPPDATA%\WalkType\models (or legacy %LOCALAPPDATA%\WhisperDictation\models)
    3. Official Hugging Face auto-download into %LOCALAPPDATA%\WalkType\models
    """
    m = (model_name or "small").strip().lower()
    if m == "small":
        for model_candidate in [
            os.path.join(BASE_DIR, "model"),
            os.path.join(BASE_DIR, "_internal", "model"),
            getattr(sys, "_MEIPASS", "") and os.path.join(getattr(sys, "_MEIPASS", ""), "model")
        ]:
            if model_candidate and os.path.exists(os.path.join(model_candidate, "model.bin")):
                return model_candidate, None, False

    isay_models = get_models_dir()
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    walktype_models = os.path.join(local_app, "WalkType", "models")
    legacy_models = os.path.join(local_app, "WhisperDictation", "models")

    for root in (isay_models, walktype_models, legacy_models):
        if not os.path.isdir(root):
            continue
        direct = os.path.join(root, m)
        if os.path.isfile(os.path.join(direct, "model.bin")):
            return direct, None, False
        for entry in os.listdir(root):
            if m in entry.lower() and os.path.isdir(os.path.join(root, entry)):
                snaps = os.path.join(root, entry, "snapshots")
                if os.path.isdir(snaps):
                    for snap_name in os.listdir(snaps):
                        snap_dir = os.path.join(snaps, snap_name)
                        if os.path.isfile(os.path.join(snap_dir, "model.bin")):
                            # Return exact local snapshot dir so WhisperModel loads 100% offline (zero HF 429 errors!)
                            return snap_dir, None, False

    return m, isay_models, True


def load_speech_model(device_preference="cpu", model_name="auto", force_reload=False):
    """
    Initializes and returns the WhisperModel (thread-safe via _model_load_lock).
    Supports 'cpu' (int8) and 'cuda' (float16 / int8_float16 / float32) with verification and clear fallback logging.
    """
    global _model_instance, _active_device_info, _current_device_preference, _current_model_name, _last_cuda_error
    req_device = device_preference.lower() if device_preference else "cpu"
    req_model = resolve_model_name(model_name)

    with _model_load_lock:
        if (
            _model_instance is not None
            and not force_reload
            and _current_device_preference == req_device
            and _current_model_name == req_model
        ):
            return _model_instance

        if req_model == "tinyasr":
            from tinyasr_engine import TinyASREngine
            logger.info("Loading TinyASR engine for installed system keyboard languages...")
            eng = TinyASREngine()
            langs = eng.load_for_languages()
            _model_instance = eng
            _active_device_info = f"CPU (TinyASR · {', '.join(langs)})"
            _current_device_preference = "cpu"
            _current_model_name = "tinyasr"
            _last_cuda_error = ""
            logger.info("TinyASR loaded on %s successfully!", _active_device_info)
            return _model_instance

        setup_cuda_dll_paths()
        source, download_root, need_download = get_model_source_and_download_root(req_model)
        if need_download and download_root is not None:
            # Pre-download with hf-mirror.com fallback on 429 before initializing WhisperModel
            try:
                source = _download_with_mirror_fallback(req_model, cache_dir=download_root)
                download_root = None
                need_download = False
            except Exception as dl_err:
                logger.warning("Pre-download for '%s' failed: %s", req_model, dl_err)
        _last_cuda_error = ""

        # Try CUDA if preferred (verify cuBLAS/cuDNN DLLs are installed first to prevent hanging!)
        if req_device == "cuda":
            from cuda_installer import is_cuda_installed
            from i18n import tr
            cuda_count = 0
            try:
                import ctranslate2
                cuda_count = ctranslate2.get_cuda_device_count()
                logger.info("CUDA requested. ctranslate2 detected %d CUDA device(s).", cuda_count)
            except Exception as e_cnt:
                logger.warning("ctranslate2.get_cuda_device_count() failed: %s", e_cnt)

            if cuda_count <= 0:
                _last_cuda_error = "NVIDIA CUDA GPU not detected"
                logger.warning("CUDA unavailable (%s), falling back to CPU.", _last_cuda_error)
            elif not is_cuda_installed():
                _last_cuda_error = tr("cuda_missing")
                logger.warning("CUDA DLLs (cublas64_12/cudnn) not installed yet — falling back to CPU immediately.")
            else:
                last_exc = None
                for ctype in ("float16", "int8_float16", "float32"):
                    try:
                        logger.info("Attempting to load Whisper '%s' on NVIDIA CUDA (%s)...", req_model, ctype)
                        kwargs = {"device": "cuda", "compute_type": ctype, "local_files_only": not need_download}
                        if download_root is not None:
                            kwargs["download_root"] = download_root
                        m = WhisperModel(source, **kwargs)

                        # Warm-up / verification test on GPU to guarantee cublas/cudnn are functional
                        dummy = np.zeros(16000, dtype=np.float32)
                        segs, _ = m.transcribe(dummy, vad_filter=False)
                        list(segs)

                        _model_instance = m
                        _active_device_info = f"NVIDIA CUDA ({ctype}) · {req_model}"
                        _current_device_preference = "cuda"
                        _current_model_name = req_model
                        _last_cuda_error = ""
                        logger.info("Model loaded and verified on %s successfully!", _active_device_info)
                        return _model_instance
                    except Exception as e_cuda:
                        last_exc = e_cuda
                        err_low = str(e_cuda).lower()
                        logger.warning("CUDA (%s) failed: %s", ctype, e_cuda)
                        # Missing DLL will never succeed on another compute type — break immediately to avoid hang!
                        if any(tok in err_low for tok in ("not found", "cannot be loaded", "cublas", "cudnn")):
                            break

                _last_cuda_error = str(last_exc) if last_exc else "CUDA init error"
                logger.error("CUDA initialization failed (%s). Falling back to CPU.", _last_cuda_error)

        # CPU fallback or default
        cpu_threads = min(8, max(2, (os.cpu_count() or 4) // 2))
        logger.info("Loading speech model '%s' on CPU (int8, %d threads): source='%s', download_root='%s'",
                    req_model, cpu_threads, source, download_root)
        kwargs = {"device": "cpu", "compute_type": "int8", "cpu_threads": cpu_threads, "local_files_only": not need_download}
        if download_root is not None:
            kwargs["download_root"] = download_root

        _model_instance = WhisperModel(source, **kwargs)

        if req_device == "cuda" and _last_cuda_error:
            _active_device_info = f"CPU ({cpu_threads}T) · {req_model} (CUDA fallback)"
        else:
            _active_device_info = f"CPU ({cpu_threads}T) · {req_model}"
        _current_device_preference = "cpu"
        _current_model_name = req_model
        logger.info("Speech model loaded on %s successfully!", _active_device_info)
        return _model_instance


import re

# Bilingual stylistic prompt to guide Whisper towards rich punctuation, casing, and English tech terms
INITIAL_PROMPT = (
    "Привет! Это чистая, грамотная диктовка текста на русском языке с сохранением английских терминов, "
    "названий программ, сервисов и технологий: "
    "Windows, Google, YouTube, Python, GitHub, VS Code, Visual Studio, Photoshop, Telegram, Discord, "
    "Steam, ChatGPT, OpenAI, Wi-Fi, Android, iOS, Word, Excel, PowerPoint, Figma, Blender, Notion, "
    "Docker, Linux, macOS, API, ID, URL, IP, CPU, GPU, RAM, SSD, USB, HDMI, Bluetooth, "
    "JavaScript, TypeScript, C++, C#, HTML, CSS, React, Node.js, SQL, Git, Commit, Push, Pull, "
    "Minecraft, Roblox, Dota, CS:GO, Counter-Strike, Twitch, Spotify, Netflix. "
    "Все англоязычные названия программ, бренды, сленг и технические термины пиши латиницей (English). "
    "Обязательно расставляй все знаки препинания: запятые, точки, вопросительные и восклицательные знаки! "
    "Как дела? Всё работает отлично, продолжаем!"
)

INTERROGATIVE_WORDS = {
    'кто', 'что', 'где', 'когда', 'куда', 'откуда', 'почему', 'зачем',
    'как', 'сколько', 'чей', 'чья', 'чье', 'чьё', 'чьи', 'какой', 'какая', 'какое', 'какие',
    'каков', 'какова', 'каково', 'каковы', 'неужели', 'разве'
}

INTERROGATIVE_STARTS = (
    'ты можешь', 'вы можете', 'ты хочешь', 'вы хотите',
    'ты знаешь', 'вы знаете', 'ты умеешь', 'вы умеете',
    'ты думаешь', 'вы думаете', 'как думаешь', 'как считаешь',
    'не подскажешь', 'не подскажете', 'не мог бы ты', 'не могли бы вы',
    'можно ли', 'стоит ли', 'надо ли', 'нужно ли', 'будет ли', 'есть ли',
    'а ты', 'а вы', 'а как', 'а что', 'а где', 'а куда', 'а почему', 'а зачем'
)

QUESTION_TAGS = {'да', 'нет', 'правда', 'верно', 'точно', 'так'}

EXCLAMATION_PHRASES = {
    'привет', 'здравствуйте', 'добрый день', 'доброе утро', 'добрый вечер', 'приветствую',
    'поздравляю', 'с праздником', 'с днем рождения', 'с днём рождения', 'с новым годом', 'с Новым годом',
    'ура', 'спасибо', 'большое спасибо', 'огромное спасибо', 'пожалуйста', 'удачи',
    'отлично', 'прекрасно', 'супер', 'круто', 'класс', 'браво', 'ого', 'вау', 'ничего себе'
}

# Mapping of phonetic transliterations to proper English technical names
TECH_TERMS = [
    (r'\b[Фф]отошоп(?:е|а|у|ом)?\b', 'Photoshop'),
    (r'\b[Вв]индовс\b|\b[Вв]индоус\b|\b[Вв]инде\b|\b[Вв]инду\b|\b[Вв]инда\b', 'Windows'),
    (r'\b[Юю]туб(?:е|а|у|ом|чик|чике)?\b', 'YouTube'),
    (r'\b[Гг]угл(?:е|а|у|ом)?\b', 'Google'),
    (r'\b[Гг]итхаб(?:е|а|у|ом)?\b', 'GitHub'),
    (r'\b[Тт]елеграм(?:е|а|у|ом)?\b|\b[Тт]елег(?:е|у|а)?\b', 'Telegram'),
    (r'\b[Дд]искорд(?:е|а|у|ом)?\b', 'Discord'),
    (r'\b[Сс]тим(?:е|а|у|ом)?\b', 'Steam'),
    (r'\b[Чч]ат\s*[Гг]пт\b|\b[Чч]атгпт\b', 'ChatGPT'),
    (r'\b[Вв]ай\s*[Фф]ай\b|\b[Вв]айфай(?:я|е|ем)?\b', 'Wi-Fi'),
    (r'\b[Бб]лендер(?:е|а|у|ом)?\b', 'Blender'),
    (r'\b[Фф]игм(?:а|е|у|ой)?\b', 'Figma'),
    (r'\b[Нн]оушен(?:е|а|у|ом)?\b', 'Notion'),
    (r'\b[Пп]айтон(?:е|а|у|ом)?\b|\b[Пп]итон(?:е|а|у|ом)?\b', 'Python'),
    (r'\b[Дд]жаваскрипт\b', 'JavaScript'),
    (r'\b[Тт]айпскрипт\b', 'TypeScript'),
    (r'\b[Аа]ндроид(?:е|а|у|ом)?\b', 'Android'),
    (r'\b[Аа]йфон(?:е|а|у|ом)?\b', 'iPhone'),
    (r'\b[Вв]орд(?:е|а|у|ом)?\b', 'Word'),
    (r'\b[Ээ]ксель\b|\b[Ээ]кселе\b', 'Excel'),
    (r'\b[Пп]оверпоинт(?:е|а)?\b', 'PowerPoint'),
    (r'\b[Вв]ижуал\s*[Сс]тудио\s*[Кк]од\b|\b[Вв]с\s*[Кк]од\b|\b[Вв]скод\b', 'VS Code'),
    (r'\b[Оо]бс\s*[Сс]тудио\b', 'OBS Studio'),
    (r'\b[Мм]айнкрафт(?:е|а)?\b', 'Minecraft'),
    (r'\b[Рр]облокс(?:е|а)?\b', 'Roblox'),
    (r'\b[Тт]витч(?:е|а)?\b', 'Twitch'),
    (r'\b[Сс]потифай(?:е|я)?\b', 'Spotify'),
    (r'\b[Нн]етфликс(?:е|а)?\b', 'Netflix'),
]

CONJUNCTIONS_COMMA = [
    r'(\w+)\s+(чтобы|потому что|так как|поскольку|так что)\b',
    r'(\w+)\s+(что)\s+([а-яa-z]+)',
    r'(\w+)\s+(а|но|однако|зато)\b',
    r'(\w+)\s+(если|когда|хотя)\b',
    r'(\w+)\s+(который|которая|которое|которые|которого|которому|которым|о котором)\b',
    r'(\w+)\s+(где|куда|откуда)\b',
]

def enhance_punctuation(text: str) -> str:
    """
    Enhances speech text with proper punctuation, questions, exclamations,
    commas before subordinate clauses, and English software names.
    """
    if not text:
        return text

    # 1. Voice commands for explicit punctuation dictation
    voice_replacements = [
        (r'\s*\b(вопросительный знак)\b', '?'),
        (r'\s*\b(восклицательный знак)\b', '!'),
        (r'\s*\b(точка с запятой)\b', ';'),
        (r'\s*\b(двоеточие)\b', ':'),
        (r'\s*\b(многоточие)\b', '...'),
        (r'\s*\b(запятая)\b', ','),
        (r'\s*\b(точка)\b', '.'),
        (r'\s*\b(тире)\b', ' — '),
        (r'\s*\b(дефис)\b', '-'),
        (r'\s*\b(открыть скобку|скобка открывается)\b', ' ('),
        (r'\s*\b(закрыть скобку|скобка закрывается)\b', ') '),
        (r'\s*\b(открыть кавычки|кавычки открываются)\b', ' «'),
        (r'\s*\b(закрыть кавычки|кавычки закрываются)\b', '» '),
        (r'\s*\b(новая строка|с новой строки|абзац)\b', '\n'),
    ]
    for pattern, repl in voice_replacements:
        text = re.sub(pattern, repl, text, flags=re.IGNORECASE)

    # 2. English Tech Terms and Software Names
    for pattern, repl in TECH_TERMS:
        text = re.sub(pattern, repl, text)

    # 3. Automatic commas before coordinating & subordinating conjunctions
    for pattern in CONJUNCTIONS_COMMA:
        def add_comma(m):
            w1 = m.group(1)
            if w1.endswith((',', '.', '!', '?', ':', ';', '—', '-')):
                return m.group(0)
            rest = m.group(0)[len(w1):]
            return f'{w1},{rest}'
        text = re.sub(pattern, add_comma, text, flags=re.IGNORECASE)

    # 4. Spacing cleanup
    text = re.sub(r'\s+([,.:;?!»\)])', r'\1', text)
    text = re.sub(r'([«\(])\s+', r'\1', text)
    text = re.sub(r'([,.:;?!])([^\s\d\n»\)])', r'\1 \2', text)
    text = re.sub(r'[ \t]+', ' ', text).strip()

    # 5. Sentence Boundary and Question / Exclamation Identification
    sentences = re.split(r'([.?!]+(?:\s+|\Z)|\n+)', text)
    rebuilt = []

    i = 0
    while i < len(sentences):
        clause = sentences[i].strip()
        punct = sentences[i+1] if i + 1 < len(sentences) else ''
        i += 2
        if not clause:
            continue

        words = clause.split()
        first_word = words[0].lower().strip(',.?!;:')
        clause_lower = clause.lower().strip(',.?!;:')

        # Question Detection
        has_interrogative_start = first_word in INTERROGATIVE_WORDS
        has_phrase_start = any(clause_lower.startswith(p) for p in INTERROGATIVE_STARTS)
        has_li = bool(re.search(r'\bли\b', clause, re.IGNORECASE))
        has_question_tag = (
            len(words) > 1 and
            words[-1].lower().strip(',.?!;:') in QUESTION_TAGS and
            clause.endswith((', да', ', нет', ', правда', ', верно', ', точно', ', так'))
        )
        is_question = has_interrogative_start or has_phrase_start or has_li or has_question_tag

        # Exclamation Detection
        is_exclamation = (
            clause_lower in EXCLAMATION_PHRASES or
            any(clause_lower.startswith(ex + ' ') for ex in [
                'ура', 'поздравляю', 'с днем рождения', 'с днём рождения', 'с новым годом', 'с Новым годом'
            ])
        )

        # Capitalize first letter of clause
        clause = clause[0].upper() + clause[1:]

        # If ends in dot or nothing, check if it should be question mark or exclamation
        clean_punct = punct.strip()
        if clean_punct in ('.', '') or not clean_punct:
            if is_question:
                punct = '? '
            elif is_exclamation:
                punct = '! '
            elif not clean_punct:
                punct = '. '

        rebuilt.append(clause + punct)

    return ''.join(rebuilt).strip()


# Filler hesitation sounds (standalone only — never touches normal words like 'а' or 'нужно')
_FILLER_HESITATIONS = re.compile(
    r'(?:(?<=^)|(?<=[\s,;:—–\-\.\?!]))'
    r'(?:э+(?:-[э]+)*|э+м+|м{2,}(?:-[м]+)*|а{2,}(?:-[а]+)*|гм+|хм+(?:-хм+)*|uh+|um+|erm+|hmm+)'
    r'(?=$|[\s,;:—–\-\.\?!])',
    flags=re.IGNORECASE,
)


def _norm_word(w: str) -> str:
    return w.lower().replace('ё', 'е')


def _common_prefix_len(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def _transfer_capital(old_word: str, new_word: str) -> str:
    if old_word and new_word and old_word[0].isupper() and new_word[0].islower():
        return new_word[0].upper() + new_word[1:]
    return new_word


def clean_speech_disfluencies(text: str) -> str:
    """
    Fast, 100% offline speech post-processor that removes:
    1. Pure hesitation fillers ('э-э', 'эм', 'ммм', 'ааа', 'uh', 'um')
    2. Direct repeated words & phrases (1-4 words in a row, e.g. 'мы должны, мы должны сделать')
    3. Truncated words & stem-based false starts ('поедем в Мос... в Москву', 'я хочу, я хотел')
    Preserves legitimate hyphenated reduplications ('да-да', 'чуть-чуть') and normal speech.
    """
    if not text or not text.strip():
        return text

    # 1. Strip standalone hesitation sounds (including surrounding ', <filler>,' pause commas)
    text = re.sub(
        r',\s*(?:э+(?:-[э]+)*|э+м+|м{2,}(?:-[м]+)*|а{2,}(?:-[а]+)*|гм+|хм+(?:-хм+)*|uh+|um+|erm+|hmm+)\s*,',
        ' ',
        text,
        flags=re.IGNORECASE,
    )
    text = _FILLER_HESITATIONS.sub('', text)
    text = re.sub(r'\s*,\s*,+', ',', text)
    text = re.sub(r'^[\s,;:\-\—–\.]+', '', text)
    text = re.sub(r'[ \t]{2,}', ' ', text).strip()

    if not text:
        return ""

    # Tokenize into [(word, trailing_sep), ...]
    token_re = re.compile(r'([A-Za-zА-Яа-яЁё0-9]+(?:-[A-Za-zА-Яа-яЁё0-9]+)*)([^\w]*)')

    def _tokenize(s: str):
        # Preserve any leading punctuation (e.g. opening quote)
        m0 = token_re.search(s)
        lead = s[:m0.start()] if m0 else s
        toks = [[m.group(1), m.group(2)] for m in token_re.finditer(s)]
        return lead, toks

    def _is_soft_sep(sep: str, allow_period: bool = False) -> bool:
        s = sep.strip()
        if not s:
            return True
        if s in (',', '...', '..', '-', '—', '–', ';'):
            return True
        if allow_period and s == '.':
            return True
        return False

    lead, tokens = _tokenize(text)
    if len(tokens) < 2:
        return text

    # Multi-pass cleanup (max 3 passes so nested stutters resolve cleanly)
    for _ in range(3):
        changed = False

        # 2. Truncated false starts ending with '...' or '-' before a word with the same prefix (2+ chars)
        i = 0
        while i < len(tokens) - 1:
            w1, sep1 = tokens[i]
            w2, _ = tokens[i + 1]
            s1 = sep1.strip()
            nw1, nw2 = _norm_word(w1), _norm_word(w2)
            if (s1 in ('...', '..', '-', '—', '–') and len(nw1) >= 2 and len(nw2) >= len(nw1)
                    and nw2.startswith(nw1)):
                tokens[i + 1][0] = _transfer_capital(w1, w2)
                tokens.pop(i)
                changed = True
                continue
            i += 1

        # 3. Direct n-gram repetitions (4 -> 3 -> 2 -> 1 words)
        for n in (4, 3, 2, 1):
            i = 0
            while i <= len(tokens) - 2 * n:
                chunk1 = [_norm_word(tokens[i + k][0]) for k in range(n)]
                chunk2 = [_norm_word(tokens[i + n + k][0]) for k in range(n)]
                if chunk1 == chunk2:
                    mid_sep = tokens[i + n - 1][1]
                    # For multi-word repeats allow period (Whisper often puts '.' on hesitation pause)
                    if _is_soft_sep(mid_sep, allow_period=(n >= 2)):
                        # Transfer capitalization from first removed word to kept repetition
                        tokens[i + n][0] = _transfer_capital(tokens[i][0], tokens[i + n][0])
                        del tokens[i:i + n]
                        changed = True
                        continue
                i += 1

        # 4. Two-word phrase self-repair: [w0, w1] [soft_sep] [w0, w2] where w1 & w2 share stem/root
        #    e.g. 'я хочу, я хотел сказать' -> 'я хотел сказать', 'в Мос... в Москву' -> 'в Москву'
        import difflib
        i = 0
        while i <= len(tokens) - 4:
            w0, sep0 = tokens[i]
            w1, sep1 = tokens[i + 1]
            w2, sep2 = tokens[i + 2]
            w3, _ = tokens[i + 3]
            if (_norm_word(w0) == _norm_word(w2)
                    and _is_soft_sep(sep0, allow_period=False)
                    and _is_soft_sep(sep1, allow_period=True)
                    and _is_soft_sep(sep2, allow_period=False)):
                nw1, nw3 = _norm_word(w1), _norm_word(w3)
                pref = _common_prefix_len(nw1, nw3)
                sim = difflib.SequenceMatcher(None, nw1, nw3).ratio()
                is_trunc = sep1.strip() in ('...', '..', '-', '—', '–') and pref >= 2
                has_pause = sep1.strip() in (',', '...', '..', '-', '—', '–', '.')
                is_stem_repair = (pref >= 3 and pref >= int(min(len(nw1), len(nw3)) * 0.6)) or (has_pause and pref >= 2 and sim >= 0.44)
                if is_trunc or is_stem_repair:
                    tokens[i + 2][0] = _transfer_capital(w0, w2)
                    del tokens[i:i + 2]
                    changed = True
                    continue
            i += 1

        # 5. Single-word stem self-repair across a pause (',', '...', '-', '—'):
        #    e.g. 'хочу, хотел пойти' -> 'хотел пойти' (requires >=4 chars common prefix & pause)
        i = 0
        while i < len(tokens) - 1:
            w1, sep1 = tokens[i]
            w2, _ = tokens[i + 1]
            s1 = sep1.strip()
            nw1, nw2 = _norm_word(w1), _norm_word(w2)
            if (s1 in (',', '...', '..', '-', '—', '–')
                    and nw1 != nw2
                    and len(nw1) >= 4 and len(nw2) >= 4):
                pref = _common_prefix_len(nw1, nw2)
                if pref >= 4 and pref >= int(min(len(nw1), len(nw2)) * 0.65):
                    tokens[i + 1][0] = _transfer_capital(w1, w2)
                    tokens.pop(i)
                    changed = True
                    continue
            i += 1

        if not changed:
            break

    result = lead + "".join(w + sep for w, sep in tokens)
    result = re.sub(r'\s+([,.:;?!»\)])', r'\1', result)
    result = re.sub(r',\s*,+', ',', result)
    result = re.sub(r'[ \t]{2,}', ' ', result).strip()
    return result


def transcribe_audio(audio_input, model=None, language="auto", custom_vocabulary: str = "", clean_disfluencies: bool = True) -> str:
    """
    Transcribes audio into Russian text using Faster-Whisper.

    Parameters:
        audio_input: Can be either:
            1. str or Path: Path to an existing audio file on disk (.wav, .mp3, etc.)
            2. bytes or bytearray: Raw audio file bytes (e.g., WAV file content).
            3. np.ndarray: Raw audio samples (float32 or int16 PCM).
        model: Optional WhisperModel instance.

    Recognition parameters:
        - language: 'ru'
        - beam_size: 5
        - result: concatenated segments (segment.text) into a single string.

    Automatically creates and deletes temporary .wav file when audio bytes are provided.
    """
    if model is None:
        model = load_speech_model()
    temp_audio_file = None
    file_to_process = None

    try:
        # Case 1: Path to existing file
        if isinstance(audio_input, str) and os.path.isfile(audio_input):
            file_to_process = audio_input

        # Case 2: Audio bytes (WAV bytes)
        elif isinstance(audio_input, (bytes, bytearray)):
            if len(audio_input) == 0:
                return ""
            temp_fd, temp_audio_file = tempfile.mkstemp(suffix=".wav", prefix="voice_")
            os.close(temp_fd)
            with open(temp_audio_file, "wb") as f:
                f.write(audio_input)
            file_to_process = temp_audio_file

        # Case 3: Raw numpy array (PCM samples from audio recorder)
        elif isinstance(audio_input, np.ndarray):
            if audio_input.size == 0:
                return ""
            temp_fd, temp_audio_file = tempfile.mkstemp(suffix=".wav", prefix="voice_")
            os.close(temp_fd)

            # Convert to int16 PCM
            if audio_input.dtype in (np.float32, np.float64):
                clipped = np.clip(audio_input.flatten(), -1.0, 1.0)
                int16_samples = (clipped * 32767).astype(np.int16)
            else:
                int16_samples = audio_input.flatten().astype(np.int16)

            with wave.open(temp_audio_file, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(int16_samples.tobytes())
            file_to_process = temp_audio_file

        else:
            raise TypeError(f"Unsupported audio_input type: {type(audio_input)}. Expected file path or audio bytes.")

        # Fast path for TinyASR engine (native Rust SIMD, built-in Silero VAD & tinylid)
        if hasattr(model, "transcribe_wav_bytes"):
            t0 = time.time()
            if isinstance(audio_input, (bytes, bytearray)):
                wav_data = bytes(audio_input)
            elif isinstance(audio_input, str):
                with open(audio_input, "rb") as f:
                    wav_data = f.read()
            elif isinstance(audio_input, np.ndarray):
                import io as _io
                if audio_input.dtype in (np.float32, np.float64):
                    int16_samples = (np.clip(audio_input.flatten(), -1.0, 1.0) * 32767).astype(np.int16)
                else:
                    int16_samples = audio_input.flatten().astype(np.int16)
                b = _io.BytesIO()
                with wave.open(b, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(16000)
                    wf.writeframes(int16_samples.tobytes())
                wav_data = b.getvalue()
            else:
                return ""
            text_result, detected_lang = model.transcribe_wav_bytes(
                wav_data, language=language, custom_vocabulary=custom_vocabulary
            )
            if clean_disfluencies and text_result:
                text_result = clean_speech_disfluencies(text_result)
            dt = time.time() - t0
            logger.info("Transcribed in %.2fs on [%s] (lang=%s): %d chars", dt, _active_device_info, detected_lang, len(text_result))
            return text_result

        # Transcribe with VAD filter to suppress laptop fan noise & silence hallucinations
        t0 = time.time()
        lang_arg = None if (not language or str(language).lower() == "auto") else str(language).lower()
        prompt_parts = []
        if lang_arg == "ru":
            prompt_parts.append(INITIAL_PROMPT)
        if custom_vocabulary and custom_vocabulary.strip():
            prompt_parts.append(custom_vocabulary.strip())
        final_prompt = " ".join(prompt_parts) if prompt_parts else None

        transcribe_kwargs = dict(
            language=lang_arg,
            beam_size=5,
            initial_prompt=final_prompt,
            condition_on_previous_text=False,
            temperature=0.0,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500, speech_pad_ms=250),
        )
        try:
            segments, info = model.transcribe(file_to_process, **transcribe_kwargs)
            seg_list = [seg.text.strip() for seg in segments if seg.text.strip()]
        except Exception as e_vad:
            # If onnxruntime / Silero VAD is unavailable in a build, retry cleanly without VAD
            if "vad" in str(e_vad).lower() or "onnx" in str(e_vad).lower():
                logger.warning("VAD filter unavailable (%s), retrying without VAD.", e_vad)
                transcribe_kwargs["vad_filter"] = False
                transcribe_kwargs.pop("vad_parameters", None)
                segments, info = model.transcribe(file_to_process, **transcribe_kwargs)
                seg_list = [seg.text.strip() for seg in segments if seg.text.strip()]
            else:
                raise

        dt = time.time() - t0
        detected_lang = lang_arg or getattr(info, "language", "") or ""
        text_result = " ".join(seg_list).strip()
        if clean_disfluencies and text_result:
            text_result = clean_speech_disfluencies(text_result)
        if detected_lang == "ru":
            text_result = enhance_punctuation(text_result)
        logger.info("Transcribed in %.2fs on [%s] (lang=%s): %d chars", dt, _active_device_info, detected_lang, len(text_result))
        return text_result

    finally:
        # Automatic deletion of the temporary .wav file
        if temp_audio_file and os.path.exists(temp_audio_file):
            try:
                os.remove(temp_audio_file)
            except Exception:
                pass


class Transcriber:
    """
    Adapter class for the GUI DictationWidget and main application loop.
    Provides async loading, status callbacks, and unified transcribe interface.
    """
    def __init__(self):
        self.model = None
        self.device_info = "Не загружен"
        self.is_loaded = False
        self.error_msg = None

    def load_model(self, status_callback=None, device_preference="cpu", model_name="small", force_reload=False):
        if status_callback:
            from i18n import tr
            key = "widget_loading" if is_model_downloaded(model_name) else "widget_downloading"
            status_callback(tr(key))
        try:
            self.model = load_speech_model(
                device_preference=device_preference,
                model_name=model_name,
                force_reload=force_reload
            )
            self.device_info = _active_device_info
            self.is_loaded = True
            return True
        except Exception as e:
            self.error_msg = str(e)
            logger.exception("Error loading speech model: %s", e)
            return False

    def is_tinyasr_active(self) -> bool:
        return bool(self.is_loaded and self.model is not None and hasattr(self.model, "create_streaming_session"))

    def create_streaming_session(self, language="auto", custom_vocabulary: str = ""):
        if not self.is_tinyasr_active():
            return None
        return self.model.create_streaming_session(language=language, custom_vocabulary=custom_vocabulary)

    def transcribe(self, audio_data, language="auto", custom_vocabulary: str = "", vad_filter=None, clean_disfluencies: bool = True):
        """
        Transcribes the recorded audio data using transcribe_audio.
        If GPU/CUDA runtime fails, automatically falls back to CPU so user text is never lost.
        """
        if not self.is_loaded or self.model is None:
            logger.warning("transcribe() called before model was loaded.")
            return ""
        try:
            return transcribe_audio(
                audio_data,
                model=self.model,
                language=language,
                custom_vocabulary=custom_vocabulary,
                clean_disfluencies=clean_disfluencies,
            )
        except Exception as e:
            logger.exception("Error during transcription on %s: %s", _active_device_info, e)
            if _current_device_preference == "cuda":
                logger.warning("Falling back to CPU due to CUDA runtime error...")
                try:
                    self.model = load_speech_model(
                        device_preference="cpu",
                        model_name=_current_model_name or "small",
                        force_reload=True,
                    )
                    self.device_info = _active_device_info
                    return transcribe_audio(
                        audio_data,
                        model=self.model,
                        language=language,
                        custom_vocabulary=custom_vocabulary,
                        clean_disfluencies=clean_disfluencies,
                    )
                except Exception as e_cpu:
                    logger.exception("CPU fallback failed: %s", e_cpu)
            return ""


if __name__ == "__main__":
    print("Testing transcriber.py directly...")
    if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
        result = transcribe_audio(sys.argv[1])
        print(f"Result: {result}")
    else:
        # Test with 1 second synthetic silence
        dummy = np.zeros(16000, dtype=np.float32)
        result = transcribe_audio(dummy)
        print(f"Synthetic test result: '{result}'")
        print("transcriber.py is working correctly!")
