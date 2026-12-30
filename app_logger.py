import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import platform
import subprocess
import urllib.parse
import webbrowser

SUPPORT_EMAIL = "shagai.soft@gmail.com"
APP_VERSION = "2.2.0"

_initialized = False
_log_dir = None
_log_file = None


def get_log_dir() -> str:
    global _log_dir
    if _log_dir is None:
        local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        _log_dir = os.path.join(local_app, "ISayType", "logs")
        os.makedirs(_log_dir, exist_ok=True)
    return _log_dir


def get_log_file_path() -> str:
    global _log_file
    if _log_file is None:
        _log_file = os.path.join(get_log_dir(), "app.log")
    return _log_file


def setup_logging() -> logging.Logger:
    global _initialized
    root_logger = logging.getLogger("isaytype")
    if _initialized:
        return root_logger

    root_logger.setLevel(logging.DEBUG)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    try:
        fh = RotatingFileHandler(
            get_log_file_path(),
            maxBytes=2 * 1024 * 1024,  # 2 MB
            backupCount=3,
            encoding="utf-8"
        )
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        root_logger.addHandler(fh)
    except Exception:
        pass

    # Also log INFO+ to console when running from terminal
    if sys.stdout is not None:
        try:
            sh = logging.StreamHandler(sys.stdout)
            sh.setLevel(logging.INFO)
            sh.setFormatter(fmt)
            root_logger.addHandler(sh)
        except Exception:
            pass

    _initialized = True
    return root_logger


def get_logger(module_name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(f"isaytype.{module_name}")


def log_system_diagnostics():
    logger = get_logger("diag")
    logger.info("=" * 60)
    logger.info(
        "ISayType v%s starting | OS=%s %s (%s) | Python=%s | Frozen=%s",
        APP_VERSION,
        platform.system(),
        platform.release(),
        platform.version(),
        sys.version.split()[0],
        getattr(sys, "frozen", False),
    )
    logger.info("CPU=%s | Cores=%s", platform.processor(), os.cpu_count())

    # Check ctranslate2 CUDA device count
    try:
        import ctranslate2
        cuda_count = ctranslate2.get_cuda_device_count()
        logger.info("ctranslate2=%s | CUDA devices detected=%d", getattr(ctranslate2, "__version__", "?"), cuda_count)
    except Exception as e:
        logger.warning("ctranslate2 CUDA check failed: %s", e)

    # Log default audio input device
    try:
        import sounddevice as sd
        default_in = sd.default.device[0]
        if default_in is not None and int(default_in) >= 0:
            info = sd.query_devices(int(default_in))
            logger.info(
                "Default input mic: [%s] %s | ch=%s | default_sr=%s",
                default_in,
                info.get("name"),
                info.get("max_input_channels"),
                info.get("default_samplerate"),
            )
    except Exception as e:
        logger.warning("Audio device diagnostics failed: %s", e)


def open_log_folder():
    """Opens Explorer directly in the logs directory with app.log selected."""
    log_path = os.path.normpath(get_log_file_path())
    log_dir = os.path.normpath(get_log_dir())
    try:
        if os.path.isfile(log_path):
            subprocess.Popen(["explorer", "/select,", log_path])
        else:
            os.startfile(log_dir)
    except Exception:
        try:
            os.startfile(log_dir)
        except Exception:
            pass


def open_bug_report_email(active_device_info: str = ""):
    """
    Opens the user's default mail client with a pre-filled bug report to SUPPORT_EMAIL
    and reveals app.log in Explorer so the user can attach it easily.
    """
    log_path = get_log_file_path()
    subject = f"ISayType v{APP_VERSION} — Bug Report"
    body = (
        f"Please describe what happened:\n\n\n"
        f"--- System Info ---\n"
        f"Version: {APP_VERSION}\n"
        f"OS: {platform.system()} {platform.release()} ({platform.version()})\n"
        f"AI Engine: {active_device_info or 'unknown'}\n"
        f"Log file (please attach): {log_path}\n"
    )
    mailto = (
        f"mailto:{SUPPORT_EMAIL}"
        f"?subject={urllib.parse.quote(subject)}"
        f"&body={urllib.parse.quote(body)}"
    )
    open_log_folder()
    try:
        webbrowser.open(mailto)
    except Exception:
        pass
