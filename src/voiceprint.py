from __future__ import annotations

import json
import os
from typing import Optional

import numpy as np
from python_speech_features import mfcc, delta, logfbank  # type: ignore


APP_DIR_NAME = "ai-voice-assistant"
VOICE_FILE = "voiceprint.json"


def _appdir() -> str:
    appdata = os.getenv("APPDATA")
    if appdata:
        return os.path.join(appdata, APP_DIR_NAME)
    return os.path.join(os.path.expanduser("~"), ".config", APP_DIR_NAME)


def _path() -> str:
    return os.path.join(_appdir(), VOICE_FILE)


def compute_embedding(audio: np.ndarray, sr: int) -> np.ndarray:
    """Compute a lightweight voice embedding from MFCC statistics.

    Returns a L2-normalized vector.
    """
    if audio.size == 0:
        return np.zeros((64,), dtype=np.float32)
    # Ensure mono float32
    x = audio.astype(np.float32)
    # Clip to reasonable amplitude
    x = np.clip(x, -1.0, 1.0)
    # Compute MFCCs
    try:
        mf = mfcc(x, sr, winlen=0.025, winstep=0.010, numcep=20, nfft=512)
        d1 = delta(mf, 2)
        fb = logfbank(x, sr, nfilt=26, nfft=512)
    except Exception:
        # Fallback: simple stats
        v = np.array([
            float(np.mean(np.abs(x))),
            float(np.std(x)),
            float(np.mean(x**2)),
        ], dtype=np.float32)
        return _l2norm(v)

    # Aggregate statistics: mean and std for each feature set
    vec = np.concatenate([
        mf.mean(axis=0), mf.std(axis=0),
        d1.mean(axis=0), d1.std(axis=0),
        fb.mean(axis=0), fb.std(axis=0),
    ]).astype(np.float32)
    return _l2norm(vec)


def _l2norm(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v) + 1e-8
    return v / n


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    if a.size == 0 or b.size == 0:
        return 0.0
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-8))


def load_voiceprint() -> Optional[np.ndarray]:
    try:
        path = _path()
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        emb = np.array(data.get("embedding", []), dtype=np.float32)
        if emb.size == 0:
            return None
        return _l2norm(emb)
    except Exception:
        return None


def save_voiceprint(emb: np.ndarray) -> None:
    os.makedirs(_appdir(), exist_ok=True)
    path = _path()
    data = {
        "embedding": [float(x) for x in emb.tolist()],
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)

