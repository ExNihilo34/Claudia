"""Open Claudia's window.  python -m claudia app   (or claudia_app.bat)"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

MISSING = ("Claudia's window needs PySide6, which is not installed here.\n"
           "Run setup_and_test.bat once, or:  python -m pip install \"PySide6-Essentials>=6.8,<7\"")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m claudia app", description="Claudia's window: the fleet, proposals, the builder and settings.")
    p.add_argument("--home", type=Path, default=None, help="Claudia's folder (default: the one she runs from)")
    p.add_argument("--demo", action="store_true", help="a made-up fleet in a temporary folder; nothing real is read or changed")
    p.add_argument("--page", default="", help="open on this page: fleet, ask, proposals, builder, history, spending, logs, tools, settings")
    p.add_argument("--mock", action="store_true", help="the builder only practises: no AI model is called")
    p.add_argument("--builder-config", type=Path, default=None, help="another triumvirate.toml")
    return p


def _log(home: Path, windows: list | None = None) -> None:
    """Writes to claudia_app.log. An error that nobody expected is written there too, and the window (once there is one) says so."""
    try:
        (home / "logs").mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(home / "logs" / "claudia_app.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(h)
        logging.getLogger().setLevel(logging.INFO)
    except OSError:
        pass

    from .worker import gone

    def hook(kind, value, trace):
        logging.getLogger("claudia_desktop").error("unexpected error in the window", exc_info=(kind, value, trace))
        if sys.__stderr__:
            sys.__excepthook__(kind, value, trace)
        for w in (windows or [])[-1:]:
            if issubclass(kind, Exception) and not gone(value):
                from PySide6.QtCore import QTimer
                QTimer.singleShot(0, w, w.went_wrong)
    sys.excepthook = hook


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        from PySide6.QtNetwork import QLocalServer, QLocalSocket
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print(MISSING, file=sys.stderr)
        return 2
    engine = None
    if args.demo:
        from . import demo
        home = demo.temporary()
        engine = demo.Engine(home).start()
    else:
        from .core import home_default
        home = (args.home or home_default()).resolve()
        if not home.is_dir():
            print(f"There is no folder {home}.", file=sys.stderr)
            return 2
    os.environ["CLAUDIA_HOME"] = str(home)
    windows: list = []
    _log(home, windows)
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Claudia.App")        # her own icon on the task bar
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Claudia")
    app.setApplicationDisplayName("Claudia")

    # One window per home: a second start brings the first one to the front.
    name = "claudia-app-" + hashlib.sha256(str(home).lower().encode()).hexdigest()[:16]
    knock = QLocalSocket()
    knock.connectToServer(name)
    if knock.waitForConnected(300):
        if sys.platform == "win32":                # Windows lets a window come to the front only with the leave of the program in front
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        knock.write((args.page or "show").encode())
        knock.waitForBytesWritten(300)
        return 0

    from . import core, theme
    from .icons import app_icon
    from .window import Window
    ui = core.load_ui_state(home)
    theme.apply(app, ui.get("theme", "system"), ui.get("size", 100), ui.get("motion", True))
    app.setWindowIcon(app_icon())
    window = Window(home, demo=args.demo, mock=args.mock, page=args.page, builder_config=args.builder_config)
    windows.append(window)
    QLocalServer.removeServer(name)
    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(name)

    def called() -> None:
        s = server.nextPendingConnection()
        s.waitForReadyRead(300)
        page = bytes(s.readAll().data()).decode("utf-8", "ignore")
        if page in window.pages:
            window.go(page)
        window.setWindowState(window.windowState() & ~window.windowState().WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()
    server.newConnection.connect(called)
    app.styleHints().colorSchemeChanged.connect(lambda _: window.set_look(theme="system") if window.ui.get("theme", "system") == "system" else None)
    try:                                       # Windows' contrast themes can be switched on while she is open (Qt 6.10 tells)
        hints = app.styleHints()
        eyes = hints.accessibility()
        eyes.contrastPreferenceChanged.connect(lambda _: window.set_look(theme="system") if window.ui.get("theme", "system") == "system" else None)
    except (AttributeError, RuntimeError):
        pass
    window.show()
    code = app.exec()
    if engine:
        engine.stop()
        import shutil
        shutil.rmtree(home.parent.parent, ignore_errors=True)
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
