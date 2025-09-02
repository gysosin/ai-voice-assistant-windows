from __future__ import annotations

import io
import os
import queue
import threading
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np
import sounddevice as sd
import soundfile as sf


DEFAULT_SAMPLE_RATE = 16000


@dataclass
class SpeechConfig:
    provider: str = "local"  # "local" or "openai"
    whisper_model: str = "base.en"
    whisper_compute_type: str = "int8"  # int8 / int8_float16 / float16 / float32
    openai_api_key: Optional[str] = None


class AudioRecorder:
    def __init__(self, samplerate: int = DEFAULT_SAMPLE_RATE, channels: int = 1) -> None:
        self.samplerate = samplerate
        self.channels = channels
        self._stream: Optional[sd.InputStream] = None
        self._q: queue.Queue[np.ndarray] = queue.Queue()
        self._lock = threading.Lock()
        self._recording = False

    def _callback(self, indata, frames, time, status):  # type: ignore[no-untyped-def]
        if status:
            # We ignore status warnings to keep UX simple
            pass
        # Copy the frame to avoid referencing the shared buffer
        self._q.put(indata.copy())

    def start(self) -> None:
        with self._lock:
            if self._recording:
                return
            self._q = queue.Queue()
            self._stream = sd.InputStream(
                samplerate=self.samplerate,
                channels=self.channels,
                dtype="float32",
                callback=self._callback,
            )
            self._stream.start()
            self._recording = True

    def stop(self) -> Tuple[np.ndarray, int]:
        with self._lock:
            if not self._recording:
                return np.zeros((0,), dtype=np.float32), self.samplerate
            assert self._stream is not None
            self._stream.stop()
            self._stream.close()
            self._stream = None
            self._recording = False

        # Drain the queue to a single mono signal
        chunks = []
        while True:
            try:
                chunk = self._q.get_nowait()
            except queue.Empty:
                break
            chunks.append(chunk)
        if not chunks:
            return np.zeros((0,), dtype=np.float32), self.samplerate
        data = np.concatenate(chunks, axis=0)
        if data.ndim == 2 and data.shape[1] > 1:
            data = np.mean(data, axis=1)
        else:
            data = data.reshape(-1)
        return data.astype(np.float32), self.samplerate

    def is_recording(self) -> bool:
        with self._lock:
            return self._recording


class LocalWhisperTranscriber:
    def __init__(self, model_name: str = "base.en", compute_type: str = "int8") -> None:
        self.model_name = model_name
        self.compute_type = compute_type
        self._model = None
        self._lock = threading.Lock()

    def _ensure_model(self):
        with self._lock:
            if self._model is None:
                from faster_whisper import WhisperModel  # type: ignore

                self._model = WhisperModel(
                    self.model_name,
                    device="auto",
                    compute_type=self.compute_type,
                )

    def transcribe(self, audio: np.ndarray, samplerate: int) -> str:
        if audio.size == 0:
            return ""
        self._ensure_model()
        assert self._model is not None
        # faster-whisper expects float32 mono PCM at 16k; resampling is omitted for simplicity
        segments, info = self._model.transcribe(
            audio,
            beam_size=1,
            vad_filter=True,
            language="en",
        )
        texts = [seg.text for seg in segments]
        return " ".join(t.strip() for t in texts).strip()


class OpenAITranscriber:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def transcribe(self, audio: np.ndarray, samplerate: int) -> str:
        if audio.size == 0:
            return ""
        # Write to WAV in-memory
        buf = io.BytesIO()
        sf.write(buf, audio, samplerate, format="WAV")
        buf.seek(0)

        import requests

        url = "https://api.openai.com/v1/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        files = {
            "file": ("audio.wav", buf, "audio/wav"),
        }
        data = {"model": "whisper-1"}

        resp = requests.post(url, headers=headers, files=files, data=data, timeout=120)
        resp.raise_for_status()
        j = resp.json()
        return j.get("text", "").strip()


class SpeechRecognizer:
    def __init__(self, cfg: SpeechConfig) -> None:
        self.cfg = cfg
        self.recorder = AudioRecorder()
        self._local: Optional[LocalWhisperTranscriber] = None
        self._openai: Optional[OpenAITranscriber] = None

    def start(self) -> None:
        self.recorder.start()

    def transcribe_stop(self) -> str:
        audio, sr = self.recorder.stop()
        if self.cfg.provider.lower() == "local":
            if self._local is None:
                self._local = LocalWhisperTranscriber(
                    model_name=self.cfg.whisper_model,
                    compute_type=self.cfg.whisper_compute_type,
                )
            return self._local.transcribe(audio, sr)
        elif self.cfg.provider.lower() == "openai":
            if not self.cfg.openai_api_key:
                raise ValueError("OPENAI_API_KEY is not set for cloud STT provider")
            if self._openai is None:
                self._openai = OpenAITranscriber(self.cfg.openai_api_key)
            return self._openai.transcribe(audio, sr)
        else:
            raise ValueError(f"Unknown STT provider: {self.cfg.provider}")

    # Helper to transcribe an existing audio buffer according to provider
    def transcribe_array(self, audio: np.ndarray, samplerate: int) -> str:
        if self.cfg.provider.lower() == "local":
            if self._local is None:
                self._local = LocalWhisperTranscriber(
                    model_name=self.cfg.whisper_model,
                    compute_type=self.cfg.whisper_compute_type,
                )
            return self._local.transcribe(audio, samplerate)
        elif self.cfg.provider.lower() == "openai":
            if not self.cfg.openai_api_key:
                raise ValueError("OPENAI_API_KEY is not set for cloud STT provider")
            if self._openai is None:
                self._openai = OpenAITranscriber(self.cfg.openai_api_key)
            return self._openai.transcribe(audio, samplerate)
        else:
            raise ValueError(f"Unknown STT provider: {self.cfg.provider}")

    # Simple blocking capture for a fixed duration (seconds)
    def record_seconds(self, seconds: float, samplerate: int = DEFAULT_SAMPLE_RATE) -> tuple[np.ndarray, int]:
        frames = int(max(0.1, seconds) * samplerate)
        try:
            data = sd.rec(frames, samplerate=samplerate, channels=1, dtype="float32")
            sd.wait()
            data = data.reshape(-1)
            return data, samplerate
        except Exception:
            return np.zeros((0,), dtype=np.float32), samplerate
