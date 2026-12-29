import numpy as np
import sounddevice as sd
import threading
import io
import wave
from app_logger import get_logger

logger = get_logger("audio")

TARGET_SAMPLE_RATE = 16000


def _resample_audio(audio: np.ndarray, orig_sr: int, target_sr: int = TARGET_SAMPLE_RATE) -> np.ndarray:
    """
    Clean anti-aliased resampling to 16 kHz in pure NumPy (no scipy needed).
    Prevents muffled/garbled speech on laptop mic arrays (e.g. 48 kHz Intel Smart Sound).
    """
    if orig_sr == target_sr or audio.size == 0:
        return audio.astype(np.float32, copy=False)

    audio = audio.astype(np.float32, copy=False)

    # Anti-aliasing windowed-sinc low-pass filter when downsampling
    if orig_sr > target_sr:
        cutoff = 0.45 * (target_sr / float(orig_sr))  # normalized to orig_sr
        num_taps = 31
        n = np.arange(num_taps, dtype=np.float32) - (num_taps - 1) / 2.0
        sinc = 2.0 * cutoff * np.sinc(2.0 * cutoff * n)
        window = np.hanning(num_taps)
        kernel = (sinc * window).astype(np.float32)
        kernel /= np.sum(kernel)
        audio = np.convolve(audio, kernel, mode="same")

    orig_len = len(audio)
    target_len = max(1, int(round(orig_len * (target_sr / float(orig_sr)))))
    x_old = np.linspace(0.0, 1.0, num=orig_len, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


def _normalize_audio(audio: np.ndarray) -> np.ndarray:
    """
    Removes DC offset and applies safe auto-gain normalization for quiet laptop mics.
    Never amplifies pure silence into hiss.
    """
    if audio.size == 0:
        return audio

    audio = audio.astype(np.float32, copy=False)
    audio = audio - float(np.mean(audio))

    peak = float(np.max(np.abs(audio)))
    rms = float(np.sqrt(np.mean(np.square(audio))))
    logger.debug("Recorded audio stats before norm: len=%d samples (%.2fs), peak=%.4f, rms=%.4f",
                 len(audio), len(audio) / float(TARGET_SAMPLE_RATE), peak, rms)

    # Only boost if there is real signal above ultra-low noise floor
    if peak > 0.003 and peak < 0.75:
        gain = min(10.0, 0.75 / peak)
        audio = np.clip(audio * gain, -1.0, 1.0)
        logger.debug("Applied auto-gain %.2fx -> new peak=%.4f", gain, float(np.max(np.abs(audio))))

    return audio


class AudioRecorder:
    def __init__(self, sample_rate=TARGET_SAMPLE_RATE, device=None):
        self.sample_rate = sample_rate
        self.capture_rate = sample_rate
        self.capture_channels = 1
        self.device = device if device else None
        self.is_recording = False
        self.audio_chunks = []
        self._stream_cursor = 0
        self.last_rms = 0.0
        self.stream = None
        self.lock = threading.Lock()

    def _resolve_device(self):
        """
        Resolves device name or index to a valid PortAudio input device index and its native sample rate.
        """
        try:
            devices = sd.query_devices()
        except Exception as e:
            logger.error("Failed to query audio devices: %s", e)
            return None, self.sample_rate, 1

        chosen_idx = None
        if isinstance(self.device, int):
            if 0 <= self.device < len(devices) and devices[self.device].get("max_input_channels", 0) > 0:
                chosen_idx = self.device
        elif isinstance(self.device, str) and self.device.strip():
            target_name = self.device.strip()
            for idx, d in enumerate(devices):
                if d.get("max_input_channels", 0) > 0 and d.get("name") == target_name:
                    chosen_idx = idx
                    break
            if chosen_idx is None:
                logger.warning("Saved microphone '%s' not found, falling back to system default.", target_name)

        if chosen_idx is None:
            try:
                default_in = sd.default.device[0]
                if default_in is not None and int(default_in) >= 0:
                    chosen_idx = int(default_in)
            except Exception:
                chosen_idx = None

        native_sr = TARGET_SAMPLE_RATE
        channels = 1
        if chosen_idx is not None and 0 <= chosen_idx < len(devices):
            info = devices[chosen_idx]
            try:
                sr = int(round(float(info.get("default_samplerate", TARGET_SAMPLE_RATE))))
                if sr in (8000, 16000, 22050, 32000, 44100, 48000, 96000):
                    native_sr = sr
            except Exception:
                pass
            max_ch = int(info.get("max_input_channels", 1))
            channels = 1 if max_ch >= 1 else 1
            logger.info("Resolved mic [%s] '%s' | native_sr=%d | max_ch=%d",
                        chosen_idx, info.get("name"), native_sr, max_ch)

        return chosen_idx, native_sr, channels

    def _open_stream(self):
        """Opens a fresh InputStream at the device's native sample rate (survives laptop sleep/BT changes)."""
        self._close_stream()
        dev_idx, native_sr, channels = self._resolve_device()

        # Try native rate first, then common fallbacks; try mono first, then stereo
        candidates = []
        for sr in (native_sr, 48000, 44100, 16000):
            if sr not in candidates:
                candidates.append(sr)

        for target_dev in (dev_idx, None):
            for sr in candidates:
                for ch in (channels, 2):
                    try:
                        stream = sd.InputStream(
                            samplerate=sr,
                            channels=ch,
                            dtype="float32",
                            device=target_dev,
                            callback=self._audio_callback
                        )
                        stream.start()
                        self.stream = stream
                        self.capture_rate = sr
                        self.capture_channels = ch
                        logger.info("Opened audio stream: dev=%s, sr=%d, ch=%d", target_dev, sr, ch)
                        return True
                    except Exception as e:
                        logger.debug("Stream open failed (dev=%s, sr=%d, ch=%d): %s", target_dev, sr, ch, e)
            if target_dev is None:
                break

        logger.error("Could not open any audio input stream!")
        self.stream = None
        return False

    def _close_stream(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception as e:
                logger.debug("Error closing audio stream: %s", e)
            self.stream = None

    def set_device(self, device):
        new_dev = device if device else None
        if self.device != new_dev:
            self.device = new_dev
            logger.info("Input device preference updated to: %s", self.device or "System Default")
            if self.is_recording:
                self._open_stream()

    def _audio_callback(self, indata, frames, time_info, status):
        if status:
            logger.debug("Audio callback status: %s", status)
        try:
            # Downmix to mono if opened in stereo
            if indata.ndim > 1 and indata.shape[1] > 1:
                mono = np.mean(indata, axis=1, dtype=np.float32)
            else:
                mono = indata.reshape(-1)
            rms = float(np.sqrt(np.mean(np.square(mono))))
            self.last_rms = rms
        except Exception:
            mono = indata.reshape(-1)
            self.last_rms = 0.0

        if self.is_recording:
            with self.lock:
                self.audio_chunks.append(mono.copy())

    def start_recording(self):
        with self.lock:
            self.audio_chunks.clear()
            self._stream_cursor = 0
            self.last_rms = 0.0
            self.is_recording = True
        ok = self._open_stream()
        if not ok:
            with self.lock:
                self.is_recording = False
        return ok

    def drain_new_pcm16k(self) -> np.ndarray:
        """Returns newly captured audio since last drain resampled to 16 kHz float32 (for live streaming)."""
        with self.lock:
            if self._stream_cursor >= len(self.audio_chunks):
                return np.empty(0, dtype=np.float32)
            new_chunks = self.audio_chunks[self._stream_cursor:]
            self._stream_cursor = len(self.audio_chunks)
            sr = self.capture_rate
        raw = np.concatenate(new_chunks, axis=0).astype(np.float32, copy=False)
        return _resample_audio(raw, sr, TARGET_SAMPLE_RATE)

    def stop_recording(self):
        with self.lock:
            self.is_recording = False
            chunks = list(self.audio_chunks)
            self.audio_chunks.clear()
            self.last_rms = 0.0

        self._close_stream()

        if not chunks:
            logger.warning("stop_recording: no audio chunks captured.")
            return None

        raw = np.concatenate(chunks, axis=0).astype(np.float32, copy=False)
        resampled = _resample_audio(raw, self.capture_rate, TARGET_SAMPLE_RATE)
        normalized = _normalize_audio(resampled)
        return normalized

    def to_wav_bytes(self, pcm_data: np.ndarray) -> bytes:
        if pcm_data is None or len(pcm_data) == 0:
            return b""
        if pcm_data.dtype in (np.float32, np.float64):
            clipped = np.clip(pcm_data, -1.0, 1.0)
            int16_data = (clipped * 32767).astype(np.int16)
        else:
            int16_data = pcm_data.astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(TARGET_SAMPLE_RATE)
            wf.writeframes(int16_data.tobytes())
        return buf.getvalue()

    def stop_recording_wav(self) -> bytes:
        data = self.stop_recording()
        if data is None:
            return b""
        return self.to_wav_bytes(data)

    def close(self):
        self.is_recording = False
        self._close_stream()
