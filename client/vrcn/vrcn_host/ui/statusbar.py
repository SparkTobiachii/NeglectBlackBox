"""vrcn_host.ui.statusbar - the bottom bar with five lamps (VRChat, API, socket, bot, recorder), driven by Bus signals, plus a short message."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from vrcn_host.contracts import Bus
from vrcn_host.ui.widgets import Lamp

LAMPS: tuple[tuple[str, str], ...] = (("vrchat", "VRChat"), ("api", "API"), ("ws", "Socket"), ("bot", "Bot"), ("recorder", "Recorder"))
STATES: dict[str, dict[str, str]] = {
    "api": {"ok": "ok", "auth": "warn", "offline": "off", "ratelimited": "warn"},
    "ws": {"connected": "ok", "reconnecting": "warn", "disconnected": "off"},
    "bot": {"ok": "ok", "pending": "warn", "revoked": "danger", "offline": "off", "error": "danger"},
    "recorder": {"idle": "off", "reading": "info", "tracking": "ok", "paused": "warn", "error": "danger"},
}


def lamp_state(name: str, value: object) -> str:
    """The lamp colour for a Bus payload (`vrchat` takes a bool, the others their status word)."""
    if name == "vrchat":
        return "ok" if value else "off"
    return STATES.get(name, {}).get(str(value), "off")


class StatusBar(QFrame):
    def __init__(self, bus: Bus | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("statusbar")
        self.setFixedHeight(30)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(6)
        self.lamps: dict[str, Lamp] = {}
        self.texts: dict[str, str] = {}
        for key, text in LAMPS:
            lamp = Lamp("off", self)
            lamp.setToolTip(f"{text}: -")
            lab = QLabel(text, self)
            lab.setObjectName("statustext")
            lay.addWidget(lamp)
            lay.addWidget(lab)
            lay.addSpacing(8)
            self.lamps[key] = lamp
        lay.addStretch(1)
        self.message = QLabel("", self)
        self.message.setObjectName("statustext")
        lay.addWidget(self.message)
        if bus is not None:
            bus.vrchat_running.connect(lambda v: self.set("vrchat", v))
            bus.api_status.connect(lambda v: self.set("api", v))
            bus.ws_status.connect(lambda v: self.set("ws", v))
            bus.bot_status.connect(lambda v: self.set("bot", v))
            bus.recorder_status.connect(lambda v: self.set("recorder", v))

    def set(self, name: str, value: object) -> None:
        lamp = self.lamps.get(name)
        if lamp is None:
            return
        lamp.set_state(lamp_state(name, value))
        text = dict(LAMPS)[name]
        self.texts[name] = ("running" if value else "not running") if name == "vrchat" else str(value)
        lamp.setToolTip(f"{text}: {self.texts[name]}")

    def say(self, text: str) -> None:
        self.message.setText(text)


__all__ = ["LAMPS", "STATES", "StatusBar", "lamp_state"]
