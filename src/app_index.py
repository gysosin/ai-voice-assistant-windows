from __future__ import annotations

import os
import re
import sqlite3
import time
import difflib
from typing import Iterable, List, Optional, Tuple

try:
    import winreg  # type: ignore
except ImportError:  # Non-Windows fallback
    winreg = None  # type: ignore


APP_DIR_NAME = "ai-voice-assistant"
DB_FILE_NAME = "apps.sqlite"


def _appdata_dir() -> str:
    appdata = os.getenv("APPDATA")
    if appdata:
        return os.path.join(appdata, APP_DIR_NAME)
    home = os.path.expanduser("~")
    return os.path.join(home, ".config", APP_DIR_NAME)


def db_path() -> str:
    return os.path.join(_appdata_dir(), DB_FILE_NAME)


def _connect() -> sqlite3.Connection:
    os.makedirs(_appdata_dir(), exist_ok=True)
    conn = sqlite3.connect(db_path())
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS apps (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            display_name TEXT NOT NULL,
            exe_path TEXT NOT NULL,
            version TEXT,
            source TEXT NOT NULL,
            last_seen INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_apps_name ON apps(name);
        CREATE INDEX IF NOT EXISTS idx_apps_display ON apps(display_name);
        CREATE UNIQUE INDEX IF NOT EXISTS uq_apps_unique ON apps(name, exe_path);
        """
    )


def _now() -> int:
    return int(time.time())


def _norm_name(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip()).lower()


def _extract_exe_from_display_icon(val: str) -> Optional[str]:
    # Examples: "C:\\Path\\app.exe,0" or '"C:\\Path with space\\app.exe" --args'
    if not val:
        return None
    v = val.strip()
    # Strip trailing ,N
    m = re.match(r"^\s*\"?(.*?\.exe)\"?(?:,\d+)?(?:\s.*)?$", v, flags=re.IGNORECASE)
    if m:
        path = m.group(1)
        return path
    return None


def _iter_uninstall_keys() -> Iterable[Tuple[object, str]]:  # type: ignore[override]
    if winreg is None:
        return []  # type: ignore[return-value]
    roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as k:
                i = 0
                while True:
                    try:
                        name = winreg.EnumKey(k, i)
                    except OSError:
                        break
                    i += 1
                    yield (hive, f"{subkey}\\{name}")
        except OSError:
            continue


def _read_string_value(hive: object, subkey: str, value: str) -> Optional[str]:  # type: ignore[override]
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(hive, subkey) as k:
            data, typ = winreg.QueryValueEx(k, value)
            if typ in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                return str(data)
    except OSError:
        return None
    return None


def scan_registry() -> List[Tuple[str, str, Optional[str]]]:
    """Return list of (display_name, exe_path, version) for installed apps.

    Uses Windows Uninstall registry keys; fast and no external deps.
    """
    results: List[Tuple[str, str, Optional[str]]] = []
    for hive, sub in _iter_uninstall_keys():
        dn = _read_string_value(hive, sub, "DisplayName")
        if not dn:
            continue
        # Prefer DisplayIcon, else InstallLocation
        icon = _read_string_value(hive, sub, "DisplayIcon") or ""
        exe = _extract_exe_from_display_icon(icon) or ""
        if not exe:
            inst = _read_string_value(hive, sub, "InstallLocation") or ""
            # Try the directory's typical exe (folder name)
            if inst:
                # Heuristic: if folder contains a .exe with similar name, pick it
                try:
                    base = os.path.basename(inst.rstrip("\\/"))
                    candidates = [
                        os.path.join(inst, base + ".exe"),
                        os.path.join(inst, base.replace(" ", "").lower() + ".exe"),
                    ]
                    for c in candidates:
                        if os.path.isfile(c):
                            exe = c
                            break
                except Exception:
                    pass
        version = _read_string_value(hive, sub, "DisplayVersion")
        if exe and os.path.isfile(exe):
            results.append((dn, exe, version))
    return results


def refresh_index() -> int:
    """Refresh the apps index from registry; returns upserted row count."""
    items = scan_registry()
    if not items:
        return 0
    conn = _connect()
    now = _now()
    upserts = 0
    with conn:
        for display_name, exe_path, version in items:
            name = _norm_name(display_name)
            conn.execute(
                """
                INSERT INTO apps(name, display_name, exe_path, version, source, last_seen)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(name, exe_path) DO UPDATE SET
                  display_name=excluded.display_name,
                  version=excluded.version,
                  last_seen=excluded.last_seen,
                  source=excluded.source
                """,
                (name, display_name, exe_path, version, "registry", now),
            )
            upserts += 1
    return upserts


def search_best(query: str) -> Optional[Tuple[int, str, str, str]]:
    """Return best matching app (id, name, display_name, exe_path) for query."""
    q = _norm_name(query)
    conn = _connect()
    c = conn.cursor()
    # Try exact token match by name
    c.execute(
        "SELECT id,name,display_name,exe_path FROM apps WHERE name = ? ORDER BY last_seen DESC LIMIT 1",
        (q,),
    )
    row = c.fetchone()
    if row:
        return row  # type: ignore[return-value]
    # Prefix match
    c.execute(
        "SELECT id,name,display_name,exe_path FROM apps WHERE name LIKE ? ORDER BY last_seen DESC LIMIT 1",
        (q + "%",),
    )
    row = c.fetchone()
    if row:
        return row  # type: ignore[return-value]
    # Substring match on display_name
    c.execute(
        "SELECT id,name,display_name,exe_path FROM apps WHERE display_name LIKE ? ORDER BY last_seen DESC LIMIT 1",
        ("%" + query + "%",),
    )
    row = c.fetchone()
    if row:
        return row  # type: ignore[return-value]
    # Tokenized fallback: split query words and require all tokens
    tokens = [t for t in re.split(r"\W+", q) if t]
    sql = "SELECT id,name,display_name,exe_path FROM apps"
    params: List[str] = []
    where = []
    for t in tokens:
        where.append("name LIKE ?")
        params.append("%" + t + "%")
    if where:
        sql += " WHERE " + " AND ".join(where) + " ORDER BY last_seen DESC LIMIT 1"
        c.execute(sql, params)
        row = c.fetchone()
        if row:
            return row  # type: ignore[return-value]
    return None


def suggest(query: str, limit: int = 3) -> List[Tuple[int, str, str, str]]:
    """Return up to `limit` likely matches (id, name, display_name, exe_path).

    Uses LIKE to shortlist, then ranks via difflib similarity on normalized names.
    """
    q = _norm_name(query)
    conn = _connect()
    c = conn.cursor()
    shortlist: List[Tuple[int, str, str, str]] = []
    # shortlist by LIKE on name/display_name
    try:
        c.execute(
            "SELECT id,name,display_name,exe_path FROM apps WHERE name LIKE ? OR display_name LIKE ? LIMIT 200",
            ("%" + q + "%", "%" + query + "%"),
        )
        shortlist = c.fetchall()  # type: ignore[assignment]
    except Exception:
        shortlist = []
    if not shortlist:
        # Fallback: take recent subset
        c.execute(
            "SELECT id,name,display_name,exe_path FROM apps ORDER BY last_seen DESC LIMIT 200"
        )
        shortlist = c.fetchall()  # type: ignore[assignment]

    def score(row: Tuple[int, str, str, str]) -> float:
        _, name, disp, _ = row
        n1 = _norm_name(name)
        n2 = _norm_name(disp)
        return max(
            difflib.SequenceMatcher(None, q, n1).ratio(),
            difflib.SequenceMatcher(None, q, n2).ratio(),
        )

    ranked = sorted(shortlist, key=score, reverse=True)
    return ranked[:limit]


def all_count() -> int:
    conn = _connect()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM apps")
    n = c.fetchone()[0]
    return int(n)
