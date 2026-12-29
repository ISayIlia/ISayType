import sys
import os
import queue
import threading
import time
import ctypes
from config_manager import ConfigManager
from audio_recorder import AudioRecorder
from transcriber import Transcriber
from app_logger import get_logger, log_system_diagnostics

logger = get_logger("main")
from system_integrations import (
    SingleInstance,
    HotkeyListener,
    apply_window_styles,
    apply_theme_to_window_and_menus,
    play_audio_cue,
    type_text_into_target,
    apply_live_text_diff,
    is_video_player_active
)
from dictation_widget import DictationWidget
from layout_switcher import LayoutSwitcher
from clipboard_history import ClipboardHistoryManager
from settings_window import SettingsWindow
from tray_icon import TrayIcon

user32 = ctypes.windll.user32

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class WhisperDictationApp:
    def __init__(self):
        # 1. Single Instance Mutex
        self.single_instance = SingleInstance()
        if not self.single_instance.acquire():
            sys.exit(0)

        log_system_diagnostics()

        # 2. Config & Core Services
        self.config = ConfigManager()
        from i18n import set_ui_language
        set_ui_language(self.config.get("ui_language", "auto"))

        saved_mic = self.config.get("input_device", None)
        self.audio = AudioRecorder(device=saved_mic)
        self.transcriber = Transcriber()

        self.is_recording = False
        self.is_processing = False
        self._rec_peak_rms = 0.0
        self._rec_start_ts = 0.0
        self.target_window_hwnd = None
        self._ui_queue = queue.Queue()

        # 3. Create UI Widget
        self.widget = DictationWidget(
            config_manager=self.config,
            on_toggle_recording=self.toggle_recording,
            on_exit_app=self.exit_app,
            on_open_settings=self.open_settings
        )

        # 4. Settings Window Manager
        self.settings_window = SettingsWindow(
            parent_root=self.widget.root,
            config_manager=self.config,
            on_settings_changed=self.on_settings_changed,
            on_reset_position=self.reset_all_positions,
            on_pause_switcher=self._set_switcher_paused,
            get_dict_stats=lambda: self.layout_switcher.get_dictionary_stats() if hasattr(self, "layout_switcher") else (0, 0),
            reset_dict=lambda: self.layout_switcher.reset_dictionary() if hasattr(self, "layout_switcher") else None,
            open_dict=lambda: self.layout_switcher.open_dictionary_file() if hasattr(self, "layout_switcher") else None,
        )

        # 5. Apply Window Styles (WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        apply_window_styles(self.widget.root)

        # 6. Global Hotkey Listener (Dual: Record Hotkey + Show/Hide Hotkey)
        initial_hotkey = self.config.get("hotkey", "F8")
        initial_hide_hotkey = self.config.get("hide_hotkey", "Ctrl+F8")
        self.hotkey = HotkeyListener(
            on_record=self.on_hotkey_triggered,
            on_visibility=self.on_visibility_hotkey_triggered,
            hotkey_name=initial_hotkey,
            hide_hotkey_name=initial_hide_hotkey
        )
        self.hotkey.start()

        # 6a. RAM-only Clipboard History (5 items, password-safe, sleep/lock auto-clear)
        self.clipboard_history = ClipboardHistoryManager(
            tk_root=self.widget.root,
            config_manager=self.config,
            get_target_hwnd=lambda: self.target_window_hwnd,
            post_ui=self._post_ui,
        )
        self.clipboard_history.start()

        # 6b. Multi-language Keyboard Layout Switcher (SwitchER64-style)
        self.layout_switcher = LayoutSwitcher(self.config, clipboard_manager=self.clipboard_history)
        self.layout_switcher.start()

        # 7. System Tray Icon (Native Win32 Shell_NotifyIconW)
        icon_path = os.path.join(BASE_DIR, "app_icon.ico")
        if not os.path.exists(icon_path):
            alt_path = os.path.join(BASE_DIR, "_internal", "app_icon.ico")
            if os.path.exists(alt_path):
                icon_path = alt_path

        self.tray = TrayIcon(
            icon_path=icon_path,
            tooltip="ISayType",
            on_open_settings=lambda: self._post_ui(self.settings_window.show),
            on_reset_position=lambda: self._post_ui(self.reset_all_positions),
            on_exit=lambda: self._post_ui(self.exit_app),
            on_toggle_visibility=lambda: self._post_ui(self.widget.toggle_visibility),
            is_widget_visible=lambda: not self.widget.is_hidden,
            get_theme=lambda: self.config.get("theme", "dark")
        )
        self.tray.start()

        # Apply native Windows dark/silver mode for process and widget
        initial_theme = self.config.get("theme", "dark")
        is_initial_dark = (initial_theme in ("dark", "cyber_amber", "liquid_glass"))
        apply_theme_to_window_and_menus(self.widget.get_root_hwnd(), dark=is_initial_dark)

        # 8. Main-thread UI Queue Drainer, Foreground Window Tracker & Audio Volume Sync
        self._drain_ui_queue()
        self._track_foreground_window()
        self.sync_volume_timer()

        # 9. Asynchronous Model Loading & Quiet Background Update Check
        threading.Thread(target=self._load_model_worker, daemon=True).start()
        threading.Thread(target=self._bg_update_check, daemon=True).start()

    def _bg_update_check(self):
        try:
            time.sleep(6.0)
            from i18n import APP_VERSION
            from updater import check_for_updates
            check_for_updates(APP_VERSION)
        except Exception:
            pass

    def _set_switcher_paused(self, paused: bool):
        if hasattr(self, "layout_switcher") and self.layout_switcher:
            self.layout_switcher.set_paused(paused)

    def reset_all_positions(self):
        self.widget.reset_position()

    def _is_own_window(self, hwnd):
        if not hwnd:
            return True
        our_hwnds = {self.widget.get_root_hwnd(), self.widget.get_hwnd()}
        return hwnd in our_hwnds

    def _track_foreground_window(self):
        """Remembers active typing target and manages topmost state against video players."""
        try:
            fg = user32.GetForegroundWindow()
            if fg and not self._is_own_window(fg):
                self.target_window_hwnd = fg
                # Only keep topmost if NOT a video player and NOT fullscreen video
                is_video = is_video_player_active(fg)
                self.widget.set_topmost(not is_video)
        except Exception:
            pass
        self.widget.root.after(100, self._track_foreground_window)

    def sync_volume_timer(self):
        if self.is_recording:
            rms = self.audio.last_rms
            if rms > self._rec_peak_rms:
                self._rec_peak_rms = rms
            self.widget.set_volume(rms)
        self.widget.root.after(25, self.sync_volume_timer)

    def _post_ui(self, fn):
        """Thread-safe dispatch to Tkinter main thread (avoids Tcl_Mutex deadlocks from background threads)."""
        try:
            self._ui_queue.put_nowait(fn)
        except Exception:
            pass

    def _drain_ui_queue(self):
        try:
            for _ in range(32):
                fn = self._ui_queue.get_nowait()
                try:
                    fn()
                except Exception as e:
                    logger.debug("UI queue callback error: %s", e)
        except queue.Empty:
            pass
        try:
            self.widget.root.after(20, self._drain_ui_queue)
        except Exception:
            pass

    def _set_all_states(self, state, status_text=None, device_info=None):
        self.widget.set_state(state, status_text=status_text, device_info=device_info)

    def _load_model_worker(self, force_reload=False):
        def on_status(msg):
            self._post_ui(lambda m=msg: self._set_all_states("initializing", status_text=m))

        pref_device = self.config.get("compute_device", "cpu")
        pref_model = self.config.get("whisper_model", "auto")
        success = self.transcriber.load_model(
            status_callback=on_status,
            device_preference=pref_device,
            model_name=pref_model,
            force_reload=force_reload
        )
        if success:
            dev_info = self.transcriber.device_info
            self._post_ui(lambda di=dev_info: self._set_all_states("idle", device_info=di))
        else:
            from i18n import tr
            self._post_ui(lambda: self._set_all_states("error", status_text=tr("widget_error"), device_info="Error"))

    def on_hotkey_triggered(self):
        self._post_ui(self.toggle_recording)

    def on_visibility_hotkey_triggered(self):
        self._post_ui(self.widget.toggle_visibility)

    def open_settings(self):
        """Opens settings window safely on Tkinter main thread."""
        self._post_ui(self.settings_window.show)

    def on_settings_changed(self, changed):
        """Callback when settings are updated."""
        if "opacity" in changed:
            self.widget.set_opacity(changed["opacity"])

        if "theme" in changed or "theme_updated" in changed:
            theme_val = changed.get("theme", self.config.get("theme", "dark"))
            self.widget.apply_theme(theme_val)
            is_dark = (theme_val in ("dark", "cyber_amber", "liquid_glass"))
            apply_theme_to_window_and_menus(self.widget.get_root_hwnd(), dark=is_dark)

        if "always_show_widget" in changed:
            if changed["always_show_widget"]:
                self.widget.show_widget()
            elif not self.is_recording and not self.is_processing:
                self.widget.hide_widget()

        if "hotkey" in changed or "hide_hotkey" in changed:
            new_record = changed.get("hotkey")
            new_hide = changed.get("hide_hotkey")
            self.hotkey.update_hotkeys(record_hotkey=new_record, hide_hotkey=new_hide)
            if new_record:
                self.widget.apply_hotkey(new_record)

        if "ui_language" in changed:
            from i18n import set_ui_language
            set_ui_language(changed["ui_language"])
            self.widget.redraw()

        if "input_device" in changed:
            self.audio.set_device(changed["input_device"])

        if "compute_device" in changed or "whisper_model" in changed:
            threading.Thread(target=self._load_model_worker, args=(True,), daemon=True).start()

        if any(k.startswith("switcher_") or k.startswith("clipboard_") for k in changed) or "sound_enabled" in changed or "custom_vocabulary" in changed:
            if hasattr(self, "clipboard_history") and self.clipboard_history:
                self.clipboard_history.refresh_settings()
            if hasattr(self, "layout_switcher") and self.layout_switcher:
                self.layout_switcher.refresh_settings()

    def toggle_recording(self):
        if not self.transcriber.is_loaded or self.is_processing:
            return

        if not self.is_recording:
            # Capture active window at the exact moment recording begins
            fg = user32.GetForegroundWindow()
            if fg and not self._is_own_window(fg):
                self.target_window_hwnd = fg

            # If widget is hidden in idle mode, show it bottom-center for recording
            if not self.config.get("always_show_widget", False):
                self.widget.position_bottom_center()
                self.widget.show_widget()

            # Start Recording
            self.is_recording = True
            self._rec_peak_rms = 0.0
            self._rec_start_ts = time.time()
            self._live_stream_stop_evt = None
            self.audio.start_recording()
            self._set_all_states("recording")
            from sound_effects import play_event_sound
            play_event_sound(self.config, "rec_start")

            # For TinyASR: stream words live into the active field while speaking!
            # For Whisper models: keep existing record-then-transcribe pipeline untouched.
            if self.transcriber.is_tinyasr_active():
                stop_evt = threading.Event()
                self._live_stream_stop_evt = stop_evt
                threading.Thread(
                    target=self._tinyasr_live_worker,
                    args=(stop_evt,),
                    daemon=True
                ).start()
        else:
            # Stop Recording & Transition to Processing
            self.is_recording = False
            rec_dur = time.time() - self._rec_start_ts
            peak_rms = self._rec_peak_rms
            self.is_processing = True
            self._set_all_states("processing")
            from sound_effects import play_event_sound
            play_event_sound(self.config, "rec_stop")

            # If TinyASR live streaming was running, let it finish & finalize in-place
            if getattr(self, "_live_stream_stop_evt", None) is not None:
                self._live_stream_stop_evt.set()
                self._live_stream_stop_evt = None
                return

            wav_bytes = self.audio.stop_recording_wav()
            if rec_dur >= 0.4 and peak_rms < 0.0008:
                # Microphone produced zero signal (muted / wrong device)
                self.is_processing = False
                self._set_all_states("no_signal")
                self.widget.root.after(1400, self._finish_to_idle)
                return

            threading.Thread(target=self._process_audio_worker, args=(wav_bytes,), daemon=True).start()

    def _tinyasr_live_worker(self, stop_evt: threading.Event):
        """Streams audio chunks into TinyASR while recording and types words live as you speak."""
        from transcriber import clean_speech_disfluencies
        has_text = False
        displayed = ""
        session = None
        try:
            dict_lang = self.config.get("language", "auto")
            custom_vocab = self.config.get("custom_vocabulary", "")
            clean_disf = self.config.get("clean_disfluencies", True)
            session = self.transcriber.create_streaming_session(
                language=dict_lang,
                custom_vocabulary=custom_vocab,
            )
            if session is None:
                return

            while not stop_evt.is_set():
                pcm = self.audio.drain_new_pcm16k()
                if pcm.size > 0:
                    live_txt = session.push(pcm)
                    if live_txt and live_txt != displayed:
                        apply_live_text_diff(displayed, live_txt, target_hwnd=self.target_window_hwnd)
                        displayed = live_txt
                stop_evt.wait(0.11)

            # Drain any final audio captured right before F8 stop, then close mic stream
            tail_pcm = self.audio.drain_new_pcm16k()
            self.audio.stop_recording()
            if tail_pcm.size > 0:
                session.push(tail_pcm)

            final_txt = session.finish()
            if clean_disf and final_txt:
                final_txt = clean_speech_disfluencies(final_txt)

            if final_txt:
                has_text = True
                final_with_space = final_txt if final_txt.endswith(" ") else (final_txt + " ")
                if final_with_space != displayed:
                    apply_live_text_diff(displayed, final_with_space, target_hwnd=self.target_window_hwnd)
                    displayed = final_with_space
                logger.info("TinyASR live streamed %d chars (lang=%s)", len(final_txt), session.detected_lang)
                if hasattr(self, "clipboard_history") and self.clipboard_history:
                    self.clipboard_history.add_item(final_txt.strip())
            elif displayed:
                # Clear transient partial if final result was empty
                apply_live_text_diff(displayed, "", target_hwnd=self.target_window_hwnd)
        except Exception as e:
            logger.exception("Error in TinyASR live streaming worker: %s", e)
            try:
                self.audio.stop_recording()
            except Exception:
                pass
        finally:
            if session is not None:
                try:
                    session.finish()
                except Exception:
                    pass
            self.is_processing = False
            if has_text:
                self._post_ui(lambda: (self._set_all_states("done"), self.widget.root.after(450, self._finish_to_idle)))
            else:
                self._post_ui(self._finish_to_idle)

    def _finish_to_idle(self):
        self._set_all_states("idle")
        if not self.config.get("always_show_widget", False) and not self.is_recording and not self.is_processing:
            self.widget.hide_widget()

    def _process_audio_worker(self, wav_bytes):
        has_text = False
        try:
            if wav_bytes and len(wav_bytes) > 0:
                clean_disf = self.config.get("clean_disfluencies", True)
                dict_lang = self.config.get("language", "auto")
                custom_vocab = self.config.get("custom_vocabulary", "")
                text = self.transcriber.transcribe(
                    wav_bytes,
                    language=dict_lang,
                    custom_vocabulary=custom_vocab,
                    clean_disfluencies=clean_disf,
                )
                if text:
                    has_text = True
                    logger.info("Transcribed %d chars", len(text))
                    typing_mode = self.config.get("typing_mode", "paste")
                    restore_clip = self.config.get("restore_clipboard", True)
                    if hasattr(self, "clipboard_history") and self.clipboard_history:
                        self.clipboard_history.suppress_briefly(1.2)
                    type_text_into_target(
                        text,
                        target_hwnd=self.target_window_hwnd,
                        mode=typing_mode,
                        restore_clipboard=restore_clip,
                    )
                    if hasattr(self, "clipboard_history") and self.clipboard_history:
                        self.clipboard_history.record_dictated_text(text, target_hwnd=self.target_window_hwnd)
        except Exception as e:
            logger.exception("Error processing audio: %s", e)
        finally:
            self.is_processing = False
            if has_text:
                self._post_ui(lambda: (self._set_all_states("done"), self.widget.root.after(600, self._finish_to_idle)))
            else:
                self._post_ui(self._finish_to_idle)

    def exit_app(self):
        try:
            self.tray.stop()
            self.hotkey.stop()
            if hasattr(self, "clipboard_history") and self.clipboard_history:
                self.clipboard_history.stop()
            if hasattr(self, "layout_switcher") and self.layout_switcher:
                self.layout_switcher.stop()
            self.audio.close()
            self.single_instance.release()
            self.widget.destroy()
        finally:
            sys.exit(0)

    def run(self):
        self.widget.root.mainloop()


def run_cuda_installer_gui():
    """Standalone progress UI invoked by ISayType_Setup.exe --install-cuda."""
    import tkinter as tk
    from tkinter import ttk
    from i18n import set_ui_language, get_ui_language
    from cuda_installer import is_cuda_installed, install_cuda_runtime
    from transcriber import has_nvidia_cuda_gpu

    cfg = ConfigManager()
    if not has_nvidia_cuda_gpu():
        cfg.set("compute_device", "cpu")
        return
    if is_cuda_installed():
        cfg.set("compute_device", "cuda")
        return
    set_ui_language(cfg.get("ui_language", "auto"))
    is_ru = (get_ui_language() == "ru")

    root = tk.Tk()
    root.title("ISayType — NVIDIA CUDA")
    root.geometry("420x130")
    root.resizable(False, False)
    root.configure(bg="#18181C")

    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"+{(sw - 420) // 2}+{(sh - 130) // 2}")

    title = "Установка NVIDIA CUDA..." if is_ru else "Installing NVIDIA CUDA..."
    lbl_title = tk.Label(root, text=title, font=("Segoe UI Semibold", 10), fg="#EDEDF2", bg="#18181C")
    lbl_title.pack(anchor="w", padx=18, pady=(16, 4))

    lbl_sub = tk.Label(root, text="PyPI (nvidia-cublas-cu12, nvidia-cudnn-cu12)", font=("Segoe UI", 8), fg="#8A8C9E", bg="#18181C")
    lbl_sub.pack(anchor="w", padx=18, pady=(0, 10))

    bar = ttk.Progressbar(root, orient="horizontal", length=384, mode="determinate", maximum=100)
    bar.pack(padx=18, pady=(0, 10))

    def _on_prog(pct, msg):
        try:
            root.after(0, lambda: (bar.configure(value=pct), lbl_sub.configure(text=f"{pct}% · {msg}")))
        except Exception:
            pass

    def _worker():
        ok, msg = install_cuda_runtime(progress_callback=_on_prog)
        if ok:
            cfg.set("compute_device", "cuda")
        try:
            root.after(400, root.destroy)
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()
    root.mainloop()


if __name__ == "__main__":
    if "--install-cuda" in sys.argv:
        run_cuda_installer_gui()
        sys.exit(0)
    app = WhisperDictationApp()
    app.run()
