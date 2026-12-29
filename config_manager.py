import os
import json
import shutil
import winreg
import sys

DEFAULT_CONFIG = {
    "widget_x": -1,
    "widget_y": -1,
    "always_show_widget": False,
    "theme": "dark",
    "opacity": 1.0,
    "theme_colors": {},
    "sound_enabled": True,
    "sound_volume": 0.70,
    "sound_dictation": True,
    "sound_switcher": True,
    "sound_clipboard": True,
    "hotkey": "F8",
    "hide_hotkey": "Ctrl+F8",
    "ui_language": "auto",
    "language": "auto",
    "whisper_model": "auto",
    "custom_vocabulary": "",
    "typing_mode": "paste",
    "clean_disfluencies": True,
    "input_device": "",
    "compute_device": "cpu",
    "restore_clipboard": True,
    "clipboard_history_enabled": True,
    "clipboard_show_after_paste": True,
    "clipboard_hotkey": "Alt+V",
    "clipboard_clear_minutes": 30,
    "clipboard_ignore_passwords": True,
    "switcher_enabled": True,
    "switcher_auto": True,
    "switcher_live_switch": True,
    "switcher_auto_education": True,
    "switcher_hotkey_word": "Pause",
    "switcher_hotkey_noswitch": "RShift+Pause",
    "switcher_hotkey_case": "RShift+Up",
    "switcher_excluded_apps": "cmd.exe, powershell.exe, pwsh.exe, wt.exe, windowsterminal.exe, conhost.exe, keepass.exe, keepassxc.exe, bitwarden.exe, 1password.exe",
    "switcher_excluded_words": ""
}

class ConfigManager:
    def __init__(self):
        # Store in %APPDATA%/ISayType/config.json (auto-migrate legacy WalkType / WhisperDictation config once)
        appdata = os.environ.get("APPDATA")
        if not appdata:
            appdata = os.path.expanduser("~")
        self.config_dir = os.path.join(appdata, "ISayType")
        os.makedirs(self.config_dir, exist_ok=True)
        self.config_path = os.path.join(self.config_dir, "config.json")

        for legacy_name in ("WalkType", "WhisperDictation"):
            legacy_dir = os.path.join(appdata, legacy_name)
            legacy_cfg = os.path.join(legacy_dir, "config.json")
            if not os.path.exists(self.config_path) and os.path.isfile(legacy_cfg):
                try:
                    shutil.copy2(legacy_cfg, self.config_path)
                except Exception:
                    pass
            legacy_dict = os.path.join(legacy_dir, "switcher_dictionary.json")
            new_dict = os.path.join(self.config_dir, "switcher_dictionary.json")
            if not os.path.exists(new_dict) and os.path.isfile(legacy_dict):
                try:
                    shutil.copy2(legacy_dict, new_dict)
                except Exception:
                    pass

        self.data = dict(DEFAULT_CONFIG)
        self.load()

    def load(self):
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    self.data.update(loaded)
                # Migrate legacy ScrollLock default (conflicts with keyboard backlight)
                if self.data.get("switcher_hotkey_case") == "ScrollLock":
                    self.data["switcher_hotkey_case"] = "RShift+Up"
                    self.save()
            except Exception as e:
                print(f"Error loading config: {e}")
        return self.data

    def save(self):
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Error saving config: {e}")

    def get(self, key, default=None):
        if key in self.WORD_LIST_FILES:
            words = self.load_word_list(key)
            return ", ".join(words)
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self.save()

    def get_opacity(self):
        try:
            val = float(self.data.get("opacity", 1.0))
            return max(0.20, min(1.0, val))
        except (ValueError, TypeError):
            return 1.0

    def set_opacity(self, value):
        try:
            val = max(0.20, min(1.0, float(value)))
        except (ValueError, TypeError):
            val = 1.0
        self.data["opacity"] = round(val, 2)
        self.save()

    def get_theme_color(self, theme, role):
        colors = self.data.get("theme_colors", {})
        if not isinstance(colors, dict):
            return ""
        t = str(theme).lower()
        r_clean = str(role).lower().replace("_", "")

        def _find(target_clean):
            for k, v in colors.items():
                k_lower = k.lower()
                if k_lower.startswith(t):
                    rest = k_lower[len(t):].lstrip("_").replace("_", "")
                    if rest == target_clean:
                        return v
            return ""

        res = _find(r_clean)
        if not res and r_clean in ("bordergrip", "border", "grip"):
            for alt in ("bordergrip", "border", "grip"):
                alt_res = _find(alt)
                if alt_res:
                    return alt_res
        return res

    def set_theme_color(self, theme, role, hex_color):
        if "theme_colors" not in self.data or not isinstance(self.data["theme_colors"], dict):
            self.data["theme_colors"] = {}
        t = str(theme).lower()
        r_clean = str(role).lower().replace("_", "")

        targets = [r_clean]
        if r_clean in ("bordergrip", "border", "grip"):
            targets = ["bordergrip", "border", "grip"]

        keys_to_del = [
            k for k in self.data["theme_colors"]
            if k.lower().startswith(t) and k.lower()[len(t):].lstrip("_").replace("_", "") in targets
        ]
        for k in keys_to_del:
            del self.data["theme_colors"][k]

        if hex_color:
            self.data["theme_colors"][f"{t}_{role.lower()}"] = str(hex_color).strip().upper()
        self.save()

    def reset_theme_colors(self, theme):
        if "theme_colors" not in self.data or not isinstance(self.data["theme_colors"], dict):
            return
        prefix = f"{theme.lower()}_"
        keys_to_del = [k for k in self.data["theme_colors"] if k.lower().startswith(prefix)]
        for k in keys_to_del:
            del self.data["theme_colors"][k]
        self.save()

    def is_autostart_enabled(self):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_READ
            )
            for name in ("ISayType", "WalkType", "WhisperDictation"):
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    if val:
                        winreg.CloseKey(key)
                        return True
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
            return False
        except Exception:
            return False

    def set_autostart(self, enable):
        try:
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run",
                0,
                winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE
            )
            # Clean up legacy entries if present
            for old_name in ("WalkType", "WhisperDictation"):
                try:
                    winreg.DeleteValue(key, old_name)
                except FileNotFoundError:
                    pass
            if enable:
                exe_path = sys.executable if getattr(sys, 'frozen', False) else os.path.abspath(sys.argv[0])
                cmd = f'"{exe_path}"'
                winreg.SetValueEx(key, "ISayType", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "ISayType")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
            return True
        except Exception as e:
            print(f"Autostart configuration error: {e}")
            return False

    # ---------------- Editable Text-File Word Lists (Dictation Hints & Excluded Words) ----------------

    WORD_LIST_FILES = {
        "custom_vocabulary": "dictation_hints.txt",
        "switcher_excluded_words": "excluded_words.txt",
    }

    def get_word_list_path(self, config_key: str) -> str:
        fname = self.WORD_LIST_FILES.get(config_key, f"{config_key}.txt")
        return os.path.join(self.config_dir, fname)

    @staticmethod
    def _parse_raw_words(raw: str) -> list[str]:
        if not raw:
            return []
        out = []
        seen = set()
        for line in str(raw).replace(";", ",").splitlines():
            s_line = line.strip()
            if not s_line or s_line.startswith("#"):
                continue
            for part in s_line.split(","):
                w = part.strip()
                if w and w.lower() not in seen:
                    seen.add(w.lower())
                    out.append(w)
        return out

    def _write_word_list_file(self, config_key: str, words: list[str]):
        from i18n import tr
        path = self.get_word_list_path(config_key)
        header_key = "wordlist_header_vocab" if config_key == "custom_vocabulary" else "wordlist_header_excl"
        header = tr(header_key)
        try:
            os.makedirs(self.config_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(header + "\n")
                for w in words:
                    f.write(w + "\n")
        except Exception as e:
            print(f"Error writing word list {path}: {e}")

    def load_word_list(self, config_key: str) -> list[str]:
        path = self.get_word_list_path(config_key)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    words = self._parse_raw_words(f.read())
                self.data[config_key] = ", ".join(words)
                return words
            except Exception:
                pass
        # Migrate legacy comma-separated config string into .txt file if non-empty
        legacy_raw = self.data.get(config_key, "")
        words = self._parse_raw_words(legacy_raw)
        if words:
            self._write_word_list_file(config_key, words)
        return words

    def add_words_to_list(self, config_key: str, raw_input: str) -> tuple[int, int]:
        """Adds comma/semicolon-separated words to the .txt list (deduplicated). Returns (added_count, total_count)."""
        existing = self.load_word_list(config_key)
        seen = {w.lower() for w in existing}
        new_words = self._parse_raw_words(raw_input)
        added = 0
        for w in new_words:
            if w.lower() not in seen:
                seen.add(w.lower())
                existing.append(w)
                added += 1
        if added > 0 or not os.path.isfile(self.get_word_list_path(config_key)):
            self._write_word_list_file(config_key, existing)
            self.data[config_key] = ", ".join(existing)
            self.save()
        return added, len(existing)

    def open_word_list_file(self, config_key: str):
        """Ensures the .txt word list exists and opens it in the user's default text editor."""
        words = self.load_word_list(config_key)
        path = self.get_word_list_path(config_key)
        if not os.path.isfile(path):
            self._write_word_list_file(config_key, words)
        try:
            os.startfile(path)
        except Exception as e:
            print(f"Could not open word list {path}: {e}")
