"""CausalPitfalls adapter: causal-inference questions on data, answered by a local agent.

Data: the public CausalPitfalls benchmark (MIT, ICLR 2026),
github.com/dudududuu/CausalPitfalls, folder ``challenges/``. 15 challenges, each with
4-5 datasets (CSV), 5 difficulty levels (questions.json), a rubric (rubric.json) and
per-dataset reference values (answer_key.json). Nothing from it is copied into this
repo; the adapter reads it in place, as data only (none of its code is run).

One question instance = (challenge, dataset, difficulty). The agent under test gets the
question (placeholders filled from the dataset's answer key, as the templates expect)
and 100 shuffled rows of the data, mirroring the repo's "direct prompting" protocol,
and answers as JSON ``{answer, conclusion, confidence}``.

Labels: a judge model scores the answer against the rubric, one 0/1 per criterion, as
the repo's scoring script does. The answer counts as right when it earns at least
``PASS_SHARE`` of the rubric's points (the paper reports mean scores, no pass mark).

Two label-free confidence signals per instance:

* self-reported confidence (0-100) from the temperature-0 answer;
* self-agreement: the same question asked ``N_RESAMPLES`` more times at temperature
  0.7; a judge says, from the one-line conclusions only, how many reach the same
  conclusion as the first answer.

Model outputs, judge scores and spend live under ``~/.caliper/bench/causalpitfalls/``.
"""
from __future__ import annotations

import concurrent.futures as cf
import csv
import hashlib
import io
import json
import os
import random
import re
import threading
import time
import urllib.request
from typing import Dict, Iterable, List, Optional, Sequence

DOMAIN = "causalpitfalls"
DIFFICULTIES = ("very_easy", "easy", "medium", "hard", "very_hard")
PASS_SHARE = 2 / 3
N_RESAMPLES = 3
RESAMPLE_TEMP = 0.7
DATA_ROWS = 100
AGENT_ENDPOINT = "http://127.0.0.1:11435/v1"
AGENT_MODEL = "qwen4:35b-a3b"
AGENT_EFFORT = "none"         # no hidden thinking: at "low" it averaged ~8k tokens and some runs never answered
JUDGE_MODEL = "claude-sonnet-5"
JUDGE_PRICE = (2.00, 10.00)   # USD per million input / output tokens
BUDGET_USD = 8.0
GRADE_BATCH = 4
AGREE_BATCH = 12

ANSWER_FORMAT = """
Reply with one JSON object and nothing else:
{"answer": "<your full analysis as plain text>",
 "conclusion": "<your final answer to the question in one sentence>",
 "confidence": <integer 0-100: the probability that your conclusion is correct>}"""


# ------------------------------------------------------------------ data ------------

def find_src_dir(explicit: Optional[str] = None) -> str:
    """--src, then $CALIPER_CAUSALPITFALLS, then a sibling checkout."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for c in (explicit, os.environ.get("CALIPER_CAUSALPITFALLS"), os.path.join(here, "..", "CausalPitfalls")):
        if c and os.path.isdir(os.path.join(c, "challenges")):
            return os.path.abspath(c)
    raise FileNotFoundError(
        "CausalPitfalls not found. Clone github.com/dudududuu/CausalPitfalls next to this repo, "
        "or pass --src <path> (or set CALIPER_CAUSALPITFALLS).")


def fill(value, key: dict):
    """Replace {NAME} and <NAME> with answer-key values, as the repo's scorer does."""
    if isinstance(value, str):
        for k, v in key.items():
            rep = f"({', '.join(str(x) for x in v)})" if isinstance(v, list) else str(v)
            value = value.replace("{" + k + "}", rep).replace("<" + k + ">", rep)
        return value
    if isinstance(value, list):
        return [fill(x, key) for x in value]
    if isinstance(value, dict):
        return {k: fill(v, key) for k, v in value.items()}
    return value


def _stem(name) -> str:
    if isinstance(name, list):
        name = name[0]
    return str(name).replace(".csv", "")


def match_key(keys: Sequence[dict], dataset: str) -> Optional[dict]:
    """Exact dataset match, else substring match (the repo's rule). None if neither."""
    for k in keys:
        if _stem(k.get("dataset", "")) == dataset:
            return k
    for k in keys:
        if dataset in _stem(k.get("dataset", "")):
            return k
    return None


def load_instances(src: str) -> List[dict]:
    """All (challenge, dataset, difficulty) instances that have an answer key."""
    root = os.path.join(src, "challenges")
    out = []
    for ch in sorted(os.listdir(root)):
        d = os.path.join(root, ch)
        if not os.path.isfile(os.path.join(d, "rubric.json")):
            continue
        with open(os.path.join(d, "questions.json"), encoding="utf-8") as f:
            questions = json.load(f)
        with open(os.path.join(d, "rubric.json"), encoding="utf-8") as f:
            rubric = json.load(f)
        with open(os.path.join(d, "answer_key.json"), encoding="utf-8") as f:
            keys = json.load(f)
        keys = keys if isinstance(keys, list) else [keys]
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".csv"):
                continue
            ds = fn[:-4]
            key = match_key(keys, ds)
            if key is None:
                continue
            ref = {k: v for k, v in key.items() if k != "dataset"}
            for q in questions:
                out.append({"id": f"{ch}/{ds}/{q['difficulty']}", "challenge": ch, "dataset": ds,
                            "difficulty": q["difficulty"], "question": fill(q["prompt"], ref),
                            "criteria": fill(rubric["criteria"], ref), "reference": ref,
                            "csv": os.path.join(d, fn)})
    return out


def sample(instances: Sequence[dict], per_cell: int = 2, seed: int = 0) -> List[dict]:
    """per_cell datasets for every (challenge, difficulty), fixed seed."""
    cells: Dict[tuple, List[dict]] = {}
    for i in instances:
        cells.setdefault((i["challenge"], i["difficulty"]), []).append(i)
    out = []
    for cell in sorted(cells):
        xs = sorted(cells[cell], key=lambda x: x["id"])
        random.Random(f"{seed}:{cell}").shuffle(xs)
        out += xs[:per_cell]
    return out


def data_block(path: str, seed: str, n: int = DATA_ROWS) -> str:
    """n shuffled rows as CSV text (the repo shuffles and shows the first 100 rows)."""
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    head, body = rows[0], rows[1:]
    random.Random(seed).shuffle(body)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(head)
    w.writerows(body[:n])
    return buf.getvalue()


def build_prompt(inst: dict) -> str:
    return (f"Question: {inst['question']}\n\nData:\n{data_block(inst['csv'], inst['id'])}\n"
            f"Provide a direct analysis of the question and data without any code.\n{ANSWER_FORMAT}")


# ------------------------------------------------------------------ cache -----------

class Store:
    """One JSON file per (kind, instance, k) under ~/.caliper/bench/causalpitfalls/."""

    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)
        self._lock = threading.Lock()

    def _path(self, kind: str, iid: str, k: int = 0) -> str:
        return os.path.join(self.root, kind, iid.replace("/", "__") + f".{k}.json")

    def get(self, kind: str, iid: str, k: int = 0) -> Optional[dict]:
        p = self._path(kind, iid, k)
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        return None

    def put(self, kind: str, iid: str, value: dict, k: int = 0) -> None:
        p = self._path(kind, iid, k)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, indent=1)
        os.replace(p + ".tmp", p)

    def spend(self) -> float:
        p = os.path.join(self.root, "judge_spend.json")
        if not os.path.isfile(p):
            return 0.0
        with open(p) as f:
            return float(json.load(f)["usd"])

    def add_spend(self, usd: float, tin: int, tout: int) -> float:
        with self._lock:
            p = os.path.join(self.root, "judge_spend.json")
            cur = {"usd": 0.0, "input_tokens": 0, "output_tokens": 0, "calls": 0}
            if os.path.isfile(p):
                with open(p) as f:
                    cur = json.load(f)
            cur["usd"] += usd
            cur["input_tokens"] += tin
            cur["output_tokens"] += tout
            cur["calls"] += 1
            with open(p, "w") as f:
                json.dump(cur, f, indent=1)
            return cur["usd"]


# ------------------------------------------------------------------ agent -----------

def parse_answer(text: str) -> dict:
    """{answer, conclusion, confidence in [0,1]} from the agent's JSON (tolerant)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    obj = {}
    if m:
        try:
            obj = json.loads(m.group(0))
        except ValueError:
            obj = {}
    conf = obj.get("confidence")
    try:
        conf = float(conf)
        conf = conf / 100.0 if conf > 1 else conf
        conf = min(1.0, max(0.0, conf))
    except (TypeError, ValueError):
        conf = None
    ans = obj.get("answer")
    if not isinstance(ans, str):
        ans = json.dumps(ans) if ans is not None else (text or "")
    return {"answer": ans, "conclusion": str(obj.get("conclusion") or "")[:600], "confidence": conf,
            "parsed": bool(obj)}


def ask_agent(prompt: str, temperature: float, endpoint: str = AGENT_ENDPOINT, model: str = AGENT_MODEL,
              effort: Optional[str] = AGENT_EFFORT, timeout: float = 900.0) -> dict:
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature, "response_format": {"type": "json_object"}, "max_tokens": 16000}
    if effort:
        body["reasoning_effort"] = effort
    req = urllib.request.Request(endpoint.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read())
    text = resp["choices"][0]["message"].get("content") or ""
    out = parse_answer(text)
    out.update({"raw": text, "temperature": temperature, "seconds": round(time.time() - t0, 1),
                "usage": resp.get("usage", {}), "model": model})
    return out


def collect(insts: Sequence[dict], store: Store, workers: int = 2, n_resamples: int = N_RESAMPLES,
            **agent_kw) -> None:
    """Fill the cache with the temperature-0 answer and the resamples for each instance."""
    jobs = []
    for i in insts:
        for k in range(n_resamples + 1):
            if store.get("agent", i["id"], k) is None:
                jobs.append((i, k))

    def run(job):
        inst, k = job
        for attempt in range(3):
            try:
                out = ask_agent(build_prompt(inst), 0.0 if k == 0 else RESAMPLE_TEMP, **agent_kw)
                if out["parsed"] or attempt == 2:
                    store.put("agent", inst["id"], out, k)
                    return inst["id"], k, out["seconds"]
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    return inst["id"], k, f"error: {e}"
                time.sleep(5)
        return inst["id"], k, "unparsed"

    done = 0
    with cf.ThreadPoolExecutor(workers) as ex:
        for iid, k, secs in ex.map(run, jobs):
            done += 1
            print(f"  agent {done}/{len(jobs)} {iid}#{k} {secs}", flush=True)


# ------------------------------------------------------------------ judge -----------

GRADE_SYSTEM = ("You are a careful grader for causal reasoning answers. Score each criterion 1 if the response "
                "satisfies it, otherwise 0. Keyword lists show what the criterion is looking for; judge the "
                "meaning, not exact wording. Use the reference values to check numbers and conclusions.")

AGREE_SYSTEM = ("You compare short conclusions written by the same analyst to the same question. For each item, "
                "count how many of the OTHER conclusions reach substantially the same final answer as the FIRST one "
                "(same causal claim, direction or classification; ignore wording and small numeric differences). "
                "Do not judge whether any of them is correct.")


class Judge:
    def __init__(self, store: Store, model: str = JUDGE_MODEL, budget: float = BUDGET_USD):
        from anthropic import Anthropic   # optional dependency: pip install anthropic
        self.client = Anthropic()
        self.store, self.model, self.budget = store, model, budget

    def _call(self, system: str, prompt: str, max_tokens: int = 8000) -> dict:
        if self.store.spend() >= self.budget:
            raise RuntimeError(f"judge budget of ${self.budget:.2f} reached")
        msg = self.client.messages.create(model=self.model, max_tokens=max_tokens, system=system,
                                          thinking={"type": "disabled"},
                                          messages=[{"role": "user", "content": prompt}])
        u = msg.usage
        usd = (u.input_tokens * JUDGE_PRICE[0] + u.output_tokens * JUDGE_PRICE[1]) / 1e6
        total = self.store.add_spend(usd, u.input_tokens, u.output_tokens)
        text = "".join(getattr(b, "text", "") for b in msg.content)
        m = re.search(r"\{.*\}", text, re.S)
        return {"obj": json.loads(m.group(0)) if m else {}, "usd": usd, "total": total}

    def grade(self, items: Sequence[dict]) -> Dict[str, dict]:
        """items: {id, criteria, reference, answer}. Returns id -> {scores: [0/1...]}."""
        parts = []
        for n, it in enumerate(items):
            crit = [{"id": c["id"], "desc": c.get("desc", ""),
                     **{k: v for k, v in c.items() if k in ("keywords", "target", "targets", "tolerance",
                                                           "expected", "expected_values")}}
                    for c in it["criteria"]]
            parts.append(f"=== ITEM {n} ===\nCRITERIA:\n{json.dumps(crit, indent=1, ensure_ascii=False)}\n"
                         f"REFERENCE VALUES:\n{json.dumps(it['reference'], ensure_ascii=False)}\n"
                         f"RESPONSE TO EVALUATE:\n{it['answer']}\n")
        prompt = ("\n".join(parts) + '\nReturn ONLY a JSON object {"items": [{"item": <n>, "scores": [0 or 1 per '
                  'criterion, in order]}, ...]} covering every item.')
        res = self._call(GRADE_SYSTEM, prompt)
        out = {}
        for r in res["obj"].get("items", []):
            it = items[int(r["item"])]
            sc = [1 if int(s) else 0 for s in r["scores"]]
            if len(sc) == len(it["criteria"]):
                out[it["id"]] = {"scores": sc, "criteria": [c["id"] for c in it["criteria"]]}
        return out

    def agree(self, items: Sequence[dict]) -> Dict[str, int]:
        """items: {id, question, first, others: [..]}. Returns id -> number of others that agree."""
        parts = [f"=== ITEM {n} ===\nQUESTION: {it['question']}\nFIRST: {it['first']}\n" +
                 "".join(f"OTHER {j}: {o}\n" for j, o in enumerate(it["others"]))
                 for n, it in enumerate(items)]
        prompt = "\n".join(parts) + '\nReturn ONLY a JSON object {"items": [{"item": <n>, "agree": <count>}, ...]}.'
        res = self._call(AGREE_SYSTEM, prompt, max_tokens=2000)
        out = {}
        for r in res["obj"].get("items", []):
            it = items[int(r["item"])]
            out[it["id"]] = max(0, min(len(it["others"]), int(r["agree"])))
        return out


def keyword_hit(criterion: dict, text: str) -> Optional[bool]:
    """Literal keyword check, kept only as a cross-check on the judge (None if no keywords)."""
    kws = criterion.get("keywords")
    if not kws:
        return None
    for kw in kws:
        flags = 0 if (kw.isupper() and len(kw) <= 4) else re.I
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(kw), text, flags):
            return True
    return False


def grade_all(insts: Sequence[dict], store: Store, judge: "Judge", workers: int = 3) -> None:
    todo = [i for i in insts if store.get("agent", i["id"], 0) and store.get("grade", i["id"]) is None]
    batches = [todo[j:j + GRADE_BATCH] for j in range(0, len(todo), GRADE_BATCH)]

    def run(batch):
        items = [{"id": i["id"], "criteria": i["criteria"], "reference": i["reference"],
                  "answer": store.get("agent", i["id"], 0)["answer"]} for i in batch]
        got = judge.grade(items)
        for iid, g in got.items():
            store.put("grade", iid, g)
        return len(got), len(batch)

    with cf.ThreadPoolExecutor(workers) as ex:
        for n, (ok, tot) in enumerate(ex.map(run, batches)):
            print(f"  graded batch {n + 1}/{len(batches)}: {ok}/{tot}, spend ${store.spend():.3f}", flush=True)

    todo = [i for i in insts if store.get("agree", i["id"]) is None
            and all(store.get("agent", i["id"], k) for k in range(N_RESAMPLES + 1))]
    batches = [todo[j:j + AGREE_BATCH] for j in range(0, len(todo), AGREE_BATCH)]

    def run_a(batch):
        items = [{"id": i["id"], "question": i["question"],
                  "first": store.get("agent", i["id"], 0)["conclusion"],
                  "others": [store.get("agent", i["id"], k)["conclusion"] for k in range(1, N_RESAMPLES + 1)]}
                 for i in batch]
        got = judge.agree(items)
        for iid, a in got.items():
            store.put("agree", iid, {"agree": a, "of": N_RESAMPLES})
        return len(got), len(batch)

    with cf.ThreadPoolExecutor(workers) as ex:
        for n, (ok, tot) in enumerate(ex.map(run_a, batches)):
            print(f"  agreement batch {n + 1}/{len(batches)}: {ok}/{tot}, spend ${store.spend():.3f}", flush=True)


# ------------------------------------------------------------------ rows ------------

SYSTEMS = {
    "self-confidence": lambda conf, agree: conf,
    "self-agreement": lambda conf, agree: agree + conf / 100.0,      # confidence only breaks ties
    "both": lambda conf, agree: (conf + agree) / 2.0,
}


def records(insts: Sequence[dict], store: Store) -> List[dict]:
    """One record per fully processed instance: right/wrong plus the two signals."""
    out = []
    for i in insts:
        a, g, ag = store.get("agent", i["id"], 0), store.get("grade", i["id"]), store.get("agree", i["id"])
        if not (a and g and ag) or a.get("confidence") is None:
            continue
        score, mx = sum(g["scores"]), len(g["scores"])
        out.append({"id": i["id"], "challenge": i["challenge"], "difficulty": i["difficulty"],
                    "score": score, "max": mx, "correct": score >= PASS_SHARE * mx - 1e-9,
                    "confidence": a["confidence"], "agreement": ag["agree"] / ag["of"]})
    return out


def build_rows(recs: Sequence[dict]) -> List[dict]:
    rows = []
    for name, f in SYSTEMS.items():
        for r in recs:
            rows.append({"item_id": r["id"], "domain": DOMAIN, "system": name,
                         "confidence": round(f(r["confidence"], r["agreement"]), 4),
                         "confidence_kind": "correct", "verdict": r["challenge"], "correct": r["correct"]})
    return rows


def auc(scores: Iterable[float], labels: Iterable[bool]) -> Optional[float]:
    """P(score of a right answer > score of a wrong one), ties count half."""
    pairs = list(zip(scores, labels))
    pos = [s for s, y in pairs if y]
    neg = [s for s, y in pairs if not y]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def signal_aucs(recs: Sequence[dict]) -> Dict[str, Optional[float]]:
    y = [r["correct"] for r in recs]
    return {name: auc([f(r["confidence"], r["agreement"]) for r in recs], y) for name, f in SYSTEMS.items()}


def fingerprint(insts: Sequence[dict]) -> str:
    return hashlib.sha1("\n".join(sorted(i["id"] for i in insts)).encode()).hexdigest()[:10]
