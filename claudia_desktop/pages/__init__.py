"""The places in the side bar. Each page shows a snapshot; none of them reads files on the window's thread."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core import Snapshot
from ..theme import T
from ..widgets import label

if TYPE_CHECKING:
    from ..window import Window


class Page(QWidget):
    key = ""
    title = ""
    icon = ""
    live = True                       # redrawn with every snapshot while it is on screen

    def __init__(self, app: "Window"):
        super().__init__()
        self.app = app
        self.setObjectName("page")
        self.setAccessibleName(self.title)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(T.px(22), T.px(18), T.px(22), T.px(18))
        self.lay.setSpacing(T.px(12))
        self.head = QHBoxLayout()
        self.head.setSpacing(T.px(10))
        self.heading: QLabel = label(self.title, "title", wrap=False)
        self.sub: QLabel = label("", "muted")
        self.head.addWidget(self.heading, 1)
        top = QVBoxLayout()
        top.setSpacing(T.px(2))
        top.addLayout(self.head)
        top.addWidget(self.sub)
        self.lay.addLayout(top)
        self.build()

    def build(self) -> None:
        raise NotImplementedError

    def show_snapshot(self, s: Snapshot) -> None:
        """Draw the newest snapshot. Called only when it changed or the page was just opened."""

    def opened(self) -> None:
        """The page came on screen."""

    def open_item(self, key: str) -> None:
        """Show one thing on the page (from the Needs you list or the command palette)."""

    def find(self) -> None:
        """Ctrl+F: put the cursor in the page's search field, where it has one."""

    def leave_ok(self) -> bool:
        """False keeps the window open (unsaved work the owner wants to keep)."""
        return True
