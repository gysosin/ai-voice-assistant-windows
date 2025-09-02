from __future__ import annotations

import json
import os
from dataclasses import dataclass, asdict
from typing import Optional
from dotenv import load_dotenv


APP_DIR_NAME = "ai-voice-assistant"
CONFIG_FILE_NAME = "config.json"


def _appdata_dir() -> str:
    appdata = os.getenv("APPDATA")
    if appdata:
        return os.path.join(appdata, APP_DIR_NAME)
    # Fallback for non-Windows
    home = os.path.expanduser("~")
    return os.path.join(home, ".config", APP_DIR_NAME)


def _config_path() -> str:
    return os.path.join(_appdata_dir(), CONFIG_FILE_NAME)


@dataclass
class AppSettings:
    api_key: Optional[str] = None
    model: str = "llama-3.1-mini"
    temperature: float = 0.2
    max_tokens: Optional[int] = None
    system_prompt: str = ""

    @staticmethod
    def load(prefer_config: bool = True) -> "AppSettings":
        # Load .env into process env (non-destructive)
        try:
            load_dotenv(override=False)
        except Exception:
            pass

        # Start with env defaults
        api_key = os.getenv("PERPLEXITY_API_KEY") or None
        model = os.getenv("PPLX_MODEL", "llama-3.1-mini")
        temp_env = os.getenv("PPLX_TEMPERATURE")
        mt_env = os.getenv("PPLX_MAX_TOKENS")
        system_prompt = os.getenv(
            "PPLX_SYSTEM_PROMPT",
            "You are a helpful Windows desktop assistant. Be concise and accurate.",
        )

        try:
            temperature = float(temp_env) if temp_env not in (None, "") else 0.2
        except ValueError:
            temperature = 0.2
        try:
            max_tokens = int(mt_env) if mt_env not in (None, "") else None
        except ValueError:
            max_tokens = None

        # Overlay from config file if present and allowed
        path = _config_path()
        try:
            if prefer_config and os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Only override if value is provided (non-empty)
                ak = data.get("api_key")
                if ak not in (None, ""):
                    api_key = ak
                md = data.get("model")
                if md not in (None, ""):
                    model = md
                try:
                    tv = data.get("temperature")
                    if tv not in (None, ""):
                        temperature = float(tv)
                except (TypeError, ValueError):
                    pass
                mt = data.get("max_tokens")
                try:
                    if mt not in (None, ""):
                        max_tokens = int(mt)
                except (TypeError, ValueError):
                    pass
                sp = data.get("system_prompt")
                if sp not in (None, ""):
                    system_prompt = sp
        except Exception:
            # If config is malformed, fall back to env/defaults
            pass

        return AppSettings(
            api_key=api_key,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
        )

    def save(self) -> None:
        os.makedirs(_appdata_dir(), exist_ok=True)
        path = _config_path()
        data = asdict(self)
        # Do not write empty strings for optional ints
        if data.get("max_tokens") is None:
            data["max_tokens"] = None
        # Atomic-ish write
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)

    @staticmethod
    def config_path() -> str:
        return _config_path()
