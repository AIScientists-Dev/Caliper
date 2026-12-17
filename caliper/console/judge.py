"""Optional local-model judge for jobs: purpose-level stage names and reading your replies.

Runs only when a model endpoint answers (CALIPER_JUDGE_URL, e.g. Ollama's OpenAI-compatible
/v1). Everything else works without it: rule-based stages and reply rules are the default
path. Calls run on one background thread; the page never waits for the model.

Caching: a job is re-summarised only when it has new steps (cache key = job id + number of
steps). A reply is read once per job.

Tested 2026-12-17 with qwen4:35b-a3b on Ollama (response_format json_object): about 4 s
for a 10-step job and 2 s for a reply after warm-up; the first call loads the model
(~140 s on an H100).
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import threading
import time
from typing import Dict, Optional, Tuple

from .events import clip, redact

STAGE_STATUSES = ("done", "fixing", "needs_you", "skipped", "working", "todo")

SUMMARY_PROMPT = (
    "You summarise an AI coding agent's work for a busy, non-technical person. Given the user's request "
    "and the agent's steps, return JSON only: {\"goal\": one short plain sentence, \"stages\": [3-7 items "
    "{\"name\": purpose-level name (not a command), \"status\": one of done|fixing|needs_you|skipped, "
    "\"reason\": one plain sentence}], \"verdict\": one of on_track|fixing|needs_you|done_good|done_check, "
    "\"why\": one plain sentence}. Mark needs_you for actions that overwrite shared history or publish, or "
    "repeated failures. Write in the language of the user's request.\n\n{steps}")

REPLY_PROMPT = (
    "Classify the user's follow-up to an AI agent's finished job as right, wrong, or unclear. "
    "JSON only {{\"label\": ..., \"why\": ...}}.\nAgent said: '{said}'\nUser replied: '{reply}'")


def job_steps_text(job, max_steps: int = 40) -> str:
    """The job as numbered plain steps (redacted, clipped) for the summary prompt."""
    work = [e for e in job.events if e.kind in ("read", "edit", "command", "web", "other", "ask", "message")]
    if len(work) > max_steps:
        work = work[:10] + work[-(max_steps - 10):]
    lines = ["User asked: " + clip(redact(job.prompt or job.goal), 300)]
    for i, e in enumerate(work, 1):
        if e.kind == "message":
            s = "agent: " + clip(e.summary, 200)
        elif e.kind == "command":
            s = "run " + clip(e.summary.lstrip("$ "), 160) + (" -> FAILED" if e.is_error else " -> ok")
        else:
            s = clip(e.summary, 160)
        lines.append(f"{i}. {s}")
    return "\n".join(lines)


def parse_summary(raw: str) -> Optional[dict]:
    from .risk import extract_json
    try:
        d = extract_json(raw)
    except Exception:  # noqa: BLE001
        return None
    stages = []
    for s in (d.get("stages") or [])[:7]:
        if not isinstance(s, dict) or not s.get("name"):
            continue
        st = str(s.get("status", "done"))
        stages.append({"title": clip(str(s["name"]), 70), "status": st if st in STAGE_STATUSES else "done",
                       "reason": clip(str(s.get("reason", "")), 140), "n": 0, "failures": 0})
    if not stages:
        return None
    return {"goal": clip(str(d.get("goal") or ""), 120), "stages": stages,
            "verdict": str(d.get("verdict") or ""), "why": clip(str(d.get("why") or ""), 160)}


class JudgeCache:
    """Model answers on disk, keyed by a hash of the prompt (never the prompt itself), so a
    restart or a re-run does not ask the model again. Holds only the model's short answers."""

    def __init__(self, path: Optional[str]):
        self.path = path
        self._d: Dict[str, object] = {}
        self._lock = threading.Lock()
        self._dirty = 0
        self._saved = time.time()
        if path:
            try:
                with open(path) as f:
                    self._d = json.load(f)
            except (OSError, ValueError):
                self._d = {}

    @staticmethod
    def key(kind: str, prompt: str) -> str:
        return kind + ":" + hashlib.sha1(prompt.encode("utf-8", "replace")).hexdigest()[:20]

    def get(self, k: str):
        with self._lock:
            return self._d.get(k)

    def put(self, k: str, v) -> None:
        with self._lock:
            self._d[k] = v
            self._dirty += 1
        if self._dirty >= 25 or time.time() - self._saved > 10:
            self.save()

    def save(self) -> None:
        if not self.path:
            return
        with self._lock:
            if not self._dirty:
                return
            data = dict(self._d)
            self._dirty, self._saved = 0, time.time()
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            try:                          # another process (console / rejudge) may share the file
                with open(self.path) as f:
                    disk = json.load(f)
                if isinstance(disk, dict):
                    data = dict(disk, **data)
            except (OSError, ValueError):
                pass
            tmp = self.path + ".tmp." + str(os.getpid())
            with open(tmp, "w") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            pass


class JobJudge:
    """Async, cached calls to the local model. `scorer` needs alive() and complete().

    If the endpoint goes away (timeouts, refused connections), calls fail fast, usable()
    turns False and every caller keeps its rule-based answer; the scorer looks again
    every 30 s and the judge resumes when the model is back."""

    def __init__(self, scorer, cache_path: Optional[str] = None):
        self.scorer = scorer
        self.cache = JudgeCache(cache_path)
        self.summaries: Dict[str, Tuple[int, dict]] = {}
        self.labels: Dict[str, Tuple[str, str]] = {}
        self._q: "queue.Queue" = queue.Queue()
        self._pending = set()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def usable(self) -> bool:
        s = self.scorer
        try:
            return hasattr(s, "alive") and hasattr(s, "complete") and bool(s.alive())
        except Exception:  # noqa: BLE001 - a broken judge is an absent judge
            return False

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True, name="caliper-judge")
            self._thread.start()

    # -- summaries -----------------------------------------------------------------
    def summary(self, job) -> Optional[dict]:
        """Cached summary for this job (possibly for fewer steps); queue a refresh if stale."""
        n = len(job.events)
        with self._lock:
            hit = self.summaries.get(job.id)
            stale = hit is None or hit[0] != n
            key = ("s", job.id, n)
            if stale and key not in self._pending and self.usable():
                self._pending.add(key)
                self._q.put((key, job_steps_text(job)))
                self._ensure_thread()
        return hit[1] if hit else None

    # -- replies -------------------------------------------------------------------
    def reply_label(self, job_id: str, said: str, reply: str) -> Optional[Tuple[str, str]]:
        with self._lock:
            if job_id in self.labels:
                return self.labels[job_id]
            key = ("r", job_id, 0)
            if key not in self._pending and self.usable():
                self._pending.add(key)
                self._q.put((key, REPLY_PROMPT.format(said=clip(redact(said), 300).replace("'", "’"),
                                                      reply=clip(redact(reply), 300).replace("'", "’"))))
                self._ensure_thread()
        return None

    def _complete(self, prompt: str, max_tokens: int) -> str:
        s = self.scorer
        if hasattr(s, "complete_json"):
            return s.complete_json(prompt, max_tokens=max_tokens)
        return s.complete(prompt, max_tokens=max_tokens)

    def _run(self) -> None:
        while True:
            key, payload = self._q.get()
            kind, job_id, n = key
            try:
                if not self.usable():
                    continue                  # endpoint gone: drop the backlog, rules stay in charge
                if kind == "s":
                    prompt = SUMMARY_PROMPT.replace("{steps}", payload)
                    ck = self.cache.key("sum", prompt)
                    got = self.cache.get(ck)
                    if not got:
                        got = parse_summary(self._complete(prompt, 700))
                        if got:
                            self.cache.put(ck, got)
                    if got:
                        with self._lock:
                            self.summaries[job_id] = (n, got)
                else:
                    from .risk import extract_json
                    d = extract_json(self._complete(payload, 120))
                    lab = str(d.get("label", "")).lower()
                    lab = "right" if lab.startswith("right") else "wrong" if lab.startswith("wrong") else "unknown"
                    with self._lock:
                        self.labels[job_id] = (lab, clip(str(d.get("why", "")), 120))
            except Exception:  # noqa: BLE001 - the judge is optional; rules stay in charge
                pass
            finally:
                with self._lock:
                    self._pending.discard(key)
