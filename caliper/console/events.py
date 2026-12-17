"""Common event stream for the autopilot console, plus secret redaction.

Every connector turns its agent's transcript into `Event`s. All text that enters an
Event passes through `redact()` first, so nothing that looks like a key or token is
ever kept in memory, written to ~/.caliper, or sent to the browser.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from typing import List, Optional

KINDS = ("edit", "command", "web", "message", "read", "other", "prompt", "plan", "interrupt", "turn_end", "ask")
# prompt: the user's request (starts a job). plan: the agent's own task list (items in `meta`).
# interrupt: the user stopped the turn. turn_end: the agent handed back (Codex marks this).
# ask: the agent stopped to ask you something (a question tool or a permission request).
# meta may carry "tail" (the redacted last ~240 characters of a message: how it ENDS tells
# us whether the agent asked you something) and "model".

# Patterns that look like credentials. Order matters: specific before generic.
_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\bsk-(?:ant-|proj-|live-|test-)?[A-Za-z0-9_\-]{12,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),  # JWT
]
# "Authorization: Bearer xyz" keeps the word, drops the value.
_AUTH_WORD = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9_\-\.=+/]{12,}")
# key=value / key: value where the key name says it is secret.
_ASSIGN = re.compile(
    r"(?i)\b([A-Z0-9_\-]*(?:password|passwd|pwd|secret|token|api[_\-]?key|apikey|"
    r"access[_\-]?key|private[_\-]?key|auth[_\-]?token|credentials?)[A-Z0-9_\-]*)(\s*[=:]\s*|\"\s*:\s*\")"
    r"(['\"]?)([^\s'\"&,;}{]{4,})")

REDACTED = "[redacted]"


def _assign_sub(m: "re.Match") -> str:
    value = m.group(4)
    if value.isdigit() and len(value) < 8:      # "max_tokens=4000" is not a secret
        return m.group(0)
    if value == REDACTED or value.startswith("$"):  # already redacted / a shell variable
        return m.group(0)
    return f"{m.group(1)}{m.group(2)}{m.group(3)}{REDACTED}"


def redact(text: Optional[str]) -> str:
    """Replace anything that looks like a secret with `[redacted]`."""
    if not text:
        return ""
    s = str(text)
    for pat in _SECRET_PATTERNS:
        s = pat.sub(REDACTED, s)
    s = _AUTH_WORD.sub(lambda m: f"{m.group(1)} {REDACTED}", s)
    s = _ASSIGN.sub(_assign_sub, s)
    return s


def clip_block(text: str, n: int = 400) -> str:
    """Truncate but keep line breaks (detail/result are parsed line by line)."""
    text = str(text or "").strip()
    return text if len(text) <= n else text[: n - 1] + "…"


def clip(text: str, n: int = 160) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass
class Event:
    agent: str                 # "claude-code" | "codex" | "muse" | ...
    session: str               # session id (opaque)
    project: str               # short project name (last path component of cwd)
    step: int                  # step index within the session (1-based, tool calls + messages)
    kind: str                  # one of KINDS
    summary: str               # one line, redacted
    ts: float                  # unix seconds
    cwd: str = ""              # working directory of the session
    detail: str = ""           # redacted, clipped: command / path / patch head
    result: str = ""           # redacted, clipped excerpt of the tool result
    is_error: bool = False     # the tool reported an error
    call_id: str = ""          # links a call to its result inside a connector
    tool: str = ""             # raw tool name
    parent: str = ""           # parent session id when this is a sub-agent
    risk: float = 0.0          # filled by the scorer
    reasons: List[str] = field(default_factory=list)
    id: str = ""
    meta: dict = field(default_factory=dict)   # plan items: {"items": [{"text", "status"}]}

    def __post_init__(self):
        # Cut long text BEFORE redacting (redaction scans every character; tool output can be
        # megabytes). The margin keeps a secret that straddles the cut from surviving the clip.
        self.summary = clip(redact(str(self.summary or "")[:2000]))
        self.detail = clip_block(redact(str(self.detail or "")[:1200]), 400)
        self.result = clip_block(redact(str(self.result or "")[:1200]), 400)
        if self.meta.get("items"):
            self.meta["items"] = [{"text": clip(redact(i.get("text", "")), 120),
                                   "status": str(i.get("status", "pending"))}
                                  for i in self.meta["items"] if isinstance(i, dict)][:12]
        if self.meta.get("tail"):
            self.meta["tail"] = " ".join(redact(str(self.meta["tail"])[-600:]).split())[-240:]
        if not self.id:
            key = f"{self.agent}|{self.session}|{self.step}|{self.kind}|{self.ts}"
            self.id = hashlib.sha1(key.encode()).hexdigest()[:16]

    def set_result(self, text: str, is_error: bool = False) -> None:
        self.result = clip_block(redact(str(text or "")[:1200]), 400)
        self.is_error = self.is_error or bool(is_error)

    def to_dict(self) -> dict:
        return asdict(self)
