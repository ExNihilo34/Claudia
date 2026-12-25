"""Only one Claudia at a time, and a way for her to restart herself. 4.45.0. Standard library only.

Two Claudias answer every message twice, and the second one forgets the build that the first is in the middle of. Nothing
stood in the way of that: a double click on her start file was enough, and "Restart Claudia" itself did it, because it
started a new one and left the old one running.

Now the running Claudia holds `logs/claudia.lock`. The lock belongs to the process: it is gone the moment she is, however
she ended, so there is never a forgotten one to clean up. To restart, she first lets the code that would start show that
it can, and only then ends; start_claudia.bat starts her again in the same window when she ends with AGAIN.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

FILE = "claudia.lock"
AGAIN = 75                      # the exit code that asks the start file for another round
ALREADY = 3                     # another Claudia is running for this folder
WAIT_S = 3.0                    # for the window, which looks at the lock now and then
HANDOVER_S = 60.0               # for an older one that is just ending
TRIAL_S = 60.0
_AT = 1 << 30                   # Windows locks a byte, and nobody can read a locked byte: one far behind the text
_BUSY = {errno.EACCES, errno.EAGAIN, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)} | ({0} if os.name == "nt" else set())     # 0: Wine names no reason


class Already(Exception):
    """Another Claudia runs for this folder."""


class Held:
    def __init__(self, fd: int | None):
        self.fd = fd

    def close(self) -> None:
        fd, self.fd = self.fd, None
        if fd is not None:
            os.close(fd)                        # and with it the lock


def _path(home: Path) -> Path:
    return Path(home) / "logs" / FILE


def _lock(fd: int) -> None:
    """Raises OSError at once when somebody else has it."""
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, _AT, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def read(home: Path) -> dict:
    """What the holder wrote about itself: {"pid", "since", "version"}."""
    try:
        data = json.loads(_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def hold(home: Path, version: str = "", wait_s: float | None = None, *, sleep: Callable[[float], None] = time.sleep) -> Held:
    """Be the only one. Raises Already when another one is and stays. A disk that knows no locks is no reason not to start."""
    if wait_s is None:
        wait_s = HANDOVER_S if os.environ.pop("CLAUDIA_WAIT", "") else WAIT_S
    path, until = _path(home), time.monotonic() + wait_s
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        log.warning("no lock file (%s): nothing keeps a second Claudia from starting", exc)
        return Held(None)
    while True:
        try:
            _lock(fd)
            break
        except OSError as exc:
            if exc.errno not in _BUSY:
                log.warning("this disk knows no locks (%s): nothing keeps a second Claudia from starting", exc)
                break
            if time.monotonic() >= until:
                os.close(fd)
                who = read(home).get("pid")
                raise Already(f"Claudia is already running for this folder{f' (process {who})' if who else ''}. This one was not started.") from None
            sleep(0.2)
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"pid": os.getpid(), "since": datetime.now(timezone.utc).isoformat(), "version": version}).encode())
    except OSError as exc:
        log.warning("could not write %s: %s", path, exc)
    return Held(fd)


def ended(home: Path, pid: Any) -> bool:
    """Has the Claudia with this process number surely ended? False also means "not known", for instance for one before 4.45.0."""
    if not pid or read(home).get("pid") != pid:
        return False
    try:
        fd = os.open(_path(home), os.O_RDWR)
    except OSError:
        return False
    try:
        _lock(fd)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


# ------------------------------------------------------------------------------------------------ restarting herself
def code_folder(home: Path) -> Path:
    """The folder whose code the start file would run now: the one that CURRENT names, or the one this code is in."""
    from . import files, fleet
    code = Path(fleet.resolve_current(Path(home)))
    return code if files.is_dir(code / "claudia") else Path(__file__).resolve().parents[1]


def trial(home: Path, code: Path | None = None, *, run: Callable[..., Any] = subprocess.run) -> str:
    """Can that code start? It loads everything and ends again; it writes and sends nothing. "" when it can, otherwise why not."""
    code = Path(code) if code else code_folder(home)
    venv = code / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = str(venv) if venv.is_file() else sys.executable
    from .config import agent_env                       # without what her .env set, so that a changed .env counts
    env = {**agent_env(), "CLAUDIA_HOME": str(home), "PYTHONIOENCODING": "utf-8"}
    args = ["-m", "claudia", "bot", "--check"] if (code / "claudia" / "one.py").is_file() else ["-c", "import claudia.bot, claudia.commands"]
    try:
        got = run([python, *args], cwd=str(code), env=env, capture_output=True, text=True, encoding="utf-8",
                  errors="replace", timeout=TRIAL_S, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return f"it was not ready after {TRIAL_S:.0f} seconds"
    except OSError as exc:
        return f"it could not be started ({exc})"
    if got.returncode == 0:
        return ""
    from .safety import redact
    lines = [x.strip() for x in ((got.stderr or "") + "\n" + (got.stdout or "")).splitlines() if x.strip()]
    return redact(lines[-1])[:300] if lines else f"it ended with code {got.returncode}"


def start_file(home: Path) -> Path | None:
    return next((p for p in (Path(home) / "start_claudia.bat", Path(__file__).resolve().parents[1] / "start_claudia.bat") if p.is_file()), None)


def own_window(bat: Path, env: dict[str, str] | None = None, popen: Callable[..., Any] | None = None) -> None:
    """Windows: run a .bat in a window of its own, as a double click would. Not with `start`: it takes a title only in
    quotes, and Python writes quotes only round words with a space, so `start Claudia ...` looked for a program "Claudia"."""
    from .config import agent_env
    (popen or subprocess.Popen)(f'cmd /s /c "".\\{Path(bat).name}""', cwd=str(Path(bat).parent), env=agent_env() if env is None else env,
                                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))


def can_return(home: Path) -> bool:
    """Is there somebody who starts her again after she ends?"""
    return os.environ.get("CLAUDIA_LAUNCHER") == "2" or os.name != "nt" or start_file(home) is not None


def again(home: Path) -> int:
    """The very last thing she does (the lock is already free). Returns the exit code, or never returns."""
    if os.environ.get("CLAUDIA_LAUNCHER") == "2":                   # the start file goes round once more, in the same window
        return AGAIN
    from .config import agent_env
    if os.name != "nt":
        os.chdir(code_folder(home))
        os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], agent_env())
    own_window(start_file(home), {**agent_env(), "CLAUDIA_WAIT": "1"})
    return 0
