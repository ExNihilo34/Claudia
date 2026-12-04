"""Network guard for code that Triumvirate runs in its sandbox (tests and backtests).

Python imports this module automatically at start-up when its folder is on PYTHONPATH. It does
nothing unless the environment variable TRIUMVIRATE_NO_NET is set:

    TRIUMVIRATE_NO_NET=block   non-loopback connections raise OSError("network disabled ...")
    TRIUMVIRATE_NO_NET=audit   connections are allowed but every non-loopback attempt is written
                               to the file named by TRIUMVIRATE_AUDIT_FILE (one JSON line each)

In both modes, opening a file named `.env` that lies outside the sandbox project folder is treated
the same way (blocked, or recorded). Loopback (127.x, ::1, localhost) is always allowed so tests can
use local servers.

This is an accident guard for a one-person tool, not a security boundary: code that is written to
misbehave can undo it. It fails open: an error inside the guard never fails a test run; only the
deliberate refusals in block mode raise. It catches the common case: a test or a backtest that falls through to a real
HTTP call, or a settings loader that reaches for the owner's real .env.
"""

from __future__ import annotations

import builtins
import io
import json
import os
import socket
import time

_MODE = os.environ.get("TRIUMVIRATE_NO_NET", "").strip().lower()

if _MODE in {"block", "audit"}:
    _AUDIT = os.environ.get("TRIUMVIRATE_AUDIT_FILE", "")
    _PROJECT = os.path.realpath(os.environ.get("PYTHONPATH", "").split(os.pathsep)[-1] or os.getcwd())
    _LOOPBACK = {"localhost", "127.0.0.1", "::1", "0.0.0.0", "", None}

    def _record(kind: str, target: str) -> None:
        if not _AUDIT:
            return
        try:
            with open(_AUDIT, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind,
                                     "target": target, "pid": os.getpid(), "mode": _MODE}) + "\n")
        except OSError:
            pass

    def _is_loopback(host) -> bool:
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        if host in _LOOPBACK:
            return True
        host = str(host)
        return host.startswith("127.") or host.lower() in {"localhost", "localhost.localdomain"}

    def _host_of(address) -> str:
        if isinstance(address, (tuple, list)) and address:
            return str(address[0])
        if isinstance(address, (str, bytes)):          # AF_UNIX path
            return "unix-socket"
        return str(address)

    def _guard(kind: str, host) -> None:
        # Fail open: a fault inside the guard itself must never fail a test run (it would look like
        # the model's code failed). Only the deliberate refusal below is allowed to raise.
        try:
            if _is_loopback(host) or host == "unix-socket":
                return
            _record(kind, str(host))
            blocked = _MODE == "block"
        except Exception:  # noqa: BLE001
            return
        if blocked:
            raise OSError(f"network disabled during Triumvirate tests: {kind} to {host!s}. "
                          "Tests must mock every external service (see the agent conventions).")

    _orig_connect = socket.socket.connect
    _orig_connect_ex = socket.socket.connect_ex
    _orig_create_connection = socket.create_connection
    _orig_getaddrinfo = socket.getaddrinfo

    def _connect(self, address):
        _guard("connect", _host_of(address))
        return _orig_connect(self, address)

    def _connect_ex(self, address):
        _guard("connect_ex", _host_of(address))
        return _orig_connect_ex(self, address)

    def _create_connection(address, *args, **kwargs):
        _guard("create_connection", _host_of(address))
        return _orig_create_connection(address, *args, **kwargs)

    def _getaddrinfo(host, *args, **kwargs):
        _guard("getaddrinfo", host)
        return _orig_getaddrinfo(host, *args, **kwargs)

    socket.socket.connect = _connect          # type: ignore[method-assign]
    socket.socket.connect_ex = _connect_ex    # type: ignore[method-assign]
    socket.create_connection = _create_connection
    socket.getaddrinfo = _getaddrinfo

    _orig_open = builtins.open
    _orig_io_open = io.open

    def _check_env(file):
        refuse = ""
        try:
            name = os.fspath(file) if not isinstance(file, int) else None
            if isinstance(name, (str, bytes)):
                text = name.decode("utf-8", "replace") if isinstance(name, bytes) else name
                if os.path.normcase(os.path.basename(text)) == ".env":
                    real = os.path.realpath(text)
                    proj = os.path.normcase(_PROJECT)
                    if not os.path.normcase(real).startswith(proj + os.sep) and \
                            os.path.normcase(real) != os.path.join(proj, ".env"):
                        _record("open_env_outside_project", real)
                        if _MODE == "block":
                            refuse = real
        except Exception:  # noqa: BLE001  (fail open: see _guard)
            refuse = ""
        if refuse:
            raise OSError(f"reading {refuse} is not allowed during Triumvirate tests "
                          "(settings for tests must come from the project's own .env.example "
                          "or from mocks)")
    def _open(file, *args, **kwargs):
        _check_env(file)
        return _orig_open(file, *args, **kwargs)

    def _io_open(file, *args, **kwargs):
        _check_env(file)
        return _orig_io_open(file, *args, **kwargs)

    builtins.open = _open  # type: ignore[assignment]
    io.open = _io_open  # pathlib uses io.open, not builtins.open
