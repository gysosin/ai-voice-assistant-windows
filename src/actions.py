import os
import subprocess
from typing import Optional, Tuple


def _expand(path: str) -> str:
    return os.path.expandvars(path)


def _candidate_paths_for(app_key: str) -> list[str]:
    local = os.getenv("LOCALAPPDATA", "")
    pf = os.getenv("ProgramFiles", r"C:\\Program Files")
    pf86 = os.getenv("ProgramFiles(x86)", r"C:\\Program Files (x86)")

    if app_key == "chrome":
        return [
            "chrome",
            os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(local or "", "Google", "Chrome", "Application", "chrome.exe"),
        ]
    if app_key == "edge":
        return [
            "msedge",
            os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
            os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        ]
    if app_key == "notepad":
        return ["notepad"]
    return []


def _exists_file(path: str) -> bool:
    try:
        return os.path.isfile(path)
    except Exception:
        return False


def _start_detached(target: str) -> None:
    # Prefer direct start if it's a path
    if _exists_file(target):
        os.startfile(target)  # type: ignore[attr-defined]
        return
    # Fallback: use cmd's start to resolve via PATH/App paths
    subprocess.Popen(
        ["cmd", "/c", "start", "", target],
        shell=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0),
    )


def open_app(app_key: str) -> Tuple[bool, str]:
    """Open a whitelisted Windows application by key.

    Returns (ok, message) describing the outcome.
    """
    app_key = app_key.lower().strip()
    candidates = _candidate_paths_for(app_key)
    if not candidates:
        return False, f"App not supported: {app_key}"

    # Prefer first existing path; else try the first token via start
    for c in candidates:
        c2 = _expand(c)
        if _exists_file(c2):
            try:
                _start_detached(c2)
                return True, f"Opened {app_key}"
            except Exception as e:
                return False, f"Failed to open {app_key}: {e}"

    # No concrete path found; try to start the first candidate name
    try:
        _start_detached(candidates[0])
        return True, f"Requested to open {app_key}"
    except Exception as e:
        return False, f"Failed to open {app_key}: {e}"


def open_path(path: str) -> Tuple[bool, str]:
    try:
        _start_detached(path)
        return True, f"Opened: {path}"
    except Exception as e:
        return False, f"Failed to open {path}: {e}"
