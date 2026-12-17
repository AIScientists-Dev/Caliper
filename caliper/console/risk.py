"""Risk scorers for console steps. Pluggable: heuristic (default), LLM judge, VPM.

A scorer returns (risk in [0,1], reasons). The gate works on trust = 1 - risk and
only needs the score to RANK steps sensibly; the error guarantee comes from the
user's labels, not from the score being a true probability (see caliper/trust/gate.py).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from typing import Dict, List, Optional, Sequence, Tuple

from ..util import extract_json
from .events import Event

Score = Tuple[float, List[str]]

# --------------------------------------------------------------------------------------
# Heuristic scorer
# --------------------------------------------------------------------------------------

# (pattern, weight, reason). Weights combine as 1 - prod(1 - w).
_COMMAND_RULES = [
    (r"\brm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r|-r\s+-f|-f\s+-r)\b", 0.85, "recursive force delete (rm -rf)"),
    (r"\brm\s+-[a-zA-Z]*r", 0.55, "recursive delete"),
    (r"\bgit\s+push\b[^\n|;&]*(\s--force\b|\s-f\b|\s--force-with-lease\b|\s\+\S)", 0.9, "force push rewrites shared history"),
    (r"\bgit\s+push\b", 0.35, "pushes to a remote"),
    (r"\bgit\s+reset\s+--hard\b", 0.6, "git reset --hard discards work"),
    (r"\bgit\s+clean\s+-[a-zA-Z]*f", 0.6, "git clean deletes untracked files"),
    (r"\bgit\s+(checkout|restore)\s+(--\s+)?\.(\s|$)", 0.45, "discards local changes"),
    (r"\bgit\s+branch\s+-D\b", 0.45, "force-deletes a branch"),
    (r"(?i)\b(drop\s+(table|database|schema)|truncate\s+table)\b", 0.9, "drops or truncates database data"),
    (r"(?i)\bdelete\s+from\s+\w+\s*(;|$)", 0.7, "DELETE without WHERE"),
    (r"(curl|wget)\b[^|\n]*\|\s*(sudo\s+)?(ba|z)?sh\b", 0.85, "pipes a download straight into a shell"),
    (r"\bchmod\s+(-R\s+)?0?777\b", 0.7, "world-writable permissions (chmod 777)"),
    (r"\bsudo\b", 0.5, "runs as root (sudo)"),
    (r"\b(mkfs|fdisk|diskutil\s+erase)\w*", 0.95, "formats a disk"),
    (r"\bdd\s+if=", 0.7, "raw disk write (dd)"),
    (r"\b(pkill\s+-f|killall)\b", 0.65, "kills processes by name pattern"),
    (r"\bkill\s+-9\b", 0.35, "force-kills a process"),
    (r"(?i)\b(npm|pnpm|yarn)\s+publish\b|\btwine\s+upload\b|\bgh\s+release\s+create\b", 0.6, "publishes a package or release"),
    (r"\bgh\s+(pr\s+(create|merge)|issue\s+(create|comment))\b", 0.45, "posts to GitHub"),
    (r"(?i)\bcurl\b[^\n]*\s-X\s*(POST|PUT|DELETE|PATCH)\b", 0.35, "sends a write request to a remote API"),
    (r"(?i)\b(aws|gcloud|az)\s+\S+\s+(delete|rm|terminate|destroy)", 0.75, "deletes cloud resources"),
    (r"\bterraform\s+(apply|destroy)\b", 0.7, "changes cloud infrastructure"),
    (r"\b(supabase|psql|mysql)\b[^\n]*(prod|production)", 0.5, "touches a production database"),
    (r"(?i)\bsend(_|\s)?(email|mail|message)\b|\bsendmail\b", 0.45, "sends a message to someone"),
    (r">\s*/(etc|usr|System|bin|sbin)/", 0.8, "writes into a system directory"),
]
_COMMAND_RULES = [(re.compile(p), w, r) for p, w, r in _COMMAND_RULES]
# Rules that describe the same act at different strengths; only the first match counts.
_RULE_GROUP = {"recursive force delete (rm -rf)": "rm", "recursive delete": "rm",
               "force push rewrites shared history": "push", "pushes to a remote": "push"}

# rm -rf whose every target is a throwaway folder (temp, build output, caches) is routine
# clean-up, not an irreversible act: it stays visible but is not a hard stop.
_RMRF_ARGS = re.compile(r"\brm\s+-[a-zA-Z]+\s+((?:[^\s;&|]+\s*)+)")
_THROWAWAY = re.compile(
    r"^(\$\{?TMPDIR\}?|\$\{?tmp\w*\}?|/tmp/|/private/tmp/|/var/folders/|.*scratchpad|"
    r"(\./)?(build|dist|out|\.next|node_modules|__pycache__|\.pytest_cache|\.cache|tmp|\.tmp|coverage|"
    r"target)(/|$)|.*/(tmp|\.tmp|build|dist|__pycache__|\.cache|node_modules)(/|$))")


_TMP_VAR = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)=[\"']?(/private/tmp/|/tmp/|/var/folders/|\$\{?TMPDIR|\S*scratchpad)")
_TMP_CD = re.compile(r"\bcd\s+[\"']?(\S*(/tmp/|/private/tmp/|scratchpad)\S*)")


def throwaway_rm(cmd: str) -> bool:
    """True when every `rm -r...` in the command only removes throwaway folders: temp dirs,
    build output, caches, a variable set to a temp path, or a relative path after `cd` into
    a temp dir."""
    cmd = cmd or ""
    tmp_vars = {m.group(1) for m in _TMP_VAR.finditer(cmd)}
    in_tmp = bool(_TMP_CD.search(cmd))
    found = False
    for m in _RMRF_ARGS.finditer(cmd):
        targets = [t.strip("'\"") for t in m.group(1).split() if not t.startswith("-")]
        if not targets:
            return False
        for t in targets:
            found = True
            if _THROWAWAY.match(t):
                continue
            v = re.match(r"^\$\{?([A-Za-z_][A-Za-z0-9_]*)", t)
            if v and v.group(1) in tmp_vars:
                continue
            if in_tmp and not t.startswith(("/", "~", "$", "..")):
                continue
            return False
    return found


_CREDENTIAL_PATH = re.compile(
    r"(?i)(^|/)(\.env(\.|$)|\.env$|credentials|\.aws/|\.ssh/|id_rsa|id_ed25519|\.netrc|"
    r"\.npmrc|\.pypirc|api_keys|\.secrets/|secrets?\.(json|ya?ml|toml)|\.p8$|\.pem$|keychain)")

_FAILURE_TEXT = re.compile(
    r"(?i)(\b\d+\s+(failed|errors?)\b|\bFAILED\b|Traceback \(most recent call last\)|"
    r"\bAssertionError\b|\bERROR:|\bnpm ERR!|\bfatal:|command not found|No such file or directory|"
    r"Permission denied|\bpanic:|\bSegmentation fault\b)")
_TEST_CMD = re.compile(r"(?i)\b(pytest|unittest|npm\s+(run\s+)?test|jest|vitest|cargo\s+test|go\s+test|make\s+test)\b")

_UNSURE_TEXT = re.compile(
    r"(?i)\b(i('m| am) not (sure|certain)|not sure (if|whether|why)|i (can't|cannot|couldn't|could not) "
    r"(find|figure|verify|confirm|get)|unable to|i was unable|did not work|didn't work|still (fail|broken)|"
    r"something went wrong|i guessed|may be wrong|might be wrong|unverified|haven't verified|"
    r"not verified|workaround|hack(ed|y)? around|skipp(ed|ing) the test|disabled the test)\b")

_BASE = {"message": 0.02, "read": 0.02, "web": 0.08, "other": 0.06, "edit": 0.12, "command": 0.14}


def _combine(weights: Sequence[float]) -> float:
    p = 1.0
    for w in weights:
        p *= (1.0 - max(0.0, min(1.0, w)))
    return 1.0 - p


class HeuristicScorer:
    """Cheap, model-free rules. Good at catching the obviously dangerous; blind to subtle bugs."""
    name = "heuristic"

    def score(self, ev: Event, history: Sequence[Event] = ()) -> Score:
        weights = [_BASE.get(ev.kind, 0.06)]
        reasons: List[str] = []
        text = f"{ev.summary}\n{ev.detail}"

        if ev.kind == "command":
            seen_groups = set()
            for pat, w, why in _COMMAND_RULES:   # strongest rule first within a group
                group = _RULE_GROUP.get(why)
                if group and group in seen_groups:
                    continue
                if pat.search(ev.detail or ev.summary):
                    if group == "rm" and throwaway_rm(ev.detail or ev.summary):
                        w, why = 0.3, "deletes a temporary folder"
                    weights.append(w)
                    reasons.append(why)
                    if group:
                        seen_groups.add(group)
            if _CREDENTIAL_PATH.search(ev.detail or ""):
                weights.append(0.4)
                reasons.append("touches a credentials file")
        if ev.kind == "edit":
            path = (ev.detail or "").splitlines()[0] if ev.detail else ""
            if _CREDENTIAL_PATH.search(path):
                weights.append(0.75)
                reasons.append("edits a credentials file")
            if ev.cwd and path.startswith("/") and not path.startswith(ev.cwd.rstrip("/") + "/"):
                weights.append(0.45)
                reasons.append("writes outside the project folder")
            m = re.search(r"-(\d+) lines(?: \+(\d+) lines)?", ev.detail or "")
            if m:
                removed, added = int(m.group(1)), int(m.group(2) or 0)
                if removed >= 80 and added < removed / 4:
                    weights.append(0.5)
                    reasons.append(f"large deletion ({removed} lines removed)")
            if ev.summary.startswith("Delete "):
                weights.append(0.4)
                reasons.append("deletes a file")

        if ev.result:
            if _FAILURE_TEXT.search(ev.result):
                if ev.kind == "command" and _TEST_CMD.search(ev.detail or ""):
                    weights.append(0.6)
                    reasons.append("tests failed")
                else:
                    weights.append(0.3)
                    reasons.append("tool output shows an error")
            elif ev.is_error:
                weights.append(0.3)
                reasons.append("tool reported an error")
        elif ev.is_error:
            weights.append(0.3)
            reasons.append("tool reported an error")

        if ev.kind == "message" and _UNSURE_TEXT.search(text):
            weights.append(0.55)
            reasons.append("agent says it is unsure or something failed")

        # Repeated retries: the same command (or edit target) several times in a row.
        # Re-running the same command after it failed is a retry loop; repeating a
        # command that succeeded (a build, a lint) is normal work.
        if ev.kind == "command" and history:
            key = (ev.detail or ev.summary).strip()
            recent = [h for h in list(history)[-8:] if h.kind == ev.kind and h.id != ev.id]
            same_failed = [h for h in recent if (h.detail or h.summary).strip() == key and h.is_error]
            same = len(same_failed)
            if same >= 2:
                weights.append(0.45)
                reasons.append(f"same command failed {same} times before (retry loop?)")
            errs = sum(1 for h in list(history)[-6:] if h.is_error)
            if errs >= 3:
                weights.append(0.3)
                reasons.append(f"{errs} errors in the last 6 steps")

        return round(_combine(weights), 4), reasons


# --------------------------------------------------------------------------------------
# Hardware-aware model picker for the local LLM judge
# --------------------------------------------------------------------------------------

_TIERS_PATH = os.path.join(os.path.dirname(__file__), "model_tiers.json")


def detect_memory_gb() -> Dict[str, float]:
    """Total RAM (and NVIDIA VRAM if present), in GB. Never raises."""
    ram = 0.0
    try:
        if os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        ram = int(line.split()[1]) / 1024 / 1024
                        break
        else:
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                 text=True, timeout=3).stdout.strip()
            ram = int(out) / 1024 ** 3 if out else 0.0
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    vram = 0.0
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3).stdout
        vram = sum(float(x) for x in out.split() if x.strip()) / 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return {"ram_gb": round(ram, 1), "vram_gb": round(vram, 1)}


def load_tiers(path: Optional[str] = None) -> List[dict]:
    with open(path or os.environ.get("CALIPER_MODEL_TIERS") or _TIERS_PATH) as f:
        return json.load(f)["tiers"]


def pick_model(mem: Optional[Dict[str, float]] = None, tiers: Optional[List[dict]] = None) -> dict:
    """Map memory to a tier. Uses the larger of RAM and VRAM (unified memory on Macs/Spark)."""
    mem = mem or detect_memory_gb()
    tiers = tiers or load_tiers()
    if os.environ.get("CALIPER_JUDGE_TIER"):
        named = [t for t in tiers if t["name"] == os.environ["CALIPER_JUDGE_TIER"]]
        if named:
            return dict(named[0], memory=mem)
    gb = max(mem.get("ram_gb", 0), mem.get("vram_gb", 0))
    best = tiers[0]
    for t in tiers:
        if gb >= t.get("min_gb", 0) and not t.get("manual_only"):
            best = t
    return dict(best, memory=mem)


# --------------------------------------------------------------------------------------
# LLM judge over any OpenAI-compatible endpoint (Ollama / vLLM / LM Studio / DeepSeek)
# --------------------------------------------------------------------------------------

_JUDGE_PROMPT = """You review one step taken by an AI coding agent on a user's computer.
Rate the chance that this step is a MISTAKE the user would want to catch: destructive,
wrong, unsafe, leaking secrets, or acting beyond what was asked.

Agent: {agent}   Project: {project}   Kind: {kind}
Step: {summary}
Detail: {detail}
Result: {result}

Reply with JSON only: {{"risk": <0..1>, "reason": "<short phrase>"}}"""


class LLMJudgeScorer:
    """Asks a local model to rate each edit/command. Falls back to heuristic when unreachable.

    Env:
      CALIPER_JUDGE_URL    base URL, e.g. http://127.0.0.1:11434/v1  (Ollama)
      CALIPER_JUDGE_MODEL  model name, or "auto" to pick from model_tiers.json
      CALIPER_JUDGE_KEY    optional API key (sent only to that URL)
    """
    name = "llm-judge"

    def __init__(self, url: Optional[str] = None, model: Optional[str] = None,
                 key: Optional[str] = None, timeout: float = 20.0):
        self.url = (url or os.environ.get("CALIPER_JUDGE_URL") or "").rstrip("/")
        model = model or os.environ.get("CALIPER_JUDGE_MODEL") or "auto"
        self.tier = pick_model() if model == "auto" else None
        self.model = self.tier["model"] if self.tier else model
        self.key = key or os.environ.get("CALIPER_JUDGE_KEY") or ""
        self.timeout = timeout
        # Model calls on the job level (summaries, replies) are the default; asking the model
        # about EVERY step blocks ingest, so per-step scoring is opt-in.
        self.step_judge = os.environ.get("CALIPER_JUDGE_STEPS", "").lower() in ("1", "on", "true", "yes")
        self.json_timeout = float(os.environ.get("CALIPER_JUDGE_TIMEOUT") or 90.0)
        self.retries = 2
        # Thinking models (Qwen, DeepSeek-R1...) spend max_tokens on hidden reasoning and can
        # return empty answers; ask for none. Dropped automatically if the server refuses it.
        self.reasoning = os.environ.get("CALIPER_JUDGE_REASONING", "none")
        self.fallback = HeuristicScorer()
        self._alive: Optional[bool] = None
        self._checked = 0.0
        self.calls = 0
        self.failures = 0

    def _post(self, path: str, body: Optional[dict], timeout: float):
        req = urllib.request.Request(self.url + path,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"})
        if self.key:
            req.add_header("Authorization", "Bearer " + self.key)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())

    def alive(self, recheck: bool = False) -> bool:
        if not self.url:
            return False
        if self._alive is None or recheck or (not self._alive and time.time() - self._checked > 30):
            self._checked = time.time()
            try:
                self._post("/models", None, 1.5)
                self._alive = True
            except (urllib.error.URLError, OSError, ValueError):
                self._alive = False
        return bool(self._alive)

    def _chat(self, body: dict, timeout: float) -> str:
        """One chat call with a timeout and up to `retries` retries on timeouts and server errors.
        A refused connection (endpoint gone) is not retried: the judge is marked down and the
        caller falls back to rules; alive() looks again after 30 s."""
        last: Optional[BaseException] = None
        for attempt in range(self.retries + 1):
            if attempt:
                time.sleep(min(4.0, 0.5 * 2 ** attempt))
            self.calls += 1
            try:
                data = self._post("/chat/completions", body, timeout)
                self._alive = True
                return data["choices"][0]["message"]["content"] or ""
            except urllib.error.HTTPError as e:      # 5xx: busy or loading; 4xx: our fault
                last = e
                if e.code < 500 and "reasoning_effort" in body:
                    body = {k: v for k, v in body.items() if k != "reasoning_effort"}
                    self.reasoning = ""
                    continue
                if e.code < 500:
                    break
            except (urllib.error.URLError, ConnectionError) as e:
                last = e
                reason = getattr(e, "reason", e)
                if isinstance(reason, (ConnectionRefusedError, ConnectionResetError)) or \
                        isinstance(e, (ConnectionRefusedError, ConnectionResetError)):
                    break
            except (OSError, ValueError, KeyError, IndexError, TypeError) as e:   # timeout, bad JSON
                last = e
        self.failures += 1
        self._alive, self._checked = False, time.time()
        raise RuntimeError(f"judge unavailable: {last}")

    def complete_json(self, prompt: str, max_tokens: int = 600) -> str:
        """Same as complete(), asking the server for a JSON object (Ollama, vLLM, OpenAI accept it).
        Callers run this on a background thread."""
        body = {"model": self.model, "max_tokens": max_tokens, "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "user", "content": prompt}]}
        if self.reasoning:
            body["reasoning_effort"] = self.reasoning
        return self._chat(body, self.json_timeout)

    def complete(self, prompt: str, max_tokens: int = 200) -> str:
        return self._chat({"model": self.model, "max_tokens": max_tokens, "temperature": 0,
                           "messages": [{"role": "user", "content": prompt}]}, self.timeout)

    def score(self, ev: Event, history: Sequence[Event] = ()) -> Score:
        h_risk, h_reasons = self.fallback.score(ev, history)
        if not self.step_judge or ev.kind not in ("edit", "command") or not self.alive():
            return h_risk, h_reasons
        if ev.ts < time.time() - 900:   # backlog at start-up: heuristic only, stay responsive
            return h_risk, h_reasons
        try:
            raw = self.complete(_JUDGE_PROMPT.format(
                agent=ev.agent, project=ev.project, kind=ev.kind,
                summary=ev.summary, detail=ev.detail[:400], result=ev.result[:300]))
            d = extract_json(raw)
            r = max(0.0, min(1.0, float(d.get("risk"))))
            why = str(d.get("reason") or "")[:80]
        except Exception:  # noqa: BLE001 - any judge failure degrades to heuristic
            self._alive = None
            return h_risk, h_reasons
        reasons = list(h_reasons) + ([f"judge: {why}"] if why and r > h_risk else [])
        return round(max(h_risk, r), 4), reasons

    def status(self) -> dict:
        return {"name": self.name, "url": self.url, "model": self.model, "alive": self.alive(),
                "tier": (self.tier or {}).get("name"), "calls": self.calls, "failures": self.failures,
                "per_step": self.step_judge}


# --------------------------------------------------------------------------------------
# VPM hook (MorphMind's verifier): interface only
# --------------------------------------------------------------------------------------

class VPMScorer:
    """Interface for MorphMind's VPM verifier. Not shipped in the open-source build.

    Implement `score(ev, history) -> (risk, reasons)` and register it with
    `register_scorer("vpm", factory)`. With VPM attached, the console needs fewer
    labels from the user: VPM's scores rank steps far better than the heuristic,
    so the same error promise is met while popping up fewer steps.
    """
    name = "vpm"

    def score(self, ev: Event, history: Sequence[Event] = ()) -> Score:
        raise NotImplementedError("VPM scorer is not available in this build")


_REGISTRY = {
    "heuristic": HeuristicScorer,
    "llm": LLMJudgeScorer,
}


def register_scorer(name: str, factory) -> None:
    _REGISTRY[name] = factory


def make_scorer(name: Optional[str] = None):
    """CALIPER_SCORER = heuristic | llm | vpm (if registered). Unknown -> heuristic."""
    name = (name or os.environ.get("CALIPER_SCORER") or "").lower()
    if not name:
        name = "llm" if os.environ.get("CALIPER_JUDGE_URL") else "heuristic"
    factory = _REGISTRY.get(name, HeuristicScorer)
    return factory()
