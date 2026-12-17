"""Shared machinery for read-only transcript connectors.

A connector watches a directory of JSONL transcripts, reads only what was appended
since the last poll, and turns lines into `Event`s. It never writes to the watched
directories. Files untouched for longer than `max_age_hours` are ignored, so a
machine with years of history starts fast.
"""
from __future__ import annotations

import glob
import json
import os
import time
from typing import Dict, Iterable, List, Optional

from ..events import Event

HEAD_BYTES = 4 * 1024 * 1024   # on first sight of a big file, read only its last 4 MB


class _FileState:
    def __init__(self, path: str):
        self.path = path
        self.offset = 0
        self.buf = b""
        self.session: Dict = {}  # connector-owned per-file state


class Connector:
    """Base class. Subclasses set `agent`, implement `files()` and `parse_line()`."""
    agent = "base"

    def __init__(self, root: str, max_age_hours: float = 6.0):
        self.root = os.path.expanduser(root)
        self.max_age = max_age_hours * 3600
        self._files: Dict[str, _FileState] = {}
        self._by_call: Dict[str, List[Event]] = {}

    # -- to override ------------------------------------------------------------
    def files(self) -> Iterable[str]:
        raise NotImplementedError

    def parse_line(self, obj: dict, st: _FileState) -> List[Event]:
        """Return NEW events; attach results to earlier ones via `self._attach`."""
        raise NotImplementedError

    def estimate_steps(self, prefix: bytes) -> int:
        """Rough count of steps in the part of a big file we skipped."""
        return 0

    # -- shared -------------------------------------------------------------------
    def available(self) -> bool:
        return os.path.isdir(self.root)

    def _attach(self, call_id: str, text: str, is_error: bool) -> List[Event]:
        evs = self._by_call.pop(call_id, [])
        for e in evs:
            e.set_result(text, is_error)
        return evs

    def _register(self, ev: Event) -> Event:
        if ev.call_id:
            self._by_call.setdefault(ev.call_id, []).append(ev)
        return ev

    def poll(self, now: Optional[float] = None) -> List[Event]:
        """Read appended lines from every recent file. Returns new AND updated events."""
        now = now or time.time()
        touched: List[Event] = []
        if not self.available():
            return touched
        for path in self.files():
            try:
                stat = os.stat(path)
            except OSError:
                continue
            st = self._files.get(path)
            if st is None:
                if now - stat.st_mtime > self.max_age:
                    continue
                st = self._files[path] = _FileState(path)
                if stat.st_size > HEAD_BYTES:
                    st.offset = stat.st_size - HEAD_BYTES
                    st.session["step"] = self._count_prefix(path, st.offset)
                    st.session["skip_partial"] = True
            if stat.st_size < st.offset:     # truncated / rotated
                st.offset, st.buf = 0, b""
            if stat.st_size == st.offset:
                continue
            try:
                with open(path, "rb") as f:
                    f.seek(st.offset)
                    chunk = f.read()
            except OSError:
                continue
            st.offset += len(chunk)
            data = st.buf + chunk
            lines = data.split(b"\n")
            st.buf = lines.pop()             # last piece may be incomplete
            if st.session.pop("skip_partial", False) and lines:
                lines = lines[1:]            # we started mid-line
            for raw in lines:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except ValueError:
                    continue
                try:
                    touched.extend(self.parse_line(obj, st))
                except Exception:            # a malformed line never stops the console
                    continue
        return touched

    def _count_prefix(self, path: str, upto: int) -> int:
        n, done = 0, 0
        try:
            with open(path, "rb") as f:
                while done < upto:
                    block = f.read(min(1 << 22, upto - done))
                    if not block:
                        break
                    n += self.estimate_steps(block)
                    done += len(block)
        except OSError:
            return 0
        return n

    @staticmethod
    def next_step(st: _FileState) -> int:
        st.session["step"] = st.session.get("step", 0) + 1
        return st.session["step"]


def recent_glob(pattern: str) -> List[str]:
    return glob.glob(pattern, recursive=True)


def project_name(cwd: str) -> str:
    cwd = (cwd or "").rstrip("/")
    return os.path.basename(cwd) or "(unknown)"


def parse_ts(value) -> float:
    """ISO-8601 (with Z) or epoch → unix seconds."""
    if value is None:
        return time.time()
    if isinstance(value, (int, float)):
        return float(value) / (1000.0 if value > 1e12 else 1.0)
    from datetime import datetime
    s = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return time.time()


def rel_path(path: str, cwd: str) -> str:
    if cwd and path.startswith(cwd.rstrip("/") + "/"):
        return path[len(cwd.rstrip("/")) + 1:]
    home = os.path.expanduser("~")
    if path.startswith(home + "/"):
        return "~/" + path[len(home) + 1:]
    return path
