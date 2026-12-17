"""`caliper bench <domain>`: run the split experiment, print a table, write an HTML report."""
from __future__ import annotations

import json
import os
import time

from . import causalpitfalls, omninvent, report, runner


def bench_home() -> str:
    return os.path.expanduser(os.environ.get("CALIPER_HOME") or "~/.caliper") + "/bench"


CAVEATS = [
    "Small: 213 designs, about 106 to calibrate and 107 to test per split. At 1% and 2% there is not enough "
    "evidence to pass anything, which is the honest answer at this size.",
    "The control labels are noisy: the bench's own notes say several controls still carry inconsistencies "
    "outside the planted mistake, so some 'wrong' flags on controls may be right.",
    "One public checker run covers v1.2 (GPT-6.3 Astra, 2026-12-15, one answer per design). With a single run "
    "the score can only separate flags from all-clears; agreement across several runs gives a finer score.",
    "Splits reuse the same 213 designs, so the 200 splits are not independent experiments.",
]
METHOD = [
    "Each design gets the checker's verdict (faulty or ok) and a confidence score. The verdict is right when it "
    "matches the label.",
    "For each promise α, the designs are split at random into a calibration half and a test half, 200 times with "
    "fixed seeds. On the calibration half, Caliper's gate picks the most permissive score threshold whose exact "
    "one-sided Clopper–Pearson upper bound (90% confidence) on wrong-among-passed is at most α.",
    "On the test half we count what was passed without a human and how much of it was wrong. Baselines on the same "
    "splits: no gate (pass everything) and a fixed threshold of 0.5.",
]


def cmd_bench(args) -> int:
    if args.domain == "causalpitfalls":
        return cmd_causalpitfalls(args)
    if args.domain != "omninvent":
        print(f"unknown domain {args.domain!r}; available: omninvent, causalpitfalls")
        return 2
    bench_dir = omninvent.find_bench_dir(args.bench_dir)
    rows = omninvent.build_rows(bench_dir, run=args.run, votes=args.votes or [])
    info = omninvent.describe_data(bench_dir, rows)
    results = runner.run(rows, n_splits=args.splits, seed=args.seed, cal_frac=args.cal_frac)
    primary = sorted(results)[0] if not args.run else omninvent.system_name(args.run)
    primary = next((s for s in results if "astra" in s), primary)

    print(f"Omninvent Bench at {bench_dir}: {info['designs']} designs "
          f"({info['faults']} faults, {info['controls']} controls)")
    for s, res in results.items():
        print(f"\n{s}  ({info['systems'][s]['basis']}; {res['n']} answered, "
              f"{info['systems'][s]['wrong']} wrong without a gate)")
        print(f"  {'alpha':>6} {'passed':>7} {'wrong':>7} {'broken':>9} {'fixed wrong':>12} {'no gate':>8}")
        for r in res["alphas"]:
            c = r["caliper"]
            print(f"  {r['alpha']:>6.0%} {c['pass_rate']:>7.0%} {c['pooled_error']:>7.1%} "
                  f"{c['violations']:>4}/{res['n_splits']:<4} {r['fixed']['pooled_error']:>12.1%} "
                  f"{r['pass_all']['pooled_error']:>8.1%}")
    print()
    for r in results[primary]["alphas"]:
        print(runner.sentence(results[primary], r["alpha"], "designs"))

    private = bool(args.votes)
    out_dir = os.path.join(bench_home(), "private" if private else "omninvent")
    os.makedirs(out_dir, exist_ok=True)
    meta = {"domain": "omninvent", "domain_label": "Hardware design · Omninvent Bench v1.2",
            "title": "Does the gate keep its promise on hardware designs?", "noun": "designs",
            "caveats": CAVEATS, "method": METHOD,
            "labels": {s: f"{s} ({info['systems'][s]['basis']})" for s in results}}
    page = report.render(results, meta, primary)
    out = args.out or os.path.join(out_dir, "report.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    c5 = next(r for r in results[primary]["alphas"] if abs(r["alpha"] - 0.05) < 1e-9)["caliper"]
    summary = {"domain": "omninvent", "label": "Hardware design (Omninvent)", "date": time.strftime("%Y-%m-%d"),
               "items": info["designs"], "system": primary, "private": private,
               "held": sum(1 for r in results[primary]["alphas"] if r["caliper"]["violation_rate"] <= 0.10),
               "settings": len(results[primary]["alphas"]),
               "pass_at_5": c5["pass_rate"], "wrong_at_5": c5["pooled_error"],
               "sentence": runner.sentence(results[primary], 0.05, "designs"), "report": os.path.abspath(out)}
    with open(os.path.join(out_dir, "latest.json"), "w") as f:
        json.dump({"summary": summary, "results": results}, f, indent=1)
    print(f"\nreport: {os.path.abspath(out)}")
    return 0


CP_CAVEATS = [
    "One agent (Qwen4-35B-A3B, local, low reasoning effort) and one sample of question instances; other agents "
    "will have different confidence quality.",
    "Right/wrong comes from a judge model scoring the rubric, with a pass mark of two thirds of the points that "
    "Caliper chose (the paper reports mean scores, not a pass mark). Judge errors become label noise.",
    "Self-agreement is three extra answers at temperature 0.7, compared by a judge from one-line conclusions.",
    "Splits reuse the same instances, so the 200 splits are not independent experiments.",
]
CP_METHOD = [
    "Each question instance (challenge, dataset, difficulty) gets the agent's answer at temperature 0, its "
    "self-reported confidence, and three resampled answers. A judge scores the first answer against the rubric.",
    "For each promise α, the instances are split at random into a calibration half and a test half, 200 times with "
    "fixed seeds. On the calibration half, Caliper's gate picks the most permissive score threshold whose exact "
    "one-sided Clopper–Pearson upper bound (90% confidence) on wrong-among-passed is at most α.",
    "The same experiment runs three times: scored by self-reported confidence, by self-agreement, and by their mean.",
]


def cmd_causalpitfalls(args) -> int:
    cp = causalpitfalls
    src = cp.find_src_dir(args.src)
    insts = cp.load_instances(src)
    if not args.all:
        insts = cp.sample(insts, per_cell=args.per_cell, seed=args.seed)
    out_dir = os.path.join(bench_home(), "causalpitfalls")
    store = cp.Store(out_dir)
    if args.collect:
        print(f"collecting {len(insts)} instances from {args.endpoint} ({args.model})")
        cp.collect(insts, store, workers=args.workers, endpoint=args.endpoint, model=args.model)
        cp.grade_all(insts, store, cp.Judge(store, budget=args.budget))
    recs = cp.records(insts, store)
    if len(recs) < 20:
        print(f"only {len(recs)} of {len(insts)} instances have answers, grades and agreement; "
              f"run with --collect first (cache: {out_dir})")
        return 1
    rows = cp.build_rows(recs)
    results = runner.run(rows, alphas=(0.05, 0.10, 0.20), n_splits=args.splits, seed=args.seed,
                         cal_frac=args.cal_frac)
    aucs = cp.signal_aucs(recs)
    n_right = sum(r["correct"] for r in recs)
    print(f"CausalPitfalls at {src}: {len(recs)} of {len(insts)} instances scored; "
          f"agent right on {n_right} ({n_right / len(recs):.0%}); judge spend ${store.spend():.2f}")
    for s, res in results.items():
        print(f"\n{s}  (AUC right vs wrong {aucs[s]:.2f})")
        print(f"  {'alpha':>6} {'passed':>7} {'wrong':>7} {'90% of splits':>15} {'broken':>9}")
        for r in res["alphas"]:
            c = r["caliper"]
            e = c["error"]
            print(f"  {r['alpha']:>6.0%} {c['pass_rate']:>7.0%} {c['pooled_error']:>7.1%} "
                  f"{e['p05']:>6.1%}–{e['p95']:<7.1%} {c['violations']:>4}/{res['n_splits']:<4}")
    primary = "both"
    meta = {"domain": "causalpitfalls", "domain_label": "Causal inference · CausalPitfalls",
            "title": "Does the gate keep its promise on causal-inference answers?", "noun": "answers",
            "caveats": CP_CAVEATS, "method": CP_METHOD,
            "labels": {s: f"{s} (AUC {aucs[s]:.2f})" for s in results}}
    out = args.out or os.path.join(out_dir, "report.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(report.render(results, meta, primary, headline_alpha=0.10))
    c10 = next(r for r in results[primary]["alphas"] if abs(r["alpha"] - 0.10) < 1e-9)["caliper"]
    summary = {"domain": "causalpitfalls", "label": "Causal inference (CausalPitfalls)",
               "date": time.strftime("%Y-%m-%d"), "items": len(recs), "system": primary, "private": False,
               "accuracy": n_right / len(recs), "auc": aucs, "pass_at_10": c10["pass_rate"],
               "wrong_at_10": c10["pooled_error"], "sentence": runner.sentence(results[primary], 0.10, "answers"),
               "report": os.path.abspath(out)}
    with open(os.path.join(out_dir, "latest.json"), "w") as f:
        json.dump({"summary": summary, "results": results}, f, indent=1)
    print(f"\nreport: {os.path.abspath(out)}")
    return 0


def add_parser(sub) -> None:
    pb = sub.add_parser("bench", help="measure whether the trust gate keeps its promise on a benchmark")
    pb.add_argument("domain", help="omninvent | causalpitfalls")
    pb.add_argument("--bench-dir", help="path to omninvent-open/benchmark")
    pb.add_argument("--run", help="predictions.jsonl to gate (default: the public v1.2 run)")
    pb.add_argument("--votes", nargs="*", help="other runs' {id, faulty} files; their agreement becomes the score "
                    "(report then goes to ~/.caliper/bench/private/)")
    pb.add_argument("--splits", type=int, default=runner.N_SPLITS)
    pb.add_argument("--seed", type=int, default=0)
    pb.add_argument("--cal-frac", type=float, default=runner.CAL_FRAC)
    pb.add_argument("--out", help="where to write the HTML report")
    cpg = pb.add_argument_group("causalpitfalls")
    cpg.add_argument("--src", help="path to a CausalPitfalls checkout")
    cpg.add_argument("--collect", action="store_true", help="ask the agent and the judge for missing items")
    cpg.add_argument("--all", action="store_true", help="every instance, not the stratified sample")
    cpg.add_argument("--per-cell", type=int, default=2, help="datasets per (challenge, difficulty) in the sample")
    cpg.add_argument("--endpoint", default=causalpitfalls.AGENT_ENDPOINT, help="OpenAI-compatible agent endpoint")
    cpg.add_argument("--model", default=causalpitfalls.AGENT_MODEL, help="agent model name")
    cpg.add_argument("--workers", type=int, default=2, help="parallel agent requests")
    cpg.add_argument("--budget", type=float, default=causalpitfalls.BUDGET_USD, help="judge spend cap, USD")
    pb.set_defaults(func=cmd_bench)
