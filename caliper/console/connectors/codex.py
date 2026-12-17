"""Codex connector: ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl (read-only).

Codex CLI and the Codex desktop app write the same rollout files. The desktop app keeps
appending to a thread's FIRST file, so today's work in an old thread lives in a file
dated the day the thread was created (e.g. sessions/2026/11/24/rollout-...-<thread id>_
<segment id>.jsonl, appended today). Files are picked by modification time, not by the
date folder. The thread id is the first UUID in the file name.

The desktop app also keeps a thread table in ~/.codex/state_5.sqlite (id, source, cwd,
title, model, parent). We open it read-only (never write, never copy) to learn which
threads are helpers rather than your own conversations:
  source "vscode"/"cli"/...                     your thread
  {"subagent":{"thread_spawn":{parent_thread_id}}}  a helper agent -> folded into its parent
  {"subagent":{"other":"guardian"}}             Codex's automatic permission reviewer: when
                                                the agent asks for a permission, the guardian
                                                decides instead of you. Not your job; skipped.

Line shape: {"timestamp", "type", "payload"}. What we use:
  session_meta / turn_context   payload.cwd (and payload.id for the session)
  response_item  function_call          name + JSON `arguments` (exec_command, shell, ...)
                 custom_tool_call       name + raw `input`; name "exec" wraps JS that
                                        calls tools.exec_command({cmd:"..."}),
                                        tools.apply_patch(...), tools.web__run(...)
                 *_call_output          `output` (string or list of input_text parts)
                 message (assistant)    content[].output_text
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from typing import Dict, List, Optional, Tuple

from ..events import Event, clip
from .base import Connector, _FileState, parse_ts, project_name, recent_glob, rel_path

_CMD_IN_JS = re.compile(r'tools\.exec_command\(\{\s*"?cmd"?\s*:\s*"((?:[^"\\]|\\.)*)"', re.S)
_INNER_CALL = re.compile(r"tools\.([A-Za-z0-9_]+)\(")
_PATCH_FILE = re.compile(r"\*\*\* (Update|Add|Delete) File: (.+)")
# User-role messages that the harness injects rather than the user typing them.
_NOT_TYPED = ("<environment_context", "<user_instructions", "# AGENTS.md", "<permissions", "<turn_aborted",
              "<user_shell_command", "<subagent", "<INSTRUCTIONS")
_THREAD_ID = re.compile(r"rollout-\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")
# The desktop app wraps your text: "# Files mentioned by the user: ... ## My request: <text>".
_MY_REQUEST = re.compile(r"##\s*My request(?: for Codex)?:\s*", re.I)
_ASK_TOOLS = ("request_user_input", "ask_user", "request_approval")
_EXIT = re.compile(r"(?:Exit code|exit_code|Process exited with code)\W+(-?\d+)", re.I)


def _js_string(s: str) -> str:
    try:
        return json.loads('"' + s + '"')
    except ValueError:
        return s


def _patch_summary(patch: str, cwd: str) -> Tuple[str, str]:
    files = _PATCH_FILE.findall(patch or "")
    if not files:
        return "Patch", clip(patch, 300)
    verb = {"Update": "Edit", "Add": "Write", "Delete": "Delete"}[files[0][0]]
    head = f"{verb} {rel_path(files[0][1].strip(), cwd)}"
    if len(files) > 1:
        head += f" (+{len(files) - 1} files)"
    detail = "\n".join(f"{v} {p.strip()}" for v, p in files)
    removed = sum(1 for ln in (patch or "").splitlines() if ln.startswith("-"))
    return head, detail + f"\n-{removed} lines"


def describe_exec_js(js: str, cwd: str) -> Tuple[str, str, str]:
    """Codex wraps tool calls in a small JS program; pull out what it actually does."""
    cmds = [_js_string(c) for c in _CMD_IN_JS.findall(js)]
    calls = _INNER_CALL.findall(js)
    if "apply_patch" in calls:
        summary, detail = _patch_summary(js, cwd)
        return "edit", summary, detail
    if cmds:
        first = cmds[0].strip().splitlines()[0] if cmds[0].strip() else ""
        more = f"  (+{len(cmds) - 1} more)" if len(cmds) > 1 else ""
        return "command", "$ " + first + more, "\n".join(cmds)
    if any(c.startswith("web") for c in calls):
        q = re.search(r"q\s*:\s*'([^']*)'|q\s*:\s*\"([^\"]*)\"", js)
        return "web", "Search " + ((q.group(1) or q.group(2)) if q else ""), ""
    if calls:
        name = calls[0].split("__")[-1]
        return "other", name + (f"  (+{len(calls) - 1} more)" if len(calls) > 1 else ""), ""
    return "other", "Run script", clip(js, 300)


def describe_function(name: str, args: str, cwd: str) -> Tuple[str, str, str]:
    try:
        a = json.loads(args) if isinstance(args, str) else (args or {})
    except ValueError:
        a = {}
    if not isinstance(a, dict):
        a = {}
    if name in ("exec_command", "shell", "local_shell"):
        cmd = a.get("cmd") or a.get("command") or ""
        if isinstance(cmd, list):
            cmd = " ".join(cmd[2:] if cmd[:2] == ["bash", "-lc"] else cmd)
        cmd = str(cmd)
        first = cmd.strip().splitlines()[0] if cmd.strip() else ""
        return "command", "$ " + first, cmd
    if name == "apply_patch":
        summary, detail = _patch_summary(str(a.get("input", args)), cwd)
        return "edit", summary, detail
    if name in ("view_image",):
        return "read", "View " + rel_path(str(a.get("path", "")), cwd), ""
    return "other", name, ""


def _output_text(out) -> str:
    if isinstance(out, str):
        try:  # function_call_output sometimes JSON-encodes {"output": ..., "metadata": ...}
            d = json.loads(out)
            if isinstance(d, dict) and "output" in d:
                meta = d.get("metadata") or {}
                code = meta.get("exit_code")
                return (f"Exit code: {code}\n" if code is not None else "") + str(d["output"])
        except ValueError:
            pass
        return out
    if isinstance(out, list):
        return " ".join(str(p.get("text", "")) for p in out if isinstance(p, dict))
    return str(out or "")


def _is_error(text: str) -> bool:
    for code in _EXIT.findall(text):
        if code != "0":
            return True
    return False


def thread_id_from_path(path: str) -> str:
    m = _THREAD_ID.search(os.path.basename(path))
    return m.group(1) if m else os.path.splitext(os.path.basename(path))[0][-36:]


def typed_text(text: str) -> str:
    """What you typed, without the desktop app's attachment preamble."""
    parts = _MY_REQUEST.split(text, maxsplit=1)
    return (parts[1] if len(parts) == 2 else text).strip()


def _source_kind(source) -> Tuple[str, str]:
    """('user' | 'helper' | 'guardian', parent thread id) from a thread's `source` field."""
    if isinstance(source, str):
        try:
            source = json.loads(source) if source.startswith("{") else source
        except ValueError:
            pass
    if isinstance(source, dict) and "subagent" in source:
        sub = source["subagent"]
        if isinstance(sub, dict) and sub.get("other") == "guardian":
            return "guardian", ""
        spawn = sub.get("thread_spawn") if isinstance(sub, dict) else None
        if isinstance(spawn, dict):
            return "helper", str(spawn.get("parent_thread_id") or "")
        return "helper", ""
    return "user", ""


class ThreadIndex:
    """Read-only view of the desktop app's thread table (~/.codex/state_5.sqlite)."""

    def __init__(self, codex_home: str, refresh_sec: float = 60.0):
        self.home = codex_home
        self.refresh_sec = refresh_sec
        self._at = 0.0
        self.rows: Dict[str, dict] = {}

    def _db(self) -> Optional[str]:
        try:
            names = sorted(n for n in os.listdir(self.home) if re.fullmatch(r"state_\d+\.sqlite", n))
        except OSError:
            return None
        return os.path.join(self.home, names[-1]) if names else None

    def get(self, thread_id: str) -> Optional[dict]:
        if time.time() - self._at > self.refresh_sec:
            self._load()
        return self.rows.get(thread_id)

    def _load(self) -> None:
        self._at = time.time()
        path = self._db()
        if not path:
            return
        for uri in (f"file:{path}?mode=ro", f"file:{path}?mode=ro&immutable=1"):
            try:
                con = sqlite3.connect(uri, uri=True, timeout=1.0)
                try:
                    cur = con.execute("SELECT id, source, cwd, title, COALESCE(model, '') FROM threads")
                    rows = {}
                    for tid, source, cwd, title, model in cur:
                        kind, parent = _source_kind(source)
                        rows[tid] = {"kind": kind, "parent": parent, "cwd": cwd or "",
                                     "title": title or "", "model": model}
                    self.rows = rows
                    return
                finally:
                    con.close()
            except sqlite3.Error:
                continue


class CodexConnector(Connector):
    agent = "codex"

    def __init__(self, root: str = "~/.codex/sessions", max_age_hours: float = 6.0):
        super().__init__(root, max_age_hours)
        self.index = ThreadIndex(os.path.dirname(self.root.rstrip("/")))

    def files(self):
        return recent_glob(os.path.join(self.root, "**", "rollout-*.jsonl"))

    def _resolve(self, st: _FileState) -> None:
        """First line of a file: who owns this thread (you, a helper agent, the guardian)?"""
        if st.session.get("resolved"):
            return
        st.session["resolved"] = True
        tid = thread_id_from_path(st.path)
        st.session.setdefault("id", tid)
        row = self.index.get(tid)
        if row:
            st.session.setdefault("cwd", row["cwd"])
            if row["model"]:
                st.session.setdefault("model", row["model"])
            if row["kind"] == "guardian":
                st.session["skip"] = True
            elif row["kind"] == "helper" and row["parent"]:
                st.session["parent"] = row["parent"]

    def estimate_steps(self, prefix: bytes) -> int:
        return prefix.count(b'"type":"custom_tool_call"') + prefix.count(b'"type":"function_call"')

    def parse_line(self, obj: dict, st: _FileState) -> List[Event]:
        self._resolve(st)
        typ = obj.get("type")
        p = obj.get("payload") or {}
        if typ in ("session_meta", "turn_context"):
            if p.get("cwd"):
                st.session["cwd"] = p["cwd"]
            if p.get("model"):
                st.session["model"] = str(p["model"])
            if typ == "session_meta":
                if p.get("id"):
                    st.session["id"] = str(p["id"])
                kind, parent = _source_kind(p.get("source"))
                if kind == "guardian":
                    st.session["skip"] = True
                parent = parent or (str(p.get("parent_thread_id") or "") if kind != "user" else "")
                if parent:
                    st.session["parent"] = parent
            return []
        if st.session.get("skip") or typ not in ("response_item", "event_msg") or not isinstance(p, dict):
            return []
        cwd = st.session.get("cwd", "")
        session = str(st.session.get("id"))
        parent = st.session.get("parent", "")
        if parent:
            session = parent + "/" + session
        ts = parse_ts(obj.get("timestamp"))
        pt = p.get("type")
        model = st.session.get("model", "")
        base = dict(agent=self.agent, session=session, project=project_name(cwd), ts=ts, cwd=cwd, parent=parent)
        if typ == "event_msg":
            if pt == "turn_aborted" and not parent:
                return [Event(step=self.next_step(st), kind="interrupt", summary="You stopped the agent",
                              tool="interrupt", **base)]
            if pt == "task_complete" and not parent:
                last = str(p.get("last_agent_message") or "")
                return [Event(step=self.next_step(st), kind="turn_end", summary="Handed back",
                              tool="turn_end", meta={"tail": last[-240:], "model": model}, **base)]
            return []
        if pt == "message" and p.get("role") == "user":
            if parent:        # a helper's "user" turns are written by the main agent, not by you
                return []
            text = " ".join(str(c.get("text", "")) for c in p.get("content") or []
                            if isinstance(c, dict) and c.get("type") in ("input_text", "text")).strip()
            if not text or text.startswith(_NOT_TYPED):
                return []
            text = typed_text(text)
            if not text:
                return []
            return [Event(step=self.next_step(st), kind="prompt", summary=clip(text, 200),
                          detail=text[:400], tool="prompt", **base)]
        if pt == "function_call" and p.get("name") == "update_plan":
            try:
                a = json.loads(p.get("arguments") or "{}")
            except ValueError:
                a = {}
            items = [{"text": i.get("step", ""), "status": i.get("status", "pending")}
                     for i in (a.get("plan") or []) if isinstance(i, dict)]
            return [Event(step=self.next_step(st), kind="plan", summary="Plan updated",
                          tool="update_plan", meta={"items": items}, **base)]
        if pt in ("function_call", "custom_tool_call", "local_shell_call"):
            name = str(p.get("name", pt))
            if pt == "custom_tool_call" and name == "exec":
                kind, summary, detail = describe_exec_js(str(p.get("input", "")), cwd)
            elif pt == "custom_tool_call" and name == "apply_patch":
                summary, detail = _patch_summary(str(p.get("input", "")), cwd)
                kind = "edit"
            elif pt == "local_shell_call":
                kind, summary, detail = describe_function(
                    "shell", json.dumps((p.get("action") or {})), cwd)
            elif name in _ASK_TOOLS:
                try:
                    a = json.loads(p.get("arguments") or "{}")
                except ValueError:
                    a = {}
                q = ""
                if isinstance(a, dict):
                    qs = a.get("questions")
                    q = (qs[0].get("question", "") if isinstance(qs, list) and qs and isinstance(qs[0], dict)
                         else str(a.get("question") or a.get("prompt") or a.get("message") or ""))
                kind, summary, detail = "ask", q or "It asked you a question", q
            else:
                kind, summary, detail = describe_function(name, p.get("arguments", "{}"), cwd)
            return [self._register(Event(step=self.next_step(st), kind=kind, summary=summary,
                                         detail=detail, call_id=str(p.get("call_id", "")),
                                         tool=name, meta={"model": model}, **base))]
        if pt in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
            text = _output_text(p.get("output"))
            return self._attach(str(p.get("call_id", "")), text, _is_error(text))
        if pt == "message" and p.get("role") == "assistant":
            text = " ".join(str(c.get("text", "")) for c in p.get("content") or []
                            if isinstance(c, dict) and c.get("type") in ("output_text", "text"))
            text = text.strip()
            if len(text) < 2:
                return []
            return [Event(step=self.next_step(st), kind="message", summary=clip(text, 200),
                          detail=text[:400], tool="text", meta={"tail": text[-240:], "model": model}, **base)]
        return []
