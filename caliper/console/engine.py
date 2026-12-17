"""The console engine: polls connectors, scores steps, applies the trust dial.

Events live in memory only. The only things written to disk (under the data dir,
default ~/.caliper/console) are the user's verdicts (labels.jsonl, redacted step
summaries), the dial setting (settings.json), the UI settings (ui.json), and what the
history reader derives from past sessions (history_cache.json, model.json: counts,
categories and labels, plus at most an 80-character redacted quote of each reply).
Transcripts are never copied.

Which finished jobs come to you is decided by calib.Learner against your INVOLVEMENT
BUDGET (the dial: about 1 in N jobs bring you in, counting the agent's questions, your
own interruptions, hard safety rules and Caliper's flags). It is fitted on your past
sessions by the history reader running as a separate process (history.py).

The console never calls a paid cloud API. Free signals come first (the agents' own task
lists and plans); a local judge model, if one is running, is asked only for jobs that
have no plan and need a verdict.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections import OrderedDict, defaultdict, deque
from typing import Deque, Dict, List, Optional

from .connectors import ClaudeCodeConnector, CodexConnector, MuseConnector
from .events import Event
from .calib import DEFAULT_BUDGET, MIN_LABELS, STOPS, Learner
from .gate import GATED_KINDS, TrustDial, autonomy_level, coin
from .intent import DEFAULT_UI, validate
from .jobs import TASK_WORDS, build_jobs, job_dict, job_features, plain_risk
from .judge import JobJudge
from .lessons import LessonStore, applies, arm, fires, job_root, proposed_diff, trace_of
from .risk import HeuristicScorer, make_scorer

HISTORY_EVERY = 15 * 60    # re-read changed transcripts and refit this often

MAX_EVENTS = 20000
RUNNING_SEC = 120          # a lane with activity in the last 2 min is "running"
IDLE_SEC = 30 * 60         # ... in the last 30 min is "idle"; older is "quiet"


def data_dir() -> str:
    return os.path.expanduser(os.environ.get("CALIPER_HOME") or "~/.caliper") + "/console"


class Console:
    def __init__(self, connectors=None, scorer=None, dir_: Optional[str] = None,
                 poll_sec: float = 1.5, history_days: Optional[float] = None):
        self.dir = dir_ or data_dir()
        os.makedirs(self.dir, exist_ok=True)
        # Reading past sessions is on by default for your own agents, off for tests/demo.
        self.history_days = (history_days if history_days is not None
                             else (60.0 if connectors is None else 0.0))
        self.connectors = connectors if connectors is not None else [
            ClaudeCodeConnector(), CodexConnector(), MuseConnector()]
        self.scorer = scorer or make_scorer()
        self.dial = TrustDial(self.dir)
        self.poll_sec = poll_sec
        self.events: "OrderedDict[str, Event]" = OrderedDict()
        self.audit: Dict[str, bool] = {}
        self.history: Dict[str, Deque[Event]] = defaultdict(lambda: deque(maxlen=12))
        self.lane_meta: Dict[str, dict] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.ui_path = os.path.join(self.dir, "ui.json")
        self.seen_path = os.path.join(self.dir, "seen.json")
        self.seen: Dict[str, float] = self._load_seen()
        self.judge = JobJudge(self.scorer, os.path.join(self.dir, "judge_cache.json"))
        self.model_path = os.path.join(self.dir, "model.json")
        self._model_mtime = 0.0
        self.settings_path = os.path.join(self.dir, "settings.json")
        self.budget = float(self._settings().get("budget", DEFAULT_BUDGET))
        self.learner = Learner(budget=self.budget)
        self.ask_labels_path = os.path.join(self.dir, "ask_labels.jsonl")
        self.lessons = LessonStore(os.path.join(os.path.dirname(self.dir.rstrip("/")), "lessons"))
        self.history_summary: dict = {}
        self._hist_proc: Optional[subprocess.Popen] = None
        self._hist_at = 0.0
        self.load_model()

    # -- the learner (fitted by the history reader) -------------------------------
    def load_model(self) -> bool:
        try:
            m = os.path.getmtime(self.model_path)
        except OSError:
            return False
        if m == self._model_mtime:
            return False
        try:
            with open(self.model_path) as f:
                d = json.load(f)
            learner = Learner.from_json(d["learner"])
        except (OSError, ValueError, KeyError):
            return False
        if abs(learner.budget - self.budget) > 1e-9:
            learner.set_budget(self.budget)
        from . import jobs as _jobs
        from .history import judge_labels
        tasks = {k: v["task"] for k, v in judge_labels(self.dir).items() if v.get("task")}
        with self._lock:
            self.learner, self.history_summary, self._model_mtime = learner, d.get("summary", {}), m
            _jobs.TASK_OVERRIDES.clear()
            _jobs.TASK_OVERRIDES.update(tasks)
        return True

    def history_progress(self) -> dict:
        try:
            with open(os.path.join(self.dir, "history_progress.json")) as f:
                p = json.load(f)
        except (OSError, ValueError):
            p = {}
        p["running"] = bool(self._hist_proc is not None and self._hist_proc.poll() is None)
        p["enabled"] = self.history_days > 0
        return p

    def run_history(self, force: bool = False) -> None:
        """Start the history reader in its own low-priority process (page stays responsive)."""
        if self.history_days <= 0:
            return
        if self._hist_proc is not None and self._hist_proc.poll() is None:
            return
        if not force and time.time() - self._hist_at < HISTORY_EVERY:
            return
        self._hist_at = time.time()
        claude = next((c.root for c in self.connectors if c.agent == "claude-code"), "~/.claude/projects")
        codex = next((os.path.dirname(c.root.rstrip("/")) for c in self.connectors if c.agent == "codex"), "~/.codex")
        try:
            self._hist_proc = subprocess.Popen(
                [sys.executable, "-m", "caliper.console.history", "--data-dir", self.dir,
                 "--days", str(self.history_days), "--claude-root", claude, "--codex-home", codex],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self._hist_proc = None

    def _settings(self) -> dict:
        try:
            with open(self.settings_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def set_budget(self, budget: float) -> None:
        budget = float(budget)
        if not 0.0 < budget <= 1.0:
            raise ValueError("budget must be in (0, 1]")
        st = self._settings()
        st["budget"] = budget
        with open(self.settings_path, "w") as f:
            json.dump(st, f)
        with self._lock:
            self.budget = budget
            self.learner.set_budget(budget)
        self.run_history(force=True)

    # -- hands-free design: could Caliper have answered the agent's question? -----
    def ask_labels(self) -> Dict[str, bool]:
        out: Dict[str, bool] = {}
        try:
            with open(self.ask_labels_path) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        out[r["id"]] = bool(r["auto_ok"])
                    except (ValueError, KeyError):
                        continue
        except OSError:
            pass
        return out

    def label_ask(self, job_id: str, auto_ok: bool) -> dict:
        """One click under an agent question: 'Yes, auto-answer next time' / 'No, I want to
        decide'. Stored apart from right/wrong labels (no question text, only counts)."""
        with self._lock:
            job = getattr(self, "_jobs", {}).get(job_id)
            if job is None:
                raise KeyError(job_id)
            from .jobs import job_features
            f = job_features(job)
            rec = {"id": job_id, "auto_ok": bool(auto_ok), "ts": time.time(), "agent": job.agent,
                   "task": f["task"], "p": round(self.learner.score(f), 4)}
            with open(self.ask_labels_path, "a") as fh:
                fh.write(json.dumps(rec) + "\n")
        return rec

    _IRREVERSIBLE_Q = __import__("re").compile(
        r"(?i)\b(publish|push|deploy|release|ship|merge|delete|remove|drop|send|email|post|pay|buy|"
        r"submit|upload|force|overwrite|live site|production)\b|上线|发布|推送|部署|删除|发送|发给|发到|"
        r"提交|付款|购买|覆盖|投稿|公开")

    def auto_answer_state(self, f: dict, d: dict, question: str = "") -> dict:
        """Would Caliper auto-answer this question ('go ahead with your recommendation')?
        Only below the flag threshold, never past a safety rule, and calibrated by your
        clicks: if you said 'I want to decide' to questions scoring this high, it holds back."""
        if d["rule"] or d["flag"]:
            return {"would": False}
        if self._IRREVERSIBLE_Q.search(question or ""):
            return {"would": False, "why": "it would publish, send or delete something: always yours to decide"}
        labs = self.ask_labels()
        no_p = []
        try:
            with open(self.ask_labels_path) as fh:
                for line in fh:
                    r = json.loads(line)
                    if not r.get("auto_ok"):
                        no_p.append(float(r.get("p", 1.0)))
        except (OSError, ValueError):
            pass
        if no_p and d["p"] >= min(no_p) - 1e-4:
            return {"would": False, "why": "you wanted to decide on questions like this before"}
        return {"would": True, "n_labels": len(labs)}

    def auto_answer(self, session: str) -> dict:
        """For the optional hook (caliper/hooks): the reply to send, or {} to leave it to you.
        Off unless ui.json has auto_answer = "on"."""
        if self.ui().get("auto_answer") != "on":
            return {}
        st = self.jobs_state(hours=2)
        for j in st["waiting"]:
            if j["session"] == session and j.get("auto", {}).get("would"):
                return {"answer": "Go ahead with your recommended option."}
        return {}

    def _load_seen(self) -> Dict[str, float]:
        try:
            with open(self.seen_path) as f:
                return {str(k): float(v) for k, v in json.load(f).items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def mark_seen(self, ids: List[str]) -> None:
        with self._lock:
            for i in ids[:200]:
                self.seen[str(i)[:40]] = time.time()
            with open(self.seen_path, "w") as f:
                json.dump(self.seen, f)

    # -- ingest --------------------------------------------------------------------
    def poll_once(self) -> int:
        n = 0
        for c in self.connectors:
            try:
                touched = c.poll()
            except Exception:  # noqa: BLE001 - one broken connector never stops the rest
                continue
            for ev in touched:
                self._ingest(ev)
                n += 1
        return n

    def _ingest(self, ev: Event) -> None:
        with self._lock:
            new = ev.id not in self.events
            hist = self.history[ev.session]
            try:
                ev.risk, ev.reasons = self.scorer.score(ev, list(hist))
            except Exception:  # noqa: BLE001
                ev.risk, ev.reasons = HeuristicScorer().score(ev, list(hist))
            if new:
                self.events[ev.id] = ev
                hist.append(ev)
                # Spot-check coin: drawn once, from the id only, never from the score.
                self.audit[ev.id] = (ev.kind in GATED_KINDS
                                     and coin(ev.id) < self.dial.audit_rate())
                meta = self.lane_meta.setdefault(ev.session, {
                    "agent": ev.agent, "project": ev.project, "parent": ev.parent,
                    "cwd": ev.cwd})
                if ev.project and meta["project"] in ("", "(unknown)"):
                    meta["project"] = ev.project
                while len(self.events) > MAX_EVENTS:
                    old_id, _ = self.events.popitem(last=False)
                    self.audit.pop(old_id, None)

    def start(self) -> None:
        self.poll_once()
        self.run_history(force=True)
        self._thread = threading.Thread(target=self._loop, daemon=True, name="caliper-console-poll")
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.poll_sec):
            self.poll_once()
            self.load_model()
            self.run_history()

    def stop(self) -> None:
        self._stop.set()
        if self._hist_proc is not None and self._hist_proc.poll() is None:
            self._hist_proc.terminate()

    # -- decisions -----------------------------------------------------------------
    def decision(self, ev: Event) -> str:
        lab = self.dial.labels.get(ev.id)
        if lab is not None:
            return "right" if lab["correct"] else "wrong"
        return self.dial.decide(ev.kind, ev.risk, self.audit.get(ev.id, False))

    def label(self, event_id: str, correct: bool) -> dict:
        with self._lock:
            ev = self.events.get(event_id)
            if ev is None:
                raise KeyError(event_id)
            d = self.compact(ev)
            d["audit"] = self.audit.get(ev.id, False)
            return self.dial.add_label(d, correct)

    # -- UI settings ---------------------------------------------------------------
    def ui(self) -> dict:
        try:
            with open(self.ui_path) as f:
                return dict(DEFAULT_UI, **validate(json.load(f)))
        except (OSError, ValueError):
            return dict(DEFAULT_UI)

    def set_ui(self, patch: dict) -> dict:
        cur = self.ui()
        cur.update(validate(patch))
        with open(self.ui_path, "w") as f:
            json.dump(cur, f, indent=1)
        return cur

    # -- jobs ----------------------------------------------------------------------
    def label_job(self, job_id: str, correct: bool) -> dict:
        with self._lock:
            job = self._jobs.get(job_id) if hasattr(self, "_jobs") else None
            if job is None:
                raise KeyError(job_id)
            rec = self.dial.add_label({"id": job.id, "risk": job.risk, "kind": "job", "audit": True,
                                       "agent": job.agent, "summary": job.goal}, correct)
        self.run_history(force=True)     # refit with your click (cheap: unchanged files are cached)
        return rec

    def _why(self, j, decision: str, d: Optional[dict], clicked: Optional[bool], auto: Optional[dict]) -> str:
        """One plain line: why this job is, or is not, bringing you in."""
        L = self.learner
        one_in = "every job" if self.budget >= 1 else f"1 in {round(1 / self.budget)}"
        app = {"claude-code": "Claude Code", "codex": "Codex"}.get(j.agent, j.agent)
        if j.verdict == "asked":
            if auto and auto.get("would"):
                return ("Would auto-answer “go ahead” in hands-free mode: this job ranks low on risk. "
                        "Hands-free is off, so it still waits for you in " + app + ".")
            if auto and auto.get("why"):
                return "Waiting for you: " + auto["why"] + ". Answer it in " + app + "."
            return "Waiting: it asked you a question and stopped. Answer it in " + app + "."
        if clicked is not None:
            return "Not asking: you already answered (" + ("fine" if clicked else "not right") + ")"
        if decision == "answered":
            if j.interrupted:
                return "You stepped in yourself (counts toward your " + one_in + ")"
            q = ("“" + j.evidence[:40] + ("…" if len(j.evidence) > 40 else "") + "”") if j.evidence else ""
            if j.label == "right":
                return f"Not asking: your reply {q} marked it fine" if q else "Not asking: " + j.label_why
            return f"Not asking: your reply {q} already said it was not right" if q else "Not asking: you already said it was not right"
        if not j.ended:
            if j.verdict == "needs_you":
                risky = [e for st in j.stages for e in st.events if e.risk >= 0.8]
                if risky:
                    w = plain_risk(risky[-1].reasons).split(";")[0]
                    return "Asking now: it " + w[:1].lower() + w[1:] + ", which always comes to you"
                return "Asking now: " + j.reason[:1].lower() + j.reason[1:]
            if j.verdict == "fixing":
                return "Not asking yet: it is fixing a failed check on its own"
            return "Not asking yet: still working, nothing has gone wrong"
        if j.verdict == "stopped":
            return "You stepped in yourself (counts toward your " + one_in + ")"
        if d is None:
            return ""
        if d.get("lesson"):
            return "Asking: it tripped a lesson from your past correction: “" + d["lesson"]["rule"][:80] + "”"
        if d["rule"]:
            risky = [e for st in j.stages for e in st.events if e.risk >= 0.8]
            w = plain_risk(risky[-1].reasons if risky else []).split(";")[0]
            return "Asking: it " + w[:1].lower() + w[1:] + ", which always comes to you (counts toward your " + one_in + ")"
        if not L.learned:
            lead = f"Caliper is still learning ({L.n} of {MIN_LABELS} replies)"
            return ("Asking: " + lead + "; this one ranks among your riskiest recent jobs") if d["flag"] else \
                ("Running on its own: " + lead + "; nothing stood out")
        p = d["p"]
        one = max(2, round(1 / max(p, 1e-3)))
        task = TASK_WORDS.get(job_features(j)["task"], "other")
        if d["flag"]:
            return (f"Asking: about 1 in {one} {app} {task} jobs like this go wrong, among your riskiest recent "
                    f"jobs; it fits your {one_in}")
        return f"Running on its own: about 1 in {one} jobs like this go wrong, lower than the ones it saves you for"

    def jobs_state(self, hours: float = 6.0, now: Optional[float] = None) -> dict:
        """Jobs grouped for the screen: waiting for your answer, check this, running,
        finished-unread, earlier."""
        now = now or time.time()
        since = now - hours * 3600
        with self._lock:
            by_session: Dict[str, List[Event]] = defaultdict(list)
            for e in self.events.values():
                by_session[e.parent or e.session].append(e)   # a sub-agent's steps belong to its parent's job
            jobs = []
            for sess, evs in by_session.items():
                evs.sort(key=lambda e: (e.ts, e.step))
                if evs[-1].ts < since:
                    continue
                for j in build_jobs(evs, now, None):
                    if j.headless:
                        continue          # started by a script, nobody to bring in
                    if j.label == "unknown" and j.followup is not None and not j.interrupted:
                        said = next((e.summary for e in reversed(j.events) if e.kind == "message"), "")
                        got = self.judge.reply_label(j.id, said, j.followup.detail or j.followup.summary)
                        if got and got[0] in ("right", "wrong"):
                            j.label, j.label_why = got[0], "the local model read your reply"
                    if j.last >= since:
                        jobs.append(j)
            self._jobs = {j.id: j for j in jobs}
            learner = self.learner
        implicit = {j.id: (j.trust, j.label == "right") for j in jobs
                    if j.ended and j.label in ("right", "wrong")}
        self.dial.set_implicit(implicit)
        asks = self.ask_labels()
        kept = [l for l in self.lessons.all() if l.get("status") == "kept" and l.get("check")]
        out = {"waiting": [], "check": [], "running": [], "unread": [], "earlier": []}
        for j in sorted(jobs, key=lambda j: -j.last):
            lab = self.dial.labels.get(j.id)
            clicked = lab["correct"] if lab and lab.get("source", "clicked") == "clicked" else None
            answered = clicked is not None or (j.ended and j.label in ("right", "wrong"))
            d, auto = None, None
            if j.verdict == "asked":
                decision = "waiting"
                f = job_features(j)
                d = learner.decide(f)
                auto = self.auto_answer_state(f, d, j.asked)
            elif answered:
                decision = "answered"
            elif not j.ended:
                decision = "ask" if j.verdict == "needs_you" else "watch"
            elif j.verdict == "stopped":
                decision = "pass"
            else:
                d = learner.decide(job_features(j))
                hit = self._lesson_hit(j, kept)
                if hit is not None:
                    d = dict(d, flag=True, lesson=hit)
                if d["flag"]:
                    decision = "ask"
                    if j.verdict == "done_good":
                        j.verdict = "done_check"
                        j.reason = "Finished; ranks among your riskiest recent jobs"
                else:
                    decision = "pass"
                    if j.verdict == "done_check":
                        j.verdict = "done_good"
            dd = job_dict(j, decision, clicked, j.id in self.seen)
            dd["why"] = self._why(j, decision, d, clicked, auto)
            if auto is not None:
                dd["auto"] = auto
                if j.id in asks:
                    dd["auto_label"] = asks[j.id]
            if d is not None:
                dd["score"] = round(d["p"], 4)
            # Free signals first: the agent's own plan gives the stages. The local judge (if
            # running) is asked only when there is no plan and the job needs a verdict.
            has_plan = any(e.kind == "plan" for e in j.events)
            if not has_plan and decision in ("ask", "waiting"):
                summ = self.judge.summary(j)
                if summ:
                    dd["detail_stages"] = dd["stages"]
                    dd["stages"] = summ["stages"]
                    dd["judge"] = {"goal": summ["goal"], "why": summ["why"]}
            if decision == "waiting":
                out["waiting"].append(dd)
            elif decision == "ask":
                out["check"].append(dd)
            elif not j.ended:
                out["running"].append(dd)
            elif not dd["seen"] and now - j.last < 24 * 3600:
                out["unread"].append(dd)
            else:
                out["earlier"].append(dd)
        out["earlier"] = out["earlier"][:60]
        out["counts"] = {k: len(v) for k, v in out.items() if isinstance(v, list)}
        out["promise"] = self.promise()
        return out

    def _lesson_hit(self, j, kept: List[dict]) -> Optional[dict]:
        """A kept lesson from your past corrections whose check this job's trace trips."""
        if not kept:
            return None
        task = job_features(j)["task"]
        tr = None
        for l in kept:
            if not applies(l, job_root(j), task):
                continue
            if l.get("holdout") and arm(j.id, l["id"]) == "holdout":
                continue
            tr = tr or trace_of(j)
            if fires(l, tr):
                return l
        return None

    def lessons_panel(self) -> List[dict]:
        out = []
        for l in self.lessons.all():
            if l.get("raw"):
                continue
            s = l.get("shadow", {})
            out.append({"id": l["id"], "project": l["project"], "rule": l["rule"], "status": l.get("status"),
                        "fired": s.get("fired", 0), "caught": s.get("fired_wrong", 0), "check": bool(l.get("check"))})
        order = {"kept": 0, "testing": 1, "retired": 2}
        out.sort(key=lambda x: (order.get(x["status"], 3), -x["fired"]))
        return out

    def lessons_diff(self, project: str, cwd: str) -> str:
        """Proposed addition to the project's AGENTS.md or CLAUDE.md. Never written."""
        ls = [l for l in self.lessons.load(project)]
        for name in ("AGENTS.md", "CLAUDE.md"):
            path = os.path.join(cwd, name)
            if os.path.exists(path):
                return proposed_diff(path, ls)
        return proposed_diff(os.path.join(cwd, "AGENTS.md"), ls)

    def promise(self) -> dict:
        """The involvement budget, how it has held on your past jobs (prequential), and the
        consequence: how often jobs it ran on its own turned out wrong."""
        s = self.history_summary or {}
        L = self.learner
        groups = [dict(g, task_words=TASK_WORDS.get(g["task"], g["task"])) for g in s.get("groups", []) if g["n"] >= 10]
        asks = self.ask_labels()
        return {
            "budget": self.budget, "stops": STOPS, "measured_budget": s.get("budget"),
            "level": autonomy_level(self.budget),
            "learned_from": L.n, "min_labels": MIN_LABELS, "learning": L.n < MIN_LABELS,
            "jobs_read": s.get("jobs", 0), "from_replies": s.get("from_replies", 0),
            "from_clicks": s.get("from_clicks", 0), "ask_labels": len(asks),
            "ask_yes": sum(1 for v in asks.values() if v), "days": s.get("days"),
            "all": s.get("all"), "week": s.get("week"), "flag_share": L.r,
            "groups": groups[:12], "history": self.history_progress(),
            "judge": self.judge.usable(), "auto_answer": self.ui().get("auto_answer", "off"),
            "lessons": self.lessons_panel()[:10],
            "lessons_raw": sum(1 for l in self.lessons.all() if l.get("raw")),
        }

    # -- readout -------------------------------------------------------------------
    def compact(self, ev: Event, with_detail: bool = False) -> dict:
        d = {"id": ev.id, "agent": ev.agent, "session": ev.session, "project": ev.project,
             "step": ev.step, "kind": ev.kind, "summary": ev.summary, "ts": ev.ts,
             "risk": ev.risk, "reasons": ev.reasons, "is_error": ev.is_error}
        if with_detail:
            d["detail"] = ev.detail[:280]
            d["result"] = ev.result[:200]
        return d

    def state(self, hours: float = 2.0, per_lane: int = 40, now: Optional[float] = None) -> dict:
        now = now or time.time()
        since = now - hours * 3600
        with self._lock:
            evs = [e for e in self.events.values() if e.ts >= since]
            evs.sort(key=lambda e: (e.ts, e.step))
            lanes: Dict[str, dict] = {}
            queue: List[dict] = []
            decisions: List[str] = []
            for e in evs:
                dec = self.decision(e)
                if e.kind in GATED_KINDS and dec not in ("right", "wrong"):
                    decisions.append(dec)
                meta = self.lane_meta.get(e.session, {})
                lane = lanes.setdefault(e.session, {
                    "key": e.session, "agent": e.agent,
                    "project": meta.get("project") or e.project,
                    "parent": meta.get("parent", ""), "session_short": e.session[-8:],
                    "counts": {"pass": 0, "ask": 0, "stop": 0, "right": 0, "wrong": 0},
                    "events": deque(maxlen=per_lane)})
                lane["counts"][dec] = lane["counts"].get(dec, 0) + 1
                c = self.compact(e)
                c["decision"] = dec
                lane["events"].append(c)
                lane["last"] = c
                if dec in ("ask", "stop"):
                    q = self.compact(e, with_detail=True)
                    q["decision"] = dec
                    q["audit"] = self.audit.get(e.id, False) and e.kind in GATED_KINDS
                    queue.append(q)
            out_lanes = []
            for lane in lanes.values():
                age = now - lane["last"]["ts"]
                lane["state"] = "running" if age < RUNNING_SEC else ("idle" if age < IDLE_SEC else "quiet")
                lane["events"] = list(lane["events"])
                lane["waiting"] = lane["counts"]["ask"] + lane["counts"]["stop"]
                out_lanes.append(lane)
            out_lanes.sort(key=lambda l: -l["last"]["ts"])
            queue.sort(key=lambda q: (q["decision"] != "stop", -q["ts"]))
        status = getattr(self.scorer, "status", None)
        jobs = self.jobs_state(hours=max(hours, 12.0), now=now)
        readout = self.dial.readout(decisions[-400:])
        return {
            "jobs": jobs,
            "now": now, "hours": hours, "lanes": out_lanes, "queue": queue[:60],
            "queue_total": len(queue), "dial": readout,
            "scorer": status() if callable(status) else {"name": getattr(self.scorer, "name", "?")},
            "scorer_name": getattr(self.scorer, "name", "?"),
            "connectors": [{"agent": c.agent, "available": c.available()} for c in self.connectors],
        }
