"""The trust dial: turns "at most α of what you let pass may be wrong" into a threshold.

How the promise is kept
-----------------------
* Every gated step gets trust = 1 - risk from the scorer.
* A small random share of steps is shown to the user as a SPOT CHECK, chosen by a
  coin flip that ignores the score. The user's Right/Wrong on those spot checks is an
  unbiased sample of (trust, correct) pairs, which is exactly what
  `caliper.trust.gate.calibrate` needs: it picks the lowest trust threshold whose
  exact one-sided Clopper-Pearson upper bound on the error among passed steps is
  <= α, at confidence 1 - δ.
* Labels on steps that were popped because they looked risky are kept (they tell us
  how often a flag was right) but are NOT used for the bound: they are not a random
  sample, and using them would bias the promise.
* Until the spot checks support a threshold, the gate uses a cautious default and
  the UI says "calibrating: N of M labels". M = ceil(ln δ / ln(1-α)) is the fewest
  spot checks that can support α at all (all of them right).
* Some steps always ask, whatever the dial: risk >= HARD_STOP (rm -rf, force push,
  DROP TABLE, curl | sh ...).

Scope of the promise: edits, commands, web actions and other tool calls. File reads
and the agent's own chat messages are shown but not gated (messages that say the
agent is unsure are still raised as a heads-up).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from typing import Dict, List, Optional

from ..trust.gate import CalibratedGate, calibrate

DIAL_STOPS = [0.01, 0.02, 0.05, 0.10, 0.20]
DEFAULT_ALPHA = 0.05
DELTA = 0.10                     # the promise holds with 90% confidence
DEFAULT_PASS_RISK = 0.20         # before calibration: pass only steps with risk < 0.20
HARD_STOP = 0.80                 # always ask at or above this risk
HEADS_UP = 0.50                  # ungated kinds (messages) surface at or above this
AUDIT_RATE_CALIBRATING = 0.10    # spot-check share while calibrating
AUDIT_RATE_CALIBRATED = 0.03     # afterwards: enough to watch for drift
GATED_KINDS = ("edit", "command", "web", "other")


def labels_needed(alpha: float, delta: float = DELTA) -> int:
    """Fewest spot checks (all correct) for which the CP bound can reach alpha.

    With zero errors the one-sided bound is 1 - delta**(1/n) <= alpha.
    """
    return int(math.ceil(math.log(delta) / math.log(1.0 - alpha) - 1e-9))


def coin(event_id: str, salt: str = "spot") -> float:
    """Deterministic uniform [0,1) from the event id: independent of the score."""
    h = hashlib.sha256(f"{salt}:{event_id}".encode()).hexdigest()
    return int(h[:12], 16) / float(16 ** 12)


def autonomy_level(budget: float) -> Dict[str, str]:
    """The autopilot level of an involvement budget (the dial: share of jobs that bring
    you in). Same mapping as the README: every job = L2; 1 in 3 and 1 in 5 = L3;
    1 in 10 and 1 in 20 = L4. L0, L1 and L5 are not on the dial."""
    if budget >= 0.5:
        return {"level": "L2", "label": "Supervised",
                "text": "Every job comes to you; you watch it work."}
    if budget >= 0.15:
        return {"level": "L3", "label": "Conditional",
                "text": "Its questions, risky steps and the jobs Caliper flags come to you."}
    return {"level": "L4", "label": "Calibrated",
            "text": "Most jobs run end to end; the ones most likely wrong come to you, "
                    "and the error rate of the rest is shown."}


class TrustDial:
    """Holds α, the labels, and the fitted gate. Thread-safe; persists to data_dir."""

    def __init__(self, data_dir: str, alpha: Optional[float] = None, delta: float = DELTA):
        self.dir = data_dir
        os.makedirs(self.dir, exist_ok=True)
        self.labels_path = os.path.join(self.dir, "labels.jsonl")
        self.settings_path = os.path.join(self.dir, "settings.json")
        self.delta = delta
        self._lock = threading.Lock()
        self.labels: Dict[str, dict] = {}
        self.implicit: Dict[str, tuple] = {}   # job id -> (trust, correct), from your next message
        self._load()
        self.alpha = alpha or self._settings().get("alpha", DEFAULT_ALPHA)
        self.gate: CalibratedGate = calibrate([], self.alpha, self.delta)
        self.refit()

    # -- persistence ---------------------------------------------------------------
    def _settings(self) -> dict:
        try:
            with open(self.settings_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _load(self) -> None:
        if not os.path.exists(self.labels_path):
            return
        with open(self.labels_path) as f:
            for line in f:
                try:
                    r = json.loads(line)
                    self.labels[r["id"]] = r       # last verdict for an id wins
                except (ValueError, KeyError):
                    continue

    # -- dial ----------------------------------------------------------------------
    def set_alpha(self, alpha: float) -> None:
        alpha = float(alpha)
        if not 0.0 < alpha < 1.0:
            raise ValueError("alpha must be in (0, 1)")
        with self._lock:
            self.alpha = alpha
            s = self._settings()
            s["alpha"] = alpha
            with open(self.settings_path, "w") as f:
                json.dump(s, f)
        self.refit()

    def spot_samples(self) -> List[tuple]:
        out = [(r["trust"], r["correct"]) for r in self.labels.values() if r.get("audit")]
        out += [v for k, v in self.implicit.items() if k not in self.labels]
        return out

    def set_implicit(self, implicit: Dict[str, tuple]) -> None:
        """Labels read from your follow-up messages. Refit only when they change."""
        if implicit != self.implicit:
            self.implicit = dict(implicit)
            self.refit()

    def label_sources(self) -> Dict[str, int]:
        clicked = sum(1 for r in self.labels.values() if r.get("audit") and r.get("source", "clicked") == "clicked")
        history = sum(1 for r in self.labels.values() if r.get("audit") and r.get("source") == "implicit")
        live = sum(1 for k in self.implicit if k not in self.labels)
        return {"clicked": clicked, "implicit": history + live}

    def refit(self) -> None:
        with self._lock:
            self.gate = calibrate(self.spot_samples(), alpha=self.alpha, delta=self.delta)

    @property
    def calibrated(self) -> bool:
        return self.gate.feasible

    @property
    def tau(self) -> float:
        """Trust threshold in force: pass iff trust >= tau."""
        return self.gate.tau if self.gate.feasible else 1.0 - DEFAULT_PASS_RISK

    def audit_rate(self) -> float:
        return AUDIT_RATE_CALIBRATED if self.calibrated else AUDIT_RATE_CALIBRATING

    # -- decisions -----------------------------------------------------------------
    def decide(self, kind: str, risk: float, audit: bool) -> str:
        """'pass' | 'ask' (amber) | 'stop' (red). Labels are applied by the caller."""
        if kind not in GATED_KINDS:
            return "ask" if risk >= HEADS_UP else "pass"
        if risk >= HARD_STOP:
            return "stop"
        if 1.0 - risk < self.tau:
            return "ask"
        if audit:
            return "ask"
        return "pass"

    def add_label(self, ev: dict, correct: bool) -> dict:
        trust = 1.0 - float(ev["risk"])
        rec = {
            "id": ev["id"], "trust": round(trust, 4), "correct": bool(correct),
            "audit": bool(ev.get("audit")) and ev.get("kind") in GATED_KINDS + ("job",),
            "source": "clicked",
            "passed": trust >= self.tau and float(ev["risk"]) < HARD_STOP,
            "alpha": self.alpha, "ts": time.time(),
            "agent": ev.get("agent"), "kind": ev.get("kind"),
            "summary": ev.get("summary", "")[:160],   # already redacted
        }
        with self._lock:
            self.labels[rec["id"]] = rec
            with open(self.labels_path, "a") as f:
                f.write(json.dumps(rec) + "\n")
        self.refit()
        return rec

    # -- readout -------------------------------------------------------------------
    def readout(self, recent_decisions: List[str]) -> dict:
        spot = [r for r in self.labels.values() if r.get("audit")]
        passed = [r for r in spot if r.get("passed")]
        wrong_passed = sum(1 for r in passed if not r["correct"])
        flagged = [r for r in self.labels.values() if not r.get("audit")]
        n = len(recent_decisions)
        asks = sum(1 for d in recent_decisions if d in ("ask", "stop"))
        need = labels_needed(self.alpha, self.delta)
        src = self.label_sources()
        if src["implicit"] and src["clicked"]:
            on = f"{src['implicit']} replies you wrote and {src['clicked']} clicks"
        elif src["implicit"]:
            on = f"{src['implicit']} replies you wrote (read automatically, so a little noisy)"
        else:
            on = f"{src['clicked']} answers you clicked"
        return {
            "label_sources": src, "calibrated_on": on,
            "alpha": self.alpha, "delta": self.delta, "stops": DIAL_STOPS,
            "calibrated": self.calibrated,
            "spot_labels": len(self.spot_samples()), "labels_needed": need,
            "tau": None if math.isinf(self.tau) else round(self.tau, 4),
            "bound": round(self.gate.accepted_error_bound, 4) if self.calibrated else None,
            "realised": {"wrong": wrong_passed, "n": len(passed),
                         "rate": (wrong_passed / len(passed)) if passed else None},
            "flag_precision": {"wrong": sum(1 for r in flagged if not r["correct"]),
                               "n": len(flagged)},
            "review_per_100": round(100.0 * asks / n, 1) if n else None,
            "audit_rate": self.audit_rate(),
        }
