"""Putting a finished file in the place of the old one, also on Windows while somebody reads it. 4.24.0. Standard library only.

Windows refuses to replace a file that another program has open, if only for a thousandth of a second (Linux and macOS do
not). Claudia writes her records while the window, Fleet Apps and Pocket read them every few seconds, so sooner or later
a record was refused: a decision not written down, a build marked as still running. Waiting a moment is all it takes.
"""

from __future__ import annotations

import json
import os
import time
import tomllib
from pathlib import Path
from typing import Any

TRIES = 10
WAIT_S = 0.02                      # and a little longer every time: about one second in all


def swap(tmp: Path | str, path: Path | str) -> None:
    """os.replace that waits for a reader to finish. Raises the PermissionError when the file stays taken."""
    for n in range(1, TRIES + 1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if n == TRIES:
                raise
            time.sleep(WAIT_S * n)


def read(path: Path | str, encoding: str = "utf-8", errors: str = "strict") -> str:
    """The whole text of a file that may be replaced at this very moment."""
    for n in range(1, 5):
        try:
            return Path(path).read_text(encoding=encoding, errors=errors)
        except PermissionError:
            if n == 4 or Path(path).is_dir():
                raise
            time.sleep(WAIT_S * n)
    raise AssertionError("unreachable")


def decode(raw: bytes) -> str:
    """The text of a settings file, whichever Windows program saved it: PowerShell writes UTF-16, Notepad may put a mark in front.
    Raises UnicodeDecodeError (a ValueError) for something that is not text."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def text(path: Path | str) -> str:
    """Like read, for a file that people edit too."""
    for n in range(1, 5):
        try:
            return decode(Path(path).read_bytes())
        except PermissionError:
            if n == 4 or Path(path).is_dir():
                raise
            time.sleep(WAIT_S * n)
    raise AssertionError("unreachable")


def toml(path: Path | str) -> dict:
    """A TOML file. ValueError when it is not one (that includes a file that is not text), OSError when it cannot be read."""
    return tomllib.loads(text(path))


def is_dir(path: Path) -> bool:
    """Path.is_dir that answers "no" for a name that cannot exist, as a damaged CURRENT file may hold one."""
    try:
        return path.is_dir()
    except (OSError, ValueError):
        return False


def loads(raw: str | bytes) -> Any:
    """json.loads for what other programs wrote. Python reads and writes NaN, which is no JSON and no number: here it is "nothing"."""
    return json.loads(raw, parse_constant=lambda _name: None)
