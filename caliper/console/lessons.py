"""Learns from your corrections, and checks that each lesson actually helps.

When you tell an agent it got something wrong ("不对，字幕又挡住了", "don't push to main"),
that reply is a lesson. This module keeps such lessons, turns them into small checks where
it can, and measures behind the scenes whether a check catches real problems before it is
allowed to change anything you see. Your side stays the same: you reply or click as before.

A lesson
  rule      one plain sentence ("Never push straight to main")
  check     optional, and deliberately limited: a regular expression matched against the
            job's OWN trace (commands it ran, files it changed, its final message). No
            shell or Python is executed, so a lesson can never do harm by running.
            {"target": "commands" | "files" | "message" | "any", "pattern": "...",
             "fires_when": "present" | "absent"}
  scope     project name and kind of work it came from
  source    which job and an at most 160-character redacted quote of your reply
  status    testing -> kept | retired, decided by the numbers below

How a lesson earns its place (measurement-gated)
  1. Shadow: while "testing", the check runs silently on every new job and on past jobs
     it did not come from. We count how often it fired on jobs you later called wrong
     vs. right (precision) and how many wrong jobs it caught (recall). Nothing changes on
     screen.
  2. Kept when it has fired at least MIN_FIRES times and the jobs it fires on are wrong
     at least twice as often as jobs in general (and at least 20% of the time).
     Retired when it has fired MIN_FIRES*2 times and catches wrong jobs less than 1.5x as
     often as chance.
  3. Kept lessons act: a job whose trace trips a kept check comes to you ("Needs you"),
     with the lesson as the reason; and the number of lessons a job trips is a feature
     of the need score. For low-risk lessons an optional randomized holdout applies the
     lesson to a random half of eligible jobs (arm by a coin on job id + lesson id), so
     involvement and later-found-wrong rates can be compared between arms.
  4. Export: kept lessons can be shown as a proposed addition to the project's AGENTS.md
     or CLAUDE.md, as a diff you apply yourself. Caliper never writes those files.

Storage: ~/.caliper/lessons/<project>.json (never in a repo).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import time
from typing import Dict, Iterable, List, Optional

from .events import clip, redact

MIN_FIRES = 5
TARGETS = ("commands", "files", "message", "any")

# "don't X" / "never X" / "不要X" / "别X" / "always X" / "要X" -> a rule; quoted tokens -> a check.
_NEG = re.compile(r"(?i)\b(don'?t|do not|never|stop|no more|avoid)\b\s*(.{4,120})|((?<![需要])不要(?!紧)|别再?|不能|禁止|不许|千万别)(.{2,60})")
_POS = re.compile(r"(?i)\b(always|make sure|remember to|you must|please always)\b\s*(.{4,120})|(一定要|必须|每次都?要?|记得)(.{2,60})")
# Only `backticked` tokens become checks: they are what people quote when they mean a
# command, flag or file. Plain quotes catch too much (pasted ids, prose).
_QUOTED = re.compile(r"`([^`\n]{3,60})`")


def home() -> str:
    return os.path.expanduser(os.environ.get("CALIPER_HOME") or "~/.caliper") + "/lessons"


def lesson_id(project: str, rule: str) -> str:
    return hashlib.sha1(f"{project}|{rule}".encode()).hexdigest()[:12]


def _first_clause(t: str) -> str:
    return re.split(r"[。！？!?.;；\n]", t.strip())[0].strip(" ，,")


def extract_rule_based(reply: str) -> Optional[dict]:
    """A lesson from your correction, without any model. None if no rule-like sentence."""
    text = " ".join(redact(reply or "").split())
    if not text or len(text) > 600 or "<pasted" in text or "[Image" in text[:20]:
        return None                      # a pasted document is not a correction
    m = _NEG.search(text[:300])
    pos = None
    if m:
        what = _first_clause(m.group(2) or m.group(4) or "")
        rule = ("Never " + what) if m.group(1) else ("不要" + what)
        fires = "present"
    else:
        pos = _POS.search(text[:300])
        if not pos:
            return None
        what = _first_clause(pos.group(2) or pos.group(4) or "")
        rule = ("Always " + what) if pos.group(1) else ("一定要" + what)
        fires = "absent"
    if len(what) < 2:
        return None
    check = None
    q = _QUOTED.search(what) or _QUOTED.search(text)
    if q:
        token = q.group(1).strip()
        check = {"target": "any", "pattern": re.escape(token), "fires_when": fires}
    return {"rule": clip(rule, 140), "check": check}


JUDGE_PROMPT = (
    "A user corrected an AI agent. Turn the correction into a reusable lesson. JSON only: "
    "{{\"rule\": one short imperative sentence in the user's language, \"check\": null or "
    "{{\"target\": one of commands|files|message|any, \"pattern\": a Python regex, \"fires_when\": "
    "present|absent}}}}. The check is matched against the agent's commands, changed file names or "
    "final message; give one only if a regex can really detect the mistake.\n"
    "The agent had been asked: '{goal}'\nThe user replied: '{reply}'")


def extract(reply: str, goal: str = "", judge=None) -> Optional[dict]:
    """Local judge first (if one is running), else rules; else keep the raw lesson."""
    if judge is not None and getattr(judge, "usable", lambda: False)():
        try:
            from .risk import extract_json
            raw = judge._complete(JUDGE_PROMPT.format(goal=clip(redact(goal), 200).replace("'", "’"),
                                                      reply=clip(redact(reply), 300).replace("'", "’")), 200)
            d = extract_json(raw)
            chk = d.get("check")
            if isinstance(chk, dict):
                re.compile(str(chk.get("pattern", "")))
                if chk.get("target") not in TARGETS or chk.get("fires_when") not in ("present", "absent"):
                    chk = None
            else:
                chk = None
            if d.get("rule"):
                return {"rule": clip(str(d["rule"]), 140), "check": chk, "by": "local model"}
        except Exception:  # noqa: BLE001 - fall back to rules
            pass
    got = extract_rule_based(reply)
    if got:
        got["by"] = "rules"
        return got
    text = clip(redact(reply), 140)
    if len(text) < 12 or text.rstrip().endswith(("?", "？", "吗")) or "<pasted" in text:
        return None                      # a question back is not a lesson
    return {"rule": text, "check": None, "by": "raw", "raw": True}


# ------------------------------------------------------------------- checks --------
def trace_of(job) -> Dict[str, str]:
    """The texts a check may look at, from a job's own events (already redacted)."""
    cmds = "\n".join(e.detail or e.summary for e in job.events if e.kind == "command")
    files = "\n".join(e.summary for e in job.events if e.kind == "edit")
    msg = next((e.meta.get("tail") or e.detail for e in reversed(job.events) if e.kind == "message"), "")
    return {"commands": cmds, "files": files, "message": msg or "", "any": "\n".join((cmds, files, msg or ""))}


def fires(lesson: dict, trace: Dict[str, str]) -> bool:
    chk = lesson.get("check")
    if not chk:
        return False
    try:
        hit = re.search(chk["pattern"], trace.get(chk.get("target", "any"), ""), re.I | re.M) is not None
    except re.error:
        return False
    return hit if chk.get("fires_when", "present") == "present" else not hit


def project_root(cwd: str, project: str = "") -> str:
    """Lessons are kept per repo: sub-folders of …/GitProjects/<repo>/ count as <repo>."""
    m = re.search(r"/GitProjects/([^/]+)", cwd or "")
    return m.group(1) if m else (project or "unknown")


def job_root(job) -> str:
    return project_root(next((e.cwd for e in job.events if e.cwd), ""), job.project)


def applies(lesson: dict, project: str, task: str) -> bool:
    return lesson.get("project") in (project, "*") or (lesson.get("task") == task and lesson.get("share_by_task"))


def arm(job_id: str, lid: str) -> str:
    h = int(hashlib.sha256(f"holdout:{job_id}:{lid}".encode()).hexdigest()[:8], 16)
    return "apply" if h % 2 == 0 else "holdout"


# -------------------------------------------------------------------- store --------
class LessonStore:
    def __init__(self, root: Optional[str] = None):
        self.root = root or home()

    def _path(self, project: str) -> str:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", project or "unknown")[:80]
        return os.path.join(self.root, safe + ".json")

    def load(self, project: str) -> List[dict]:
        try:
            with open(self._path(project)) as f:
                return json.load(f).get("lessons", [])
        except (OSError, ValueError):
            return []

    def all(self) -> List[dict]:
        out = []
        try:
            names = sorted(os.listdir(self.root))
        except OSError:
            return out
        for n in names:
            if n.endswith(".json"):
                try:
                    with open(os.path.join(self.root, n)) as f:
                        out.extend(json.load(f).get("lessons", []))
                except (OSError, ValueError):
                    continue
        return out

    def save(self, project: str, lessons: List[dict]) -> None:
        os.makedirs(self.root, exist_ok=True)
        tmp = self._path(project) + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"project": project, "lessons": lessons}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._path(project))

    def add(self, project: str, task: str, job_id: str, reply: str, got: dict, from_ts: float = 0.0) -> dict:
        lessons = self.load(project)
        lid = lesson_id(project, got["rule"])
        for l in lessons:
            if l["id"] == lid:
                l.setdefault("sources", []).append({"job": job_id, "reply": clip(redact(reply), 160)})
                self.save(project, lessons)
                return l
        l = {"id": lid, "project": project, "task": task, "rule": got["rule"], "check": got.get("check"),
             "raw": bool(got.get("raw")),
             "by": got.get("by", "rules"), "created": time.time(), "from_ts": from_ts or time.time(),
             "status": "testing",
             "sources": [{"job": job_id, "reply": clip(redact(reply), 160)}],
             "shadow": {"n": 0, "fired": 0, "fired_wrong": 0, "fired_right": 0, "wrong": 0}}
        lessons.append(l)
        self.save(project, lessons)
        return l


def score_lessons(lessons: List[dict], evaluations: Iterable[tuple]) -> List[dict]:
    """Shadow evaluation. `evaluations` yields (lesson id, fired: bool, label) for labelled
    jobs the lesson did NOT come from. Updates counts and status in place."""
    by = {l["id"]: l for l in lessons}
    for l in lessons:
        l["shadow"] = {"n": 0, "fired": 0, "fired_wrong": 0, "fired_right": 0, "wrong": 0}
    for lid, fired, label in evaluations:
        l = by.get(lid)
        if l is None or label not in ("right", "wrong"):
            continue
        s = l["shadow"]
        s["n"] += 1
        s["wrong"] += label == "wrong"
        if fired:
            s["fired"] += 1
            s["fired_wrong" if label == "wrong" else "fired_right"] += 1
    for l in lessons:
        s = l["shadow"]
        base = (s["wrong"] / s["n"]) if s["n"] else 0.0
        prec = (s["fired_wrong"] / s["fired"]) if s["fired"] else 0.0
        s["precision"], s["recall"] = prec, (s["fired_wrong"] / s["wrong"]) if s["wrong"] else 0.0
        s["base"] = base
        if not l.get("check"):
            l["status"] = "raw" if l.get("raw") else "testing"   # nothing to run yet
        elif s["fired"] >= MIN_FIRES and prec >= max(0.2, 2 * base):
            l["status"] = "kept"
        elif s["fired"] >= 2 * MIN_FIRES and prec < 1.5 * base:
            l["status"] = "retired"
        else:
            l["status"] = "testing"
    return lessons


def proposed_diff(path: str, lessons: List[dict], title: str = "Lessons from past corrections") -> str:
    """A unified diff adding kept lessons to AGENTS.md / CLAUDE.md. Never writes the file."""
    try:
        with open(path) as f:
            old = f.read()
    except OSError:
        old = ""
    kept = [l for l in lessons if l.get("status") == "kept"]
    if not kept:
        return ""
    block = "\n## " + title + "\n\n" + "".join(
        f"- {l['rule']}  (caught {l['shadow']['fired_wrong']} of {l['shadow']['fired']} times it fired)\n"
        for l in kept)
    new = old.rstrip("\n") + "\n" + block
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        fromfile=path, tofile=path + " (proposed)"))
