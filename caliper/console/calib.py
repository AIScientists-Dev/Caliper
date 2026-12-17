"""How often you get pulled in, and what happens to the jobs it runs on its own.

The dial is an INVOLVEMENT BUDGET b: the share of jobs in which you get pulled in. Today
perhaps 5 of every 10 jobs involve you; set "1 in 10" and Caliper only brings you in on
the jobs it ranks most in need, so that over time about 1 job in 10 involves you.

What counts as involvement (per job; any one of them counts once):
  asked     the agent stopped and asked you something (a question, a permission)
  stepped   you interrupted the agent or stepped in while it was still working
  rule      a hard safety rule fired (force push, rm -rf, publishing, cloud deletes...):
            these always come to you, whatever the budget
  flagged   Caliper surfaced the job for checking because it ranked high on need
Questions, interruptions and rules happen on their own; they eat into the budget first,
and Caliper flags only with what is left.

1. Score. A small logistic regression estimates P(job turns out wrong) from what the job
   looked like: agent and model, kind of work (code / website / writing / data / setup /
   other, keyword rules on the request), agent x kind, number of stages, files and
   commands, failures and whether they were fixed, whether the agent said it was unsure,
   how long it took, the project (if seen often), and how many kept lessons from your
   past corrections its trace trips (lessons.py). Stage results are features; the
   job is the unit. Fitted online (AdaGrad, L2), standard library only. Before 30
   labelled jobs the rule-based risk score ranks instead.

2. Threshold by rank. A job is flagged when its score is in the top r of recent jobs
   (the r-quantile of the last WINDOW scores), so the score need not be a calibrated
   probability, only rank jobs well.

3. Online adaptive control (in the style of Gibbs & Candes 2021, adaptive conformal
   inference). After each job, with I = 1 if it involved you in any way:
       r <- clip(r + gamma * (b - I), -1, 1)      (r <= 0: flag nothing)
   If you were involved more than the budget allows (lots of questions or
   interruptions), r shrinks and Caliper flags less; if less, it flags more. While r
   stays inside (-1, 1),  | mean(I) - b | <= (2 + gamma) / (gamma * T)  over T jobs,
   whatever the drift. If questions, interruptions and rules alone exceed b, r runs to
   -1 and the screen says so plainly: the budget cannot be met by flagging less.

4. Consequence, measured honestly. The error side is reported, not promised: among jobs
   that ran on their own (no involvement), how many you later called wrong (from your
   next reply), with a 90% interval, per agent x kind where there are at least 10.
   Everything is prequential: each job is decided with the model, window and r as they
   were before it, then learned from.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict, deque
from typing import Deque, Dict, List, Optional, Tuple

MIN_LABELS = 30        # before this many labelled jobs: rank by the rule-based risk score
WINDOW = 200           # recent scores the rank threshold is taken from
GAMMA = 0.05           # step size of the adaptive flag share
DEFAULT_BUDGET = 0.10
STOPS = [0.05, 0.10, 0.20, 1 / 3, 1.0]
Z90 = 1.645


# ---------------------------------------------------------------- features ---------
def model_family(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"[-_]?\d{8}$", "", n)          # drop date suffixes
    return n or "unknown"


def featurize(r: dict, project_counts: Dict[str, int]) -> Dict[str, float]:
    a, t = r.get("agent", "?"), r.get("task", "other")
    proj = r.get("project", "")
    return {
        "bias": 1.0,
        "agent=" + a: 1.0,
        "task=" + t: 1.0,
        "agent_task=" + a + "|" + t: 1.0,
        "model=" + model_family(r.get("model", "")): 1.0,
        "project=" + (proj if project_counts.get(proj, 0) >= 15 else "(rare)"): 1.0,
        "log_stages": math.log1p(r.get("stages", 0)),
        "log_files": math.log1p(r.get("files", 0)),
        "log_commands": math.log1p(r.get("commands", 0)),
        "log_failures": math.log1p(r.get("failures", 0)),
        "unfixed": float(r.get("unfixed", 0) > 0),
        "unsure": float(r.get("unsure", 0)),
        "log_minutes": math.log1p(r.get("minutes", 0.0)),
        "heuristic": float(r.get("heuristic", 0.0)),
        "lesson_hits": math.log1p(r.get("lesson_hits", 0)),
    }


def group_of(r: dict) -> str:
    return r.get("agent", "?") + "|" + r.get("task", "other")


def involvement(r: dict, flagged: bool) -> List[str]:
    """Which kinds of involvement this job had ('asked', 'stepped', 'rule', 'flagged')."""
    out = []
    if r.get("asked"):
        out.append("asked")
    if r.get("stepped"):
        out.append("stepped")
    if r.get("risky"):
        out.append("rule")
    if flagged and not r.get("risky"):
        out.append("flagged")
    return out


def wilson(k: int, n: int, z: float = Z90) -> Tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


# ------------------------------------------------------------------ model ----------
class OnlineLogit:
    """Logistic regression on sparse dict features, AdaGrad + L2. Standard library only."""

    def __init__(self, lr: float = 0.25, l2: float = 1e-3, w: Optional[dict] = None):
        self.lr, self.l2 = lr, l2
        self.w: Dict[str, float] = dict(w or {"bias": -2.0})   # start near a 12% base rate
        self.g2: Dict[str, float] = defaultdict(float)

    def predict(self, x: Dict[str, float]) -> float:
        z = sum(self.w.get(k, 0.0) * v for k, v in x.items())
        z = max(-30.0, min(30.0, z))
        return 1.0 / (1.0 + math.exp(-z))

    def update(self, x: Dict[str, float], y: float) -> None:
        err = self.predict(x) - y
        for k, v in x.items():
            g = err * v + self.l2 * self.w.get(k, 0.0)
            self.g2[k] += g * g
            self.w[k] = self.w.get(k, 0.0) - self.lr * g / math.sqrt(self.g2[k] + 1e-8)


# ---------------------------------------------------------------- learner ----------
class Learner:
    """Scores jobs, flags the top r of recent ones, adapts r to the involvement budget.
    Feed finished jobs in time order: decide(r) first, then observe(r, decision)."""

    def __init__(self, budget: float = DEFAULT_BUDGET, gamma: float = GAMMA):
        self.budget = budget
        self.gamma = gamma
        self.r = budget / 2.0                 # flag share; starts modest and adapts
        self.model = OnlineLogit()
        self.project_counts: Dict[str, int] = defaultdict(int)
        self.n = 0                            # labelled jobs learned from
        self.window: Deque[float] = deque(maxlen=WINDOW)
        self.seen = 0                         # jobs observed (labelled or not)

    # -- decide --------------------------------------------------------------------
    @property
    def learned(self) -> bool:
        return self.n >= MIN_LABELS

    def score(self, r: dict) -> float:
        if not self.learned:
            return float(r.get("heuristic", 0.0))
        return self.model.predict(featurize(r, self.project_counts))

    def cut(self) -> float:
        """Score above which a job is flagged now (top r of recent jobs; ties stay unflagged,
        and the adaptive share makes up for them)."""
        if self.budget >= 1.0:
            return -1.0                       # 'every job'
        if not self.window or self.r <= 0.0:
            return 2.0                        # flag nothing
        xs = sorted(self.window)
        k = int(math.floor((1.0 - self.r) * len(xs)))
        return xs[k] if k < len(xs) else 2.0

    def decide(self, r: dict) -> dict:
        """{'flag': bool, 'rule': bool, 'p': score, 'cut': threshold} for a finished job."""
        p = self.score(r)
        c = self.cut()
        rule = bool(r.get("risky"))
        return {"flag": rule or p > c, "rule": rule, "p": p, "cut": c}

    # -- learn ---------------------------------------------------------------------
    def observe(self, r: dict, d: dict) -> List[str]:
        """Update the flag share from this job's involvement, and the model from its label."""
        kinds = involvement(r, d["flag"])
        involved = 1.0 if kinds else 0.0
        # r may go below 0 ("in debt": flag nothing until spontaneous involvement is paid
        # back). Clipping at 0 would quietly let the involvement rate run over budget.
        self.r = min(1.0, max(-1.0, self.r + self.gamma * (self.budget - involved)))
        was_learned = self.learned
        self.window.append(d["p"])
        self.seen += 1
        lab = r.get("label")
        if lab in ("right", "wrong"):
            self.model.update(featurize(r, self.project_counts), float(lab == "wrong"))
            self.project_counts[r.get("project", "")] += 1
            self.n += 1
            if self.learned and not was_learned:
                self.window.clear()           # switch from the rule score to the model score
        return kinds

    def set_budget(self, budget: float) -> None:
        self.budget = budget

    # -- persistence ---------------------------------------------------------------
    def to_json(self) -> dict:
        return {"budget": self.budget, "gamma": self.gamma, "r": self.r, "n": self.n,
                "w": self.model.w, "window": list(self.window), "projects": dict(self.project_counts),
                "seen": self.seen}

    @classmethod
    def from_json(cls, d: dict) -> "Learner":
        L = cls(budget=d.get("budget", DEFAULT_BUDGET), gamma=d.get("gamma", GAMMA))
        L.r = d.get("r", L.r)
        L.n = d.get("n", 0)
        L.seen = d.get("seen", 0)
        L.model = OnlineLogit(w=d.get("w"))
        L.window = deque(d.get("window", []), maxlen=WINDOW)
        L.project_counts = defaultdict(int, d.get("projects", {}))
        return L


def tally(rows: List[Tuple[dict, List[str]]]) -> dict:
    """Involvement and outcome counts over (record, involvement kinds) rows."""
    n = len(rows)
    kinds = {"asked": 0, "stepped": 0, "rule": 0, "flagged": 0}
    involved = 0
    alone = [r for r, k in rows if not k]
    for _, k in rows:
        involved += bool(k)
        for x in k:
            kinds[x] += 1
    lab = [r for r in alone if r.get("label") in ("right", "wrong")]
    wrong = sum(1 for r in lab if r["label"] == "wrong")
    lo, hi = wilson(wrong, len(lab))
    return {"jobs": n, "involved": involved, "kinds": kinds,
            "rate": (involved / n) if n else None,
            "rule_only_rate": (sum(1 for _, k in rows if "rule" in k) / n) if n else None,
            "alone": len(alone), "alone_labelled": len(lab), "alone_wrong": wrong,
            "alone_error": (wrong / len(lab)) if lab else None, "alone_lo": lo, "alone_hi": hi}


def prequential(records: List[dict], budget: float, gamma: float = GAMMA,
                week_from: Optional[float] = None) -> Tuple[Learner, dict]:
    """Run over past jobs in time order. Each job is decided BEFORE it is learned from;
    those decisions are what the screen reports."""
    L = Learner(budget=budget, gamma=gamma)
    recs = sorted(records, key=lambda r: r.get("ts", 0.0))
    rows: List[Tuple[dict, List[str]]] = []
    for r in recs:
        d = L.decide(r)
        rows.append((r, L.observe(r, d)))
    allt = tally(rows)
    last = recs[-1]["ts"] if recs else 0.0
    week_from = week_from if week_from is not None else last - 7 * 86400
    week = tally([x for x in rows if x[0].get("ts", 0.0) >= week_from])
    month = tally([x for x in rows if x[0].get("ts", 0.0) >= last - 30 * 86400])
    # Jobs it ran on its own, by agent x kind of work, after the first 30 labels
    # (before that the threshold was still being set).
    groups: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    nlab = 0
    for r, k in rows:
        if r.get("label") in ("right", "wrong"):
            nlab += 1
            if nlab > MIN_LABELS and not k:
                g = groups[group_of(r)]
                g[0] += 1
                g[1] += int(r["label"] == "wrong")
    glist = []
    for key, (n, w) in sorted(groups.items(), key=lambda kv: -kv[1][0]):
        lo, hi = wilson(w, n)
        glist.append({"agent": key.split("|")[0], "task": key.split("|")[1], "n": n, "wrong": w,
                      "lo": lo, "hi": hi})
    summary = {"budget": budget, "r": L.r, "all": allt, "week": week, "month": month, "groups": glist,
               "labelled": L.n, "cut": L.cut()}
    return L, summary
