"""Meta Muse personal-agent connector: placeholder.

Muse has no public API or local transcript format yet. This stub keeps the slot in
the console (it shows as "waiting for an API") so the connector can be filled in
without touching the rest of the code once an interface exists.
"""
from __future__ import annotations

from typing import List

from ..events import Event
from .base import Connector


class MuseConnector(Connector):
    agent = "muse"

    def __init__(self, root: str = "", max_age_hours: float = 6.0):
        super().__init__(root or "/nonexistent", max_age_hours)

    def available(self) -> bool:
        return False  # TODO: awaits a Muse API (none published as of 2026-12)

    def files(self):
        return []

    def parse_line(self, obj, st) -> List[Event]:
        return []

    def poll(self, now=None) -> List[Event]:
        return []
