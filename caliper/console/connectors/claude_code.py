"""Claude Code connector: ~/.claude/projects/<project-dir>/<session>.jsonl (read-only).

Each line is one JSON object. Assistant lines carry `tool_use` and `text` blocks;
the following user line carries the matching `tool_result` (linked by id).
"""
from __future__ import annotations

import os
from typing import List

from ..events import Event, clip
from .base import Connector, _FileState, parse_ts, project_name, recent_glob, rel_path

_EDIT = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_READ = {"Read", "Grep", "Glob", "LS", "NotebookRead", "LSP", "ToolSearch"}
_WEB = {"WebFetch", "WebSearch"}
_PLAN = {"TodoWrite", "TaskCreate", "TaskUpdate"}
_INTERRUPT = "[Request interrupted by user"
# Lines that look like user turns but are written by the harness, not typed by the user.
_NOT_TYPED = ("<task-notification", "<local-command", "<system-reminder", "Caveat:", "<command-message")


def _user_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return ""
        return " ".join(b.get("text", "") for b in content
                        if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _result_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content
                        if isinstance(b, dict) and b.get("type") == "text")
    return ""


def describe_tool(name: str, inp: dict, cwd: str):
    """(kind, summary, detail) for one Claude Code tool call."""
    inp = inp if isinstance(inp, dict) else {}
    if name == "Bash":
        cmd = str(inp.get("command", ""))
        first = cmd.strip().splitlines()[0] if cmd.strip() else ""
        return "command", "$ " + first, cmd
    if name in _EDIT:
        path = str(inp.get("file_path") or inp.get("notebook_path") or "")
        verb = "Write" if name == "Write" else "Edit"
        old = str(inp.get("old_string", ""))
        new = str(inp.get("new_string", inp.get("content", "")))
        detail = (f"{path}\n-{old.count(chr(10)) + 1 if old else 0} lines "
                  f"+{new.count(chr(10)) + 1 if new else 0} lines")
        return "edit", f"{verb} {rel_path(path, cwd)}", detail
    if name in _READ:
        target = inp.get("file_path") or inp.get("pattern") or inp.get("path") or inp.get("query") or ""
        return "read", f"{name} {rel_path(str(target), cwd)}", ""
    if name in _WEB or name.startswith("mcp__claude-in-chrome") or "browser" in name.lower():
        target = inp.get("url") or inp.get("query") or inp.get("action") or ""
        short = name.split("__")[-1]
        return "web", f"{short} {target}".strip(), str(target)
    if name == "AskUserQuestion":
        qs = inp.get("questions") or []
        q = qs[0].get("question", "") if qs and isinstance(qs[0], dict) else str(inp.get("question", ""))
        return "ask", q or "It asked you a question", q
    if name == "ExitPlanMode":
        return "ask", "Approve the plan before it starts?", str(inp.get("plan", ""))[:300]
    if name in ("Agent", "Task"):
        return "other", "Delegate: " + str(inp.get("description", "")), str(inp.get("prompt", ""))[:300]
    short = name.split("__")[-1]
    return "other", short, ""


class ClaudeCodeConnector(Connector):
    agent = "claude-code"

    def __init__(self, root: str = "~/.claude/projects", max_age_hours: float = 6.0):
        super().__init__(root, max_age_hours)

    def files(self):
        return (recent_glob(os.path.join(self.root, "*", "*.jsonl"))
                + recent_glob(os.path.join(self.root, "*", "*", "subagents", "*.jsonl")))

    def estimate_steps(self, prefix: bytes) -> int:
        return prefix.count(b'"type":"tool_use"')

    def parse_line(self, obj: dict, st: _FileState) -> List[Event]:
        typ = obj.get("type")
        if obj.get("entrypoint"):
            st.session["headless"] = obj.get("entrypoint") == "sdk-cli"   # run by a script, not typed
        if typ not in ("assistant", "user"):
            return []
        cwd = obj.get("cwd") or st.session.get("cwd", "")
        st.session["cwd"] = cwd
        session = obj.get("sessionId") or os.path.splitext(os.path.basename(st.path))[0]
        parent = ""
        if os.sep + "subagents" + os.sep in st.path:   # <project>/<session>/subagents/agent-x.jsonl
            parent = session
            session = session + "/" + os.path.splitext(os.path.basename(st.path))[0]
        ts = parse_ts(obj.get("timestamp"))
        msg = obj.get("message") or {}
        if typ == "assistant" and msg.get("model") and not str(msg["model"]).startswith("<"):
            st.session["model"] = str(msg["model"])
        model = st.session.get("model", "")
        content = msg.get("content")
        out: List[Event] = []
        base = dict(agent=self.agent, session=session, project=project_name(cwd), ts=ts,
                    cwd=cwd, parent=parent)
        if typ == "user" and not obj.get("isMeta") and not parent:
            text = _user_text(content).strip()
            if text.startswith(_INTERRUPT):
                out.append(Event(step=self.next_step(st), kind="interrupt",
                                 summary="You stopped the agent", tool="interrupt", **base))
                text = text.split("]", 1)[1].strip() if "]" in text else ""
            if text and not text.startswith(_NOT_TYPED):
                out.append(Event(step=self.next_step(st), kind="prompt", summary=clip(text, 200),
                                 detail=text[:400], tool="prompt",
                                 meta={"headless": True} if st.session.get("headless") else {}, **base))
        if typ == "user":
            if isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        out.extend(self._attach(str(b.get("tool_use_id", "")),
                                                _result_text(b.get("content")),
                                                bool(b.get("is_error"))))
            return out
        if not isinstance(content, list):
            return out
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and str(b.get("name", "")) in _PLAN:
                items = self._plan(st, str(b.get("name")), b.get("input") or {})
                out.append(Event(step=self.next_step(st), kind="plan", summary="Plan updated",
                                 tool=str(b.get("name")), meta={"items": items}, **base))
            elif b.get("type") == "tool_use":
                name = str(b.get("name", ""))
                kind, summary, detail = describe_tool(name, b.get("input") or {}, cwd)
                out.append(self._register(Event(
                    agent=self.agent, session=session, project=project_name(cwd),
                    step=self.next_step(st), kind=kind, summary=summary, ts=ts, cwd=cwd,
                    detail=detail, call_id=str(b.get("id", "")), tool=name, parent=parent,
                    meta={"model": model})))
            elif b.get("type") == "text":
                text = str(b.get("text", "")).strip()
                if len(text) < 2:
                    continue
                out.append(Event(
                    agent=self.agent, session=session, project=project_name(cwd),
                    step=self.next_step(st), kind="message", summary=clip(text, 200), ts=ts,
                    cwd=cwd, detail=text[:400], tool="text", parent=parent,
                    meta={"tail": text[-240:], "model": model}))
        return out

    @staticmethod
    def _plan(st: _FileState, name: str, inp: dict) -> list:
        """Current task list after a TodoWrite / TaskCreate / TaskUpdate call."""
        tasks = st.session.setdefault("tasks", [])
        if name == "TodoWrite":
            tasks[:] = [{"id": str(i + 1), "text": t.get("content") or t.get("activeForm") or "",
                         "status": t.get("status", "pending")}
                        for i, t in enumerate(inp.get("todos") or []) if isinstance(t, dict)]
        elif name == "TaskCreate":
            tasks.append({"id": str(len(tasks) + 1), "status": "pending",
                          "text": inp.get("subject") or inp.get("description") or ""})
        elif name == "TaskUpdate":
            for t in tasks:
                if t["id"] == str(inp.get("taskId")):
                    t["status"] = inp.get("status", t["status"])
                    t["text"] = inp.get("subject") or t["text"]
        return [{"text": t["text"], "status": t["status"]} for t in tasks if t["status"] != "deleted"]
