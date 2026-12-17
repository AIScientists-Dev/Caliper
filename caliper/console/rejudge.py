"""Re-read past jobs with a local judge model: who really stepped in, what kind of work it
was, and what your corrections teach (lessons with checks, shadow-tested on later jobs).

    CALIPER_JUDGE_URL=http://127.0.0.1:11434/v1 CALIPER_JUDGE_MODEL=... \
        python -m caliper.console.rejudge --days 60

Read-only on transcripts. Writes, under ~/.caliper/ only:
  console/judge_labels.json   job id -> {task, stepped, kind} (no transcript text)
  console/judge_cache.json    model answers keyed by a hash of the prompt
  lessons/<project>.json      lessons (rule, optional regex check, <=160-char redacted quote)
  console/rejudge_report.json the numbers below
The console's history reader applies judge_labels.json on every refit, so the page and the
fitted model use the judged labels from then on. Without a reachable model this exits and
nothing changes: the rule-based labels stay.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from multiprocessing import Pool
from typing import Dict, List, Optional

from .events import clip, redact
from .jobs import TASKS, WORK_KINDS, build_jobs, job_features
from .judge import JudgeCache
from .lessons import TARGETS, LessonStore, fires, lesson_id, trace_of
from .lessons import project_root as _root
from .risk import HeuristicScorer, LLMJudgeScorer
from ..util import extract_json

PARALLEL = 8
TASK_BATCH = 15
WAIT_DOWN = 600
MIN_COVERAGE = 0.95      # write nothing unless the judge answered for at least this share

TASK_PROMPT = (
    "Classify each request a user gave an AI agent into exactly one kind of work.\n"
    "Kinds: code (programs, apps, scripts, bugs), website (web pages, site or app UI), data (data analysis, "
    "statistics, figures, experiments), writing (papers, documents, slides, posts, translation, editing text), "
    "video (video, audio, images, media production and publishing media), infra (servers, deploys, installs, GPUs, "
    "networks, machines), research (reading, searching, literature, explaining, comparing options, answering a "
    "question), admin (email, calendar, accounts, forms, payments, file housekeeping), other (none fits).\n"
    "Requests may be in Chinese or English. Judge by what the user wants done. JSON only: "
    "{\"types\": [one kind per request, same order, same count]}.\n\n{items}")

STEP_PROMPT = (
    "An AI agent was working on a job for a user. While it was still working (or right after the user pressed "
    "stop), the user sent the message below. Did the user STEP IN? Yes if the message changes the course of the "
    "work, corrects the agent, stops it, or refuses a permission or action it was taking. No if it is a side note "
    "or extra detail that does not change course, a 'continue' / 'go on', an answer to a question the agent had "
    "asked, or an unrelated new request queued up for after this job.\n"
    "JSON only: {{\"stepped_in\": true or false, \"kind\": one of course_change|correction|stop|denied|side_note|"
    "continue|answer|new_request|other, \"why\": a short phrase}}.\n\n"
    "The user's request for this job: '{goal}'\nThe agent's last steps:\n{steps}\n"
    "The user pressed stop before writing: {stopped}\nThe user's message: '{msg}'")

LESSON_PROMPT = (
    "A user replied to an AI agent's finished work. First decide whether the reply says the work was wrong, "
    "incomplete or not what was wanted (wrong: true), or not (a thank-you, 'no problem', a question, a new "
    "request, a pasted document: wrong: false).\n"
    "If wrong, write ONE lesson: the general rule behind the correction that would help on future jobs in the "
    "same project (not a restatement of this one fix), and if possible a mechanical check that would have caught "
    "the mistake. lesson: false only if nothing general can be learned.\n"
    "The check is a Python regular expression matched (case-insensitive, multiline) against one text of the "
    "agent's trace: 'commands' (shell commands it ran), 'files' (names of files it changed), 'message' (the end "
    "of its final message) or 'any'. fires_when 'present' = the job is suspect when the pattern matches; "
    "'absent' = suspect when it does not match. Give a check only if a regex on those texts would really detect "
    "this kind of mistake again; otherwise null. Prefer specific patterns (a command, flag, file type) over words.\n"
    "JSON only: {{\"wrong\": true or false, \"lesson\": true or false, \"rule\": one short imperative sentence "
    "in the user's language, \"check\": null or {{\"target\": \"commands|files|message|any\", \"pattern\": \"...\", "
    "\"fires_when\": \"present|absent\"}}}}.\n\n"
    "The request: '{goal}'\nThe agent's commands (last few): {cmds}\nFiles it changed: {files}\n"
    "End of its final message: '{msg}'\nThe user's reply: '{reply}'")


def _q(t: str, n: int) -> str:
    return clip(redact(" ".join(str(t or "").split())), n).replace("'", "’")


# ------------------------------------------------------------------ reading jobs ------
def _file_jobs(args) -> List[dict]:
    """One transcript source -> compact job dicts (text clipped and redacted, in memory only)."""
    agent, path, paths, now, since = args
    from .connectors.claude_code import ClaudeCodeConnector
    from .connectors.codex import CodexConnector
    from .history import read_file
    try:
        evs = []
        if agent == "claude-code":
            conn = ClaudeCodeConnector()
            for p in paths:
                evs.extend(read_file(conn, p))
        else:
            evs = read_file(CodexConnector(os.path.dirname(path)), path)
    except Exception:  # noqa: BLE001
        return []
    scorer = HeuristicScorer()
    by: Dict[str, list] = defaultdict(list)
    for e in evs:
        by[e.parent or e.session].append(e)
    out = []
    for sess, ev in by.items():
        ev.sort(key=lambda e: (e.ts, e.step))
        hist: list = []
        for e in ev:
            try:
                e.risk, e.reasons = scorer.score(e, hist[-12:])
            except Exception:  # noqa: BLE001
                pass
            hist.append(e)
        for j in build_jobs(ev, now):
            if not j.ended or j.headless or j.last < since or (j.asked and j.followup is None):
                continue
            r = job_features(j)
            r.update({"id": j.id, "ts": j.last, "label": j.label, "why": j.label_why,
                      "evidence": j.evidence[:80]})
            cwd = next((e.cwd for e in j.events if e.cwd), "")
            work = [e for e in j.events if e.kind in WORK_KINDS or e.kind == "message"][-6:]
            steps = "\n".join(("agent said: " if e.kind == "message" else "") + clip(e.summary, 120) for e in work)
            tr = trace_of(j)
            out.append({
                "rec": r, "goal": _q(j.prompt or j.goal, 300), "cwd": cwd,
                "rule_stepped": int(j.stepped_in or j.interrupted), "interrupted": j.interrupted,
                "followup": _q((j.followup.detail or j.followup.summary) if j.followup else "", 300),
                "steps": redact(steps)[:900],
                "trace": {k: v[-6000:] for k, v in tr.items()},
                "wrong_reply": bool(j.label == "wrong" and j.followup is not None and not j.interrupted),
            })
    return out


def read_jobs(days: float, claude_root: str = "~/.claude/projects", codex_home: str = "~/.codex",
              procs: int = 6) -> List[dict]:
    from .history import sources
    now = time.time()
    since = now - days * 86400
    srcs = sources(claude_root, codex_home, since)
    with Pool(procs) as pool:
        parts = pool.map(_file_jobs, [(a, p, ps, now, since) for a, p, ps in srcs], chunksize=4)
    seen: Dict[str, dict] = {}
    for part in parts:
        for j in part:
            seen[j["rec"]["id"]] = j
    return sorted(seen.values(), key=lambda j: j["rec"]["ts"])


# ------------------------------------------------------------------ model calls -------
class Runner:
    def __init__(self, scorer, cache: JudgeCache):
        self.scorer, self.cache = scorer, cache
        self.calls = 0
        self.errors = 0
        self.down = False

    def ask(self, kind: str, prompt: str, max_tokens: int) -> Optional[dict]:
        k = self.cache.key(kind, prompt)
        hit = self.cache.get(k)
        if hit is not None:
            return hit
        d = None
        for attempt in range(3):
            if not self._wait_alive():
                return None
            self.calls += 1
            try:
                d = extract_json(self.scorer.complete_json(prompt, max_tokens=max_tokens))
                break
            except Exception:  # noqa: BLE001 - endpoint hiccup or unparseable answer
                self.errors += 1
                d = None
        if isinstance(d, dict):
            self.cache.put(k, d)
            return d
        return None

    def _wait_alive(self) -> bool:
        """A restarting model server comes back within minutes; wait for it (up to
        WAIT_DOWN seconds), then give up so the run can stop without writing anything."""
        t = time.time()
        while not self.scorer.alive(recheck=True):
            if time.time() - t > WAIT_DOWN:
                self.down = True
                return False
            time.sleep(15)
        return True

    def map(self, fn, items):
        with ThreadPoolExecutor(PARALLEL) as ex:
            return list(ex.map(fn, items))


def classify_tasks(R: Runner, jobs: List[dict]) -> Dict[str, str]:
    goals = [(j["rec"]["id"], clip(j["goal"], 160)) for j in jobs]
    batches = [goals[i:i + TASK_BATCH] for i in range(0, len(goals), TASK_BATCH)]

    def one(batch):
        items = "\n".join(f"{i + 1}. {g}" for i, (_, g) in enumerate(batch))
        d = R.ask("task", TASK_PROMPT.replace("{items}", items), 40 + 12 * len(batch))
        types = (d or {}).get("types") or []
        if len(types) != len(batch):
            return {}
        return {jid: (str(t).lower().strip() if str(t).lower().strip() in TASKS else "other")
                for (jid, _), t in zip(batch, types)}

    out: Dict[str, str] = {}
    for part in R.map(one, batches):
        out.update(part)
    # batches that came back the wrong length: one request at a time
    missing = [g for g in goals if g[0] not in out]
    for part in R.map(lambda g: one([g]), missing):
        out.update(part)
    return out


def judge_steps(R: Runner, jobs: List[dict]) -> Dict[str, dict]:
    todo = [j for j in jobs if j["rule_stepped"]]

    def one(j):
        if j["interrupted"] and not j["followup"]:
            return j["rec"]["id"], {"stepped": 1, "kind": "stop", "why": "pressed stop"}
        d = R.ask("step", STEP_PROMPT.format(goal=clip(j["goal"], 200), steps=j["steps"][-700:],
                                             stopped="yes" if j["interrupted"] else "no",
                                             msg=j["followup"]), 80)
        if not d or "stepped_in" not in d:
            return j["rec"]["id"], None
        v = d.get("stepped_in")
        v = v if isinstance(v, bool) else str(v).lower() in ("true", "yes", "1")
        return j["rec"]["id"], {"stepped": int(v), "kind": str(d.get("kind", ""))[:20],
                                "why": clip(str(d.get("why", "")), 60)}

    return {k: v for k, v in R.map(one, todo) if v is not None}


def _valid_check(chk) -> Optional[dict]:
    if not isinstance(chk, dict):
        return None
    pat, tgt, fw = str(chk.get("pattern") or ""), chk.get("target"), chk.get("fires_when")
    if not pat or len(pat) > 200 or tgt not in TARGETS or fw not in ("present", "absent"):
        return None
    try:
        rx = re.compile(pat, re.I | re.M)
    except re.error:
        return None
    if rx.search("") is not None and fw == "present":
        return None                     # matches everything
    return {"target": tgt, "pattern": pat, "fires_when": fw}


def extract_lessons(R: Runner, jobs: List[dict]) -> List[dict]:
    todo = [j for j in jobs if j["wrong_reply"]]

    def one(j):
        tr = j["trace"]
        cmds = _q(" ; ".join(tr["commands"].splitlines()[-6:]), 500)
        files = _q(", ".join(sorted({os.path.basename(x.split(" ", 1)[-1]) for x in tr["files"].splitlines()})[-12:]), 300)
        d = R.ask("lesson", LESSON_PROMPT.format(goal=clip(j["goal"], 200), cmds=cmds, files=files,
                                                 msg=_q(tr["message"], 200), reply=j["followup"]), 220)
        if not d:
            return None
        wrong = d.get("wrong")
        wrong = wrong if isinstance(wrong, bool) else str(wrong).lower() in ("true", "yes", "1")
        if not wrong or not d.get("lesson") or not d.get("rule"):
            return {"job": j, "wrong": wrong, "rule": None}
        chk = _valid_check(d.get("check"))
        return {"job": j, "wrong": True, "rule": clip(str(d["rule"]), 140), "check": chk,
                "fires_on_source": bool(chk) and fires({"check": chk}, tr)}

    return [x for x in R.map(one, todo) if x]


# ------------------------------------------------------------------ shadow test -------
def shadow(lessons: List[dict], jobs: List[dict], root_of) -> dict:
    """Each check runs on LATER labelled jobs of the same project (never its source job).
    Counts per lesson and pooled; status follows lessons.score_lessons' thresholds."""
    from .lessons import score_lessons
    by_proj: Dict[str, List[dict]] = defaultdict(list)
    for j in jobs:
        by_proj[root_of(j)].append(j)
    evals = []
    for l in lessons:
        if not l.get("check"):
            continue
        src = {s["job"] for s in l["sources"]}
        for j in by_proj.get(l["project"], []):
            r = j["rec"]
            if r["ts"] <= l["from_ts"] or r["id"] in src or r["label"] not in ("right", "wrong"):
                continue
            evals.append((l["id"], fires(l, j["trace"]), r["label"]))
    score_lessons(lessons, evals)
    fw = sum(1 for _, f, lab in evals if f and lab == "wrong")
    fr = sum(1 for _, f, lab in evals if f and lab == "right")
    nw = sum(1 for _, f, lab in evals if lab == "wrong")
    nr = sum(1 for _, f, lab in evals if lab == "right")
    return {"pairs": len(evals), "fired_wrong": fw, "fired_right": fr, "wrong": nw, "right": nr,
            "precision": fw / (fw + fr) if fw + fr else None, "recall": fw / nw if nw else None,
            "false_alarm": fr / nr if nr else None, "base": nw / (nw + nr) if nw + nr else None}


def project_root(j: dict) -> str:
    return _root(j.get("cwd") or "", j["rec"].get("project") or "")


# ------------------------------------------------------------------ main --------------
def run(days: float = 60.0, home: Optional[str] = None, scorer=None) -> dict:
    home = os.path.expanduser(home or os.environ.get("CALIPER_HOME") or "~/.caliper")
    cdir = os.path.join(home, "console")
    os.makedirs(cdir, exist_ok=True)
    scorer = scorer or LLMJudgeScorer()
    if not scorer.alive(recheck=True):
        raise SystemExit("judge endpoint not reachable; nothing changed")
    t0 = time.time()
    jobs = read_jobs(days)
    t_read = time.time() - t0
    R = Runner(scorer, JudgeCache(os.path.join(cdir, "judge_cache.json")))
    t1 = time.time()
    tasks = classify_tasks(R, jobs)
    steps = judge_steps(R, jobs)
    got = extract_lessons(R, jobs)
    R.cache.save()
    t_model = time.time() - t1
    n_step = sum(1 for j in jobs if j["rule_stepped"])
    n_wrong = sum(1 for j in jobs if j["wrong_reply"])
    cover = {"tasks": len(tasks) / max(1, len(jobs)), "steps": len(steps) / max(1, n_step),
             "lessons": len(got) / max(1, n_wrong)}
    if R.down or min(cover.values()) < MIN_COVERAGE:
        raise SystemExit(f"judge answered too little ({cover}); nothing written. Answers so far are "
                         f"cached: run again to resume.")

    labels = {}
    for j in jobs:
        jid = j["rec"]["id"]
        d = {}
        if jid in tasks:
            d["task"] = tasks[jid]
        if jid in steps:
            d.update({"stepped": steps[jid]["stepped"], "kind": steps[jid]["kind"]})
        if d:
            labels[jid] = d
    tmp = os.path.join(cdir, "judge_labels.json.tmp")
    with open(tmp, "w") as f:
        json.dump({"version": 1, "built": time.time(), "model": getattr(scorer, "model", ""), "jobs": labels}, f)
    os.replace(tmp, os.path.join(cdir, "judge_labels.json"))

    # Lessons: start the store afresh (old one kept as lessons.bak-<time>), judge lessons only.
    lroot = os.path.join(home, "lessons")
    if os.path.isdir(lroot):
        shutil.move(lroot, lroot + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
    store = LessonStore(lroot)
    lessons: Dict[str, dict] = {}
    for g in got:
        if not g["rule"]:
            continue
        j = g["job"]
        proj = project_root(j)
        lid = lesson_id(proj, g["rule"])
        src = {"job": j["rec"]["id"], "reply": clip(redact(j["followup"]), 160)}
        if lid in lessons:
            lessons[lid]["sources"].append(src)
            continue
        lessons[lid] = {"id": lid, "project": proj, "task": tasks.get(j["rec"]["id"], j["rec"]["task"]),
                        "rule": g["rule"], "check": g["check"], "raw": False, "by": "local model",
                        "created": time.time(), "from_ts": j["rec"]["ts"], "status": "testing",
                        "fires_on_source": g["fires_on_source"], "sources": [src],
                        "shadow": {"n": 0, "fired": 0, "fired_wrong": 0, "fired_right": 0, "wrong": 0}}
    ll = list(lessons.values())
    judged_wrong = {g["job"]["rec"]["id"]: g["wrong"] for g in got}
    pooled = shadow(ll, jobs, project_root)
    by_proj: Dict[str, List[dict]] = defaultdict(list)
    for l in ll:
        by_proj[l["project"]].append(l)
    for p, ls in by_proj.items():
        store.save(p, ls)

    report = {
        "built": time.time(), "days": days, "jobs": len(jobs), "calls": R.calls, "errors": R.errors,
        "coverage": cover,
        "seconds_read": round(t_read), "seconds_model": round(t_model),
        "tasks": dict(Counter(tasks.get(j["rec"]["id"], "?") for j in jobs)),
        "tasks_rules": dict(Counter(j["rec"]["task"] for j in jobs)),
        "stepped_rule": sum(j["rule_stepped"] for j in jobs), "stepped_judged": len(steps),
        "stepped_kept": sum(v["stepped"] for v in steps.values()),
        "stepped_kinds": dict(Counter(v["kind"] for v in steps.values())),
        "wrong_replies": sum(1 for j in jobs if j["wrong_reply"]),
        "wrong_confirmed": sum(1 for v in judged_wrong.values() if v),
        "wrong_not_confirmed": sum(1 for v in judged_wrong.values() if not v),
        "lessons": len(ll), "with_check": sum(1 for l in ll if l.get("check")),
        "check_fires_on_source": sum(1 for l in ll if l.get("fires_on_source")),
        "status": dict(Counter(l["status"] for l in ll)), "shadow": pooled,
    }
    with open(os.path.join(cdir, "rejudge_report.json"), "w") as f:
        json.dump(report, f, indent=1)
    return report


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Re-read past jobs with a local judge model (read-only).")
    ap.add_argument("--days", type=float, default=60.0)
    a = ap.parse_args(argv)
    print(json.dumps(run(a.days), indent=1), file=sys.stdout)


if __name__ == "__main__":
    main()
