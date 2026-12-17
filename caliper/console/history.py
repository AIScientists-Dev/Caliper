"""History backfill: learn from your past sessions, then measure that learning honestly.

Runs as a separate low-priority process (`python -m caliper.console.history`) so the
console page stays responsive. It reads past Claude Code and Codex sessions (read-only,
up to 60 days), rebuilds the jobs, reads the label each job got from YOUR next message
("thanks, next…" = fine, "不对 / wrong / revert" or stopping the agent = not right), and
runs the learner over them in time order (see calib.py, "prequential").

What it writes, all under ~/.caliper/console/ (never into a repo):
  history_cache.json   per transcript file: size+mtime and the derived job records
                       (counts, categories, label, and at most an 80-character redacted
                       quote of your reply as evidence; no other transcript text)
  model.json           the fitted learner and the measured numbers
  history_progress.json  how far the reading has got, for the page
Transcripts are never copied. Re-runs only re-read files that changed.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from typing import Dict, Iterable, List, Optional

from .calib import prequential
from .connectors.base import _FileState
from .connectors.claude_code import ClaudeCodeConnector
from .connectors.codex import CodexConnector
from .jobs import build_jobs, job_features
from .lessons import LessonStore, extract, fires, job_root, score_lessons, trace_of
from .risk import HeuristicScorer

CACHE_VERSION = 8
BIG_LINE = 64 * 1024

_RX_TOOL_ID = re.compile(rb'"tool_use_id"\s*:\s*"([^"]+)"')
_RX_IS_ERR = re.compile(rb'"is_error"\s*:\s*true')
_RX_CALL_ID = re.compile(rb'"call_id"\s*:\s*"([^"]+)"')
_RX_TS = re.compile(rb'"timestamp"\s*:\s*"([^"]+)"')
_RX_SID = re.compile(rb'"sessionId"\s*:\s*"([^"]+)"')
_RX_CWD = re.compile(rb'"cwd"\s*:\s*"([^"]+)"')
_RX_EXIT = re.compile(rb"(?:Exit code|exit_code|Process exited with code)\W{1,4}(-?\d+)", re.I)


def _slim(raw: bytes) -> Optional[dict]:
    """Huge lines are almost always tool OUTPUT. Keep only what the job builder needs
    (which call it answers, whether it failed) without parsing megabytes of JSON."""
    if b'"tool_result"' in raw[:4096] or (b'"tool_result"' in raw and b'"type":"user"' in raw[:400]):
        tid = _RX_TOOL_ID.search(raw)
        if not tid:
            return None
        def g(rx):
            m = rx.search(raw[:2048])
            return m.group(1).decode("utf-8", "replace") if m else None
        return {"type": "user", "timestamp": g(_RX_TS), "sessionId": g(_RX_SID), "cwd": g(_RX_CWD),
                "message": {"content": [{"type": "tool_result", "tool_use_id": tid.group(1).decode(),
                                         "is_error": bool(_RX_IS_ERR.search(raw[-4096:]) or _RX_IS_ERR.search(raw[:4096])),
                                         "content": ""}]}}
    if b'_call_output"' in raw[:512]:
        cid = _RX_CALL_ID.search(raw[:2048])
        code = _RX_EXIT.search(raw[:4096])
        m = _RX_TS.search(raw[:200])
        return {"type": "response_item", "timestamp": m.group(1).decode() if m else None,
                "payload": {"type": "function_call_output", "call_id": cid.group(1).decode() if cid else "",
                            "output": f"Exit code: {code.group(1).decode()}" if code else ""}}
    if b'"session_meta"' in raw[:200]:
        out = {"type": "session_meta", "payload": {}}
        for k in (b"id", b"cwd", b"parent_thread_id"):
            m = re.search(rb'"' + k + rb'"\s*:\s*"([^"]+)"', raw[:200000])
            if m:
                out["payload"][k.decode()] = m.group(1).decode("utf-8", "replace")
        if b'"guardian"' in raw[:200000]:
            out["payload"]["source"] = {"subagent": {"other": "guardian"}}
        return out
    if b'"role":"user"' in raw[:600] or b'"type":"user"' in raw[:200]:
        try:
            return json.loads(raw)      # a long message you pasted: still your request
        except ValueError:
            return None
    return None                          # compaction blobs, instructions: not needed


def _lines(path: str) -> Iterable[bytes]:
    if path.endswith(".zst"):
        try:
            p = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            return
        assert p.stdout is not None
        for raw in p.stdout:
            yield raw
        p.wait()
        return
    with open(path, "rb") as f:
        for raw in f:
            yield raw


def read_file(conn, path: str):
    """All events of one transcript file, read start to end with a fresh state."""
    st = _FileState(path)
    out = []
    for raw in _lines(path):
        raw = raw.strip()
        if not raw:
            continue
        if len(raw) > BIG_LINE:
            obj = _slim(raw)
            if obj is None:
                continue
        else:
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
        try:
            out.extend(conn.parse_line(obj, st))
        except Exception:  # noqa: BLE001
            continue
    return out


def _sig(paths: List[str]) -> list:
    out = []
    for p in paths:
        try:
            s = os.stat(p)
            out.append([s.st_size, int(s.st_mtime)])
        except OSError:
            out.append([0, 0])
    return out


def lessons_sig(lessons: List[dict]) -> str:
    return hashlib.sha1(json.dumps(sorted((l["id"], json.dumps(l.get("check"), sort_keys=True))
                                          for l in lessons if l.get("check"))).encode()).hexdigest()[:12]


def _records(events, now: float, since: float, store: Optional[LessonStore] = None,
             lessons: Optional[Dict[str, List[dict]]] = None, judged_until: float = 0.0) -> List[dict]:
    """Jobs from one session's events -> derived records (no transcript text).
    With a lesson store: corrections on wrong jobs become lessons, and each job records
    which existing lessons' checks fire on its trace (ids only)."""
    scorer = HeuristicScorer()
    by: Dict[str, list] = defaultdict(list)
    for e in events:
        by[e.parent or e.session].append(e)
    recs = []
    for sess, evs in by.items():
        evs.sort(key=lambda e: (e.ts, e.step))
        hist: list = []
        for e in evs:
            try:
                e.risk, e.reasons = scorer.score(e, hist[-12:])
            except Exception:  # noqa: BLE001
                pass
            hist.append(e)
        for j in build_jobs(evs, now):
            if not j.ended or j.headless or j.last < since or (j.asked and j.followup is None):
                continue
            r = job_features(j)
            root = job_root(j)
            r.update({"id": j.id, "ts": j.last, "label": j.label, "why": j.label_why,
                      "evidence": j.evidence[:80], "root": root})
            if lessons is not None:
                tr = trace_of(j)
                r["fired"] = [l["id"] for l in lessons.get(root, []) if l.get("check") and fires(l, tr)]
            # jobs a local judge already read (rejudge.py) got their lessons from it
            if store is not None and j.label == "wrong" and j.followup is not None and not j.interrupted \
                    and j.last > judged_until:
                reply = j.followup.detail or j.followup.summary
                got = extract(reply, j.goal)
                if got:
                    store.add(root, r["task"], j.id, reply, got, from_ts=j.last)
            recs.append(r)
    return recs


def sources(claude_root: str, codex_home: str, since: float) -> List[tuple]:
    """(agent, key, [paths]) for every transcript touched since `since`."""
    out = []
    claude_root = os.path.expanduser(claude_root)
    for p in glob.glob(os.path.join(claude_root, "*", "*.jsonl")):
        try:
            if os.stat(p).st_mtime < since:
                continue
        except OSError:
            continue
        sid = os.path.splitext(os.path.basename(p))[0]
        subs = sorted(glob.glob(os.path.join(os.path.dirname(p), sid, "subagents", "*.jsonl")))
        out.append(("claude-code", p, [p] + subs))
    codex_home = os.path.expanduser(codex_home)
    pats = [os.path.join(codex_home, "sessions", "**", "rollout-*.jsonl"),
            os.path.join(codex_home, "archived_sessions", "rollout-*.jsonl"),
            os.path.join(codex_home, "archived_sessions", "rollout-*.jsonl.zst")]
    for pat in pats:
        for p in glob.glob(pat, recursive=True):
            try:
                if os.stat(p).st_mtime < since:
                    continue
            except OSError:
                continue
            out.append(("codex", p, [p]))
    return out


def _key(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()[:16]


def _write(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def clicked_labels(data_dir: str) -> Dict[str, bool]:
    out = {}
    try:
        with open(os.path.join(data_dir, "labels.jsonl")) as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("kind") == "job" and r.get("source", "clicked") == "clicked":
                    out[r["id"]] = bool(r["correct"])
    except OSError:
        pass
    return out


def budget_setting(data_dir: str, default: float = 0.10) -> float:
    """The involvement budget (share of jobs you are brought in on) from settings.json."""
    try:
        with open(os.path.join(data_dir, "settings.json")) as f:
            return float(json.load(f).get("budget", default))
    except (OSError, ValueError, TypeError):
        return default


def evaluate_lessons(store: LessonStore, records: List[dict]) -> List[dict]:
    """Shadow-evaluate every lesson on labelled jobs of its project that it did not come
    from; set kept / retired / testing; and give each record the number of KEPT lessons
    (made before that job) whose check fired, as a feature of the need score."""
    lessons = store.all()
    by_proj: Dict[str, List[dict]] = defaultdict(list)
    for l in lessons:
        by_proj[l["project"]].append(l)
    evals = []
    for r in records:
        fired = set(r.get("fired") or [])
        for l in by_proj.get(r.get("root") or r.get("project", ""), []):
            # held out: only jobs that came AFTER the correction the lesson was made from
            if not l.get("check") or r["ts"] <= l.get("from_ts", 0.0) or \
                    any(src["job"] == r["id"] for src in l.get("sources", [])):
                continue
            evals.append((l["id"], l["id"] in fired, r.get("label")))
    score_lessons(lessons, evals)
    for proj, ls in by_proj.items():
        store.save(proj, ls)
    kept = {l["id"]: l.get("from_ts", 0.0) for l in lessons if l["status"] == "kept"}
    for r in records:
        r["lesson_hits"] = sum(1 for lid in (r.get("fired") or []) if lid in kept and kept[lid] < r["ts"])
    return lessons


def judge_labels(data_dir: str) -> Dict[str, dict]:
    """Labels a local judge gave past jobs (rejudge.py): kind of work, and whether a message
    sent mid-job really stepped in. Empty when the judge was never run."""
    try:
        with open(os.path.join(data_dir, "judge_labels.json")) as f:
            return json.load(f).get("jobs", {})
    except (OSError, ValueError, AttributeError):
        return {}


def apply_judge(records: List[dict], data_dir: str) -> int:
    """Judged kind of work and stepping in override the keyword rules (the rule value is
    kept in task_rule / stepped_rule)."""
    jl = judge_labels(data_dir)
    n = 0
    for r in records:
        d = jl.get(r["id"])
        if not d:
            continue
        n += 1
        if "task" in d:
            r.setdefault("task_rule", r.get("task"))
            r["task"] = d["task"]
        if "stepped" in d:
            r.setdefault("stepped_rule", r.get("stepped"))
            r["stepped"] = int(d["stepped"])
    return n


def fit_and_save(records: List[dict], data_dir: str, extra: Optional[dict] = None) -> dict:
    """Apply your clicks over the reply labels, run the learner, write model.json."""
    extra = dict(extra or {}, judged=apply_judge(records, data_dir))
    clicks = clicked_labels(data_dir)
    for r in records:
        if r["id"] in clicks:
            r["label"] = "right" if clicks[r["id"]] else "wrong"
            r["why"] = "you clicked"
    budget = budget_setting(data_dir)
    learner, summary = prequential(records, budget)
    summary["jobs"] = len(records)
    summary["from_replies"] = sum(1 for r in records if r.get("label") in ("right", "wrong") and r.get("why") != "you clicked")
    summary["from_clicks"] = sum(1 for r in records if r.get("why") == "you clicked")
    summary["by_agent"] = {}
    for r in records:
        summary["by_agent"][r["agent"]] = summary["by_agent"].get(r["agent"], 0) + 1
    if records:
        summary["first_ts"] = min(r["ts"] for r in records)
    summary.update(extra or {})
    out = {"version": 1, "built": time.time(), "summary": summary, "learner": learner.to_json()}
    _write(os.path.join(data_dir, "model.json"), out)
    return out


def run(data_dir: str, days: float = 60.0, claude_root: str = "~/.claude/projects",
        codex_home: str = "~/.codex", lessons_root: Optional[str] = None) -> dict:
    os.makedirs(data_dir, exist_ok=True)
    store = LessonStore(lessons_root or os.path.join(os.path.dirname(data_dir.rstrip("/")), "lessons"))
    now = time.time()
    since = now - days * 86400
    cache_path = os.path.join(data_dir, "history_cache.json")
    prog_path = os.path.join(data_dir, "history_progress.json")
    try:
        with open(cache_path) as f:
            cache = json.load(f)
        if cache.get("version") != CACHE_VERSION:
            cache = {}
    except (OSError, ValueError):
        cache = {}
    files = cache.get("files", {})
    srcs = sources(claude_root, codex_home, since)
    total = len(srcs)
    codex = CodexConnector(os.path.join(os.path.expanduser(codex_home), "sessions"))
    try:
        with open(os.path.join(data_dir, "judge_labels.json")) as f:
            judged_until = float(json.load(f).get("built", 0.0))
    except (OSError, ValueError, TypeError):
        judged_until = 0.0
    t0 = time.time()
    keep = set()

    def by_project() -> Dict[str, List[dict]]:
        out: Dict[str, List[dict]] = defaultdict(list)
        for l in store.all():
            out[l["project"]].append(l)
        return out

    # Pass 1 reads changed files (and turns corrections into lessons). Pass 2 re-reads only
    # files whose lesson checks were computed against an older set of lessons.
    for rnd in (1, 2):
        lessons = by_project()
        lsig = lessons_sig([l for ls in lessons.values() for l in ls])
        changed = 0
        for i, (agent, path, paths) in enumerate(srcs):
            k = _key(path)
            keep.add(k)
            sig = _sig(paths)
            hit = files.get(k)
            if hit and hit.get("sig") == sig and (rnd == 1 or hit.get("lsig") == lsig):
                continue
            evs = []
            if agent == "claude-code":
                conn = ClaudeCodeConnector()
                for p in paths:
                    evs.extend(read_file(conn, p))
            else:
                codex._by_call = {}
                evs = read_file(codex, path)
            files[k] = {"sig": sig, "agent": agent, "lsig": lsig,
                        "jobs": _records(evs, now, since, store if rnd == 1 else None, lessons, judged_until)}
            changed += 1
            if changed % 20 == 0 or time.time() - t0 > 5:
                t0 = time.time()
                _write(prog_path, {"done": i + 1, "total": total, "running": True, "ts": time.time(),
                                   "pass": rnd})
                _write(cache_path, {"version": CACHE_VERSION, "files": files})
        files = {k: v for k, v in files.items() if k in keep}
        _write(cache_path, {"version": CACHE_VERSION, "files": files})
    # A Codex helper thread's jobs belong to the parent; the same job can be seen twice
    # if a file was split, so keep one record per job id.
    recs: Dict[str, dict] = {}
    for v in files.values():
        for r in v["jobs"]:
            if r["ts"] >= since:
                recs[r["id"]] = r
    evaluate_lessons(store, list(recs.values()))
    out = fit_and_save(list(recs.values()), data_dir, {"days": days, "files": total})
    _write(prog_path, {"done": total, "total": total, "running": False, "ts": time.time()})
    return out


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Learn from past agent sessions (read-only).")
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--days", type=float, default=60.0)
    ap.add_argument("--claude-root", default="~/.claude/projects")
    ap.add_argument("--codex-home", default="~/.codex")
    a = ap.parse_args(argv)
    try:
        os.nice(10)
    except OSError:
        pass
    out = run(a.data_dir, a.days, a.claude_root, a.codex_home)
    s = out["summary"]
    print(json.dumps({"jobs": s["jobs"], "labelled": s["labelled"], "budget": s["budget"],
                      "all": s["all"], "week": s["week"]}), file=sys.stdout)


if __name__ == "__main__":
    main()
