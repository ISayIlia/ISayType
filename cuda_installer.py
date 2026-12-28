"""
Official NVIDIA CUDA runtime downloader for WalkType.
Downloads nvidia-cublas-cu12 and nvidia-cudnn-cu12 wheels directly from official PyPI
and extracts only the required Windows x64 DLLs into %LOCALAPPDATA%\WalkType\cuda_libs.
"""
import os
import json
import zipfile
import tempfile
import urllib.request
from app_logger import get_logger

logger = get_logger("cuda_installer")

PYPI_PACKAGES = [
    ("nvidia-cublas-cu12", "cuBLAS 12"),
    ("nvidia-cudnn-cu12", "cuDNN 9"),
]


def get_cuda_libs_dir() -> str:
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(local_app, "ISayType", "cuda_libs")
    os.makedirs(d, exist_ok=True)
    return d


def is_cuda_installed() -> bool:
    """Returns True if cuBLAS 12 + cuDNN DLLs are present in ISayType/WalkType cuda_libs or PATH."""
    local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    for cuda_dir in (
        get_cuda_libs_dir(),
        os.path.join(local_app, "WalkType", "cuda_libs"),
    ):
        if os.path.isdir(cuda_dir):
            files = {f.lower() for f in os.listdir(cuda_dir)}
            has_cublas = any(f.startswith("cublas64_12") and f.endswith(".dll") for f in files)
            has_cudnn = any(f.startswith("cudnn_ops") and f.endswith(".dll") for f in files)
            if has_cublas and has_cudnn:
                return True

    # Also check PATH (e.g. if user already has CUDA toolkit or dev env)
    for p in os.environ.get("PATH", "").split(";"):
        if not p or not os.path.isdir(p):
            continue
        try:
            files = {f.lower() for f in os.listdir(p)}
            if any(f.startswith("cublas64_12") and f.endswith(".dll") for f in files):
                return True
        except Exception:
            pass
    return False


def _find_win64_wheel_url(pkg_name: str) -> str:
    url = f"https://pypi.org/pypi/{pkg_name}/json"
    req = urllib.request.Request(url, headers={"User-Agent": "ISayType/2.1"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    # 1. Check latest release urls first
    for file_info in data.get("urls", []):
        fname = str(file_info.get("filename", "")).lower()
        if fname.endswith(".whl") and "win_amd64" in fname:
            return file_info["url"]

    # 2. Fallback: scan all releases newest-first (NVIDIA sometimes publishes Linux-only latest tags)
    releases = data.get("releases", {})
    for ver in reversed(list(releases.keys())):
        for file_info in releases.get(ver, []):
            fname = str(file_info.get("filename", "")).lower()
            if fname.endswith(".whl") and "win_amd64" in fname and not file_info.get("yanked", False):
                return file_info["url"]

    raise RuntimeError(f"No win_amd64 wheel found on PyPI for {pkg_name}")


def install_cuda_runtime(progress_callback=None) -> tuple[bool, str]:
    """
    Downloads official NVIDIA cuBLAS & cuDNN wheels from PyPI and extracts DLLs into
    %LOCALAPPDATA%\WalkType\cuda_libs.
    progress_callback(percent: int, message: str)
    Returns (success, message).
    """
    cuda_dir = get_cuda_libs_dir()
    total_pkgs = len(PYPI_PACKAGES)
    extracted_total = 0

    try:
        for idx, (pkg_name, label) in enumerate(PYPI_PACKAGES):
            base_pct = int((idx / total_pkgs) * 100)
            if progress_callback:
                progress_callback(base_pct, f"{label}: запрос PyPI...")

            whl_url = _find_win64_wheel_url(pkg_name)
            logger.info("Downloading official NVIDIA wheel: %s", whl_url)

            req = urllib.request.Request(whl_url, headers={"User-Agent": "WalkType/2.0"})
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(delete=False, suffix=".whl") as tf:
                    tmp_path = tf.name
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        total_bytes = int(resp.headers.get("Content-Length") or 0)
                        downloaded = 0
                        chunk_size = 256 * 1024
                        while True:
                            chunk = resp.read(chunk_size)
                            if not chunk:
                                break
                            tf.write(chunk)
                            downloaded += len(chunk)
                            if progress_callback and total_bytes > 0:
                                pkg_pct = downloaded / total_bytes
                                overall = int(((idx + pkg_pct * 0.85) / total_pkgs) * 100)
                                mb_done = downloaded / (1024 * 1024)
                                mb_tot = total_bytes / (1024 * 1024)
                                progress_callback(overall, f"{label}: {mb_done:.0f}/{mb_tot:.0f} MB")

                if progress_callback:
                    progress_callback(int(((idx + 0.9) / total_pkgs) * 100), f"{label}: распаковка DLL...")

                with zipfile.ZipFile(tmp_path, "r") as zf:
                    for member in zf.namelist():
                        if member.lower().endswith(".dll"):
                            dll_name = os.path.basename(member)
                            if not dll_name:
                                continue
                            out_path = os.path.join(cuda_dir, dll_name)
                            with zf.open(member) as src, open(out_path, "wb") as dst:
                                while True:
                                    buf = src.read(256 * 1024)
                                    if not buf:
                                        break
                                    dst.write(buf)
                            extracted_total += 1
            finally:
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass

        if progress_callback:
            progress_callback(100, "CUDA установлена")
        logger.info("Installed %d NVIDIA CUDA DLLs into %s", extracted_total, cuda_dir)
        return True, f"OK ({extracted_total} DLL)"
    except Exception as e:
        logger.exception("CUDA runtime installation failed: %s", e)
        return False, str(e)
