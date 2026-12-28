"""
GitHub Releases auto-updater for ISayType (ISayIlia/ISayType).
Checks https://api.github.com/repos/ISayIlia/ISayType/releases/latest over HTTPS,
compares semantic versions, and downloads & launches ISayType_Setup.exe in 1 click.
"""
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from app_logger import get_logger

logger = get_logger("updater")

GITHUB_REPO = "ISayIlia/ISayType"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
DIRECT_DOWNLOAD_URL = f"https://github.com/{GITHUB_REPO}/releases/latest/download/ISayType_Setup.exe"

_cached_update_info = None  # dict or None


def _parse_version(ver_str: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(ver_str or ""))
    return tuple(int(n) for n in nums) if nums else (0,)


def get_cached_update():
    return _cached_update_info


def check_for_updates(current_version: str) -> dict:
    """
    Returns dict:
      {
        "status": "update_available" | "up_to_date" | "no_releases" | "error",
        "latest_version": "2.2.0",
        "download_url": "https://...",
        "release_url": "https://...",
        "error": ""
      }
    """
    global _cached_update_info
    try:
        req = urllib.request.Request(
            LATEST_RELEASE_API,
            headers={
                "User-Agent": f"ISayType/{current_version}",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        tag = str(data.get("tag_name") or data.get("name") or "").lstrip("vV").strip()
        release_url = str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases")
        dl_url = DIRECT_DOWNLOAD_URL
        for asset in data.get("assets", []):
            name = str(asset.get("name", "")).lower()
            if name.endswith(".exe") and "setup" in name:
                dl_url = asset.get("browser_download_url") or dl_url
                break

        if _parse_version(tag) > _parse_version(current_version):
            res = {
                "status": "update_available",
                "latest_version": tag,
                "download_url": dl_url,
                "release_url": release_url,
                "error": "",
            }
            _cached_update_info = res
            logger.info("Update available: %s -> %s", current_version, tag)
            return res

        res = {
            "status": "up_to_date",
            "latest_version": tag or current_version,
            "download_url": dl_url,
            "release_url": release_url,
            "error": "",
        }
        _cached_update_info = res
        return res
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"status": "no_releases", "latest_version": current_version, "download_url": DIRECT_DOWNLOAD_URL, "release_url": "", "error": ""}
        logger.debug("Update check HTTP error: %s", e)
        return {"status": "error", "latest_version": current_version, "download_url": "", "release_url": "", "error": str(e)}
    except Exception as e:
        logger.debug("Update check error: %s", e)
        return {"status": "error", "latest_version": current_version, "download_url": "", "release_url": "", "error": str(e)}


def download_and_launch_update(download_url: str, progress_callback=None) -> tuple[bool, str]:
    """Downloads ISayType_Setup.exe to %TEMP% over HTTPS and launches the installer."""
    url = download_url or DIRECT_DOWNLOAD_URL
    if not url.lower().startswith("https://"):
        return False, "Invalid update URL"

    out_path = os.path.join(tempfile.gettempdir(), "ISayType_Setup_Update.exe")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "ISayType-Updater/2.1"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(out_path, "wb") as f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress_callback and total > 0:
                        pct = min(100, int((done / total) * 100))
                        progress_callback(pct, f"{done / (1024*1024):.1f}/{total / (1024*1024):.1f} MB")

        subprocess.Popen([out_path])
        logger.info("Launched update installer: %s", out_path)
        return True, out_path
    except Exception as e:
        logger.exception("Update download failed: %s", e)
        return False, str(e)
