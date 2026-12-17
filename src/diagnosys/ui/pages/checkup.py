"""The one-click checkup card shown at the top of Home."""

from __future__ import annotations

import os
import platform

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from diagnosys.diagnostics.checkup import ACT, OK, WATCH, Checkup, Finding, as_text
from diagnosys.ui.components import MetricCard

_BADGES = {ACT: ("FIX NOW", "PillError"), WATCH: ("WORTH A LOOK", "PillWarning"), OK: ("OK", "PillGood")}
_ACTIONS = {"tasks": "Open Task Manager", "storage": "Free up space", "startup": "Startup apps"}


def open_system_tool(action: str) -> bool:
    """Open a Windows tool so the user decides what to change; nothing is altered here."""
    if action == "tasks":
        try:
            os.startfile("taskmgr.exe")
            return True
        except OSError:
            return False
    target = {"storage": "ms-settings:storagesense", "startup": "ms-settings:startupapps"}[action]
    return QDesktopServices.openUrl(QUrl(target))


class CheckupCard(MetricCard):
    def __init__(self, on_run, parent: QWidget | None = None):
        super().__init__("Quick checkup", parent)
        self.result: Checkup | None = None

        top = QHBoxLayout()
        self.headline = QLabel("Is something off with your PC?")
        self.headline.setObjectName("PageTitle")
        self.headline.setWordWrap(True)
        top.addWidget(self.headline, 1)
        self.copy_button = QPushButton("Copy summary")
        self.copy_button.setVisible(False)
        self.copy_button.clicked.connect(self._copy)
        top.addWidget(self.copy_button)
        self.run_button = QPushButton("Check my PC", objectName="PrimaryButton")
        self.run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_button.clicked.connect(lambda: on_run())
        top.addWidget(self.run_button)
        self.content.addLayout(top)

        self.results = QVBoxLayout()
        self.results.setSpacing(8)
        self.content.addLayout(self.results)

    def set_running(self, running: bool) -> None:
        self.run_button.setEnabled(not running)
        self.run_button.setText("Checking…" if running else "Check again")

    def show_result(self, result: Checkup) -> None:
        self.result = result
        self.headline.setText(result.headline)
        self.copy_button.setText("Copy summary")
        self.copy_button.setVisible(True)
        while self.results.count():
            widget = self.results.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for finding in result.findings:
            self.results.addWidget(self._finding_row(finding))
        if result.apps:
            apps = " · ".join(f"{app.name} {app.memory_bytes / 1024 ** 3:.1f} GB" for app in result.apps)
            label = QLabel(f"Using the most memory: {apps}")
            label.setObjectName("MetricDetail")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            self.results.addWidget(label)

    def _finding_row(self, finding: Finding) -> QFrame:
        row = QFrame(objectName="InsetPanel")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)
        text, style = _BADGES[finding.level]
        badge = QLabel(text, objectName=style)
        badge.setFixedWidth(108)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(2)
        for value, name in ((finding.title, "SectionTitle"), (finding.detail, "MetricDetail")):
            label = QLabel(value, objectName=name)
            label.setTextFormat(Qt.TextFormat.PlainText)  # process names are untrusted text
            label.setWordWrap(True)
            words.addWidget(label)
        layout.addLayout(words, 1)
        if finding.action and platform.system() == "Windows":
            button = QPushButton(_ACTIONS[finding.action])
            button.clicked.connect(lambda checked=False, key=finding.action: open_system_tool(key))
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _copy(self) -> None:
        if self.result:
            QApplication.clipboard().setText(as_text(self.result))
            self.copy_button.setText("Copied")
