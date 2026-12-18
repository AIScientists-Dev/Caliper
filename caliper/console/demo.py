"""Demo mode: synthetic agent sessions, written in the real Claude Code / Codex formats.

Used for screenshots and first-run tours so nobody's private transcripts are shown.
`DemoWorld` writes a few sessions into a temp dir with timestamps from the last half
hour, then keeps appending steps every few seconds so the console looks alive.
Everything is invented: projects, files, commands.
"""
from __future__ import annotations

import itertools
import json
import os
import random
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import List, Optional


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, tz=timezone.utc).isoformat().replace("+00:00", "Z")


class _Claude:
    """Writes Claude Code transcript lines for one session."""

    def __init__(self, root: str, project: str, sid: str, parent: Optional[str] = None):
        self.cwd = f"/Users/demo/lab/{project}"
        pdir = os.path.join(root, "-Users-demo-lab-" + project)
        if parent:
            pdir = os.path.join(pdir, parent, "subagents")
        os.makedirs(pdir, exist_ok=True)
        self.path = os.path.join(pdir, (sid if not parent else "agent-" + sid) + ".jsonl")
        self.sid = parent or sid
        self.n = 0

    def _w(self, obj: dict):
        with open(self.path, "a") as f:
            f.write(json.dumps(obj) + "\n")

    def tool(self, t: float, name: str, inp: dict, result: str = "ok", error: bool = False):
        self.n += 1
        tid = f"toolu_{self.sid[:6]}_{self.n}"
        self._w({"type": "assistant", "sessionId": self.sid, "cwd": self.cwd, "timestamp": _iso(t),
                 "message": {"role": "assistant", "content": [
                     {"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
        self._w({"type": "user", "sessionId": self.sid, "cwd": self.cwd, "timestamp": _iso(t + 2),
                 "message": {"role": "user", "content": [
                     {"type": "tool_result", "tool_use_id": tid, "content": result,
                      "is_error": error}]}})

    def ask(self, t: float, text: str):
        """A request typed by the (invented) user."""
        self._w({"type": "user", "sessionId": self.sid, "cwd": self.cwd, "timestamp": _iso(t),
                 "message": {"role": "user", "content": text}})

    def plan(self, t: float, items):
        """TodoWrite with [(text, status), ...]."""
        self.tool(t, "TodoWrite", {"todos": [{"content": a, "status": b, "activeForm": a} for a, b in items]})

    def say(self, t: float, text: str):
        self._w({"type": "assistant", "sessionId": self.sid, "cwd": self.cwd, "timestamp": _iso(t),
                 "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})


class _Codex:
    def __init__(self, root: str, project: str, sid: str, t0: float):
        self.cwd = f"/Users/demo/lab/{project}"
        d = os.path.join(root, "2026", "12", "17")
        os.makedirs(d, exist_ok=True)
        self.path = os.path.join(d, f"rollout-2026-12-17T09-00-00-{sid}.jsonl")
        self.n = 0
        self._w({"timestamp": _iso(t0), "type": "session_meta",
                 "payload": {"id": sid, "cwd": self.cwd, "originator": "demo"}})

    def _w(self, obj: dict):
        with open(self.path, "a") as f:
            f.write(json.dumps(obj) + "\n")

    def cmd(self, t: float, cmd: str, output: str = "", code: int = 0):
        self.n += 1
        cid = f"call_{self.n}"
        js = "text(await tools.exec_command({cmd:" + json.dumps(cmd) + "}));"
        self._w({"timestamp": _iso(t), "type": "response_item",
                 "payload": {"type": "custom_tool_call", "name": "exec", "call_id": cid, "input": js}})
        self._w({"timestamp": _iso(t + 2), "type": "response_item",
                 "payload": {"type": "custom_tool_call_output", "call_id": cid,
                             "output": f"Exit code: {code}\nOutput:\n{output}"}})

    def patch(self, t: float, path: str, removed: int = 3, added: int = 5):
        self.n += 1
        cid = f"call_{self.n}"
        body = "*** Begin Patch\n*** Update File: " + path + "\n" + \
               "\n".join("-old" for _ in range(removed)) + "\n" + \
               "\n".join("+new" for _ in range(added)) + "\n*** End Patch"
        self._w({"timestamp": _iso(t), "type": "response_item",
                 "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": cid, "input": body}})
        self._w({"timestamp": _iso(t + 1), "type": "response_item",
                 "payload": {"type": "custom_tool_call_output", "call_id": cid, "output": "Done"}})

    def ask(self, t: float, text: str):
        self._w({"timestamp": _iso(t), "type": "response_item",
                 "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}})

    def plan(self, t: float, items):
        self.n += 1
        self._w({"timestamp": _iso(t), "type": "response_item",
                 "payload": {"type": "function_call", "name": "update_plan", "call_id": f"call_{self.n}",
                             "arguments": json.dumps({"plan": [{"step": a, "status": b} for a, b in items]})}})

    def done(self, t: float):
        self._w({"timestamp": _iso(t), "type": "event_msg", "payload": {"type": "task_complete"}})

    def say(self, t: float, text: str):
        self._w({"timestamp": _iso(t), "type": "response_item",
                 "payload": {"type": "message", "role": "assistant",
                             "content": [{"type": "output_text", "text": text}]}})


def seed_history(data_dir: str, n: int = 1600, seed: int = 19, budget: float = 0.10) -> None:
    """Invented past jobs (as if read from 60 days of earlier sessions) so the demo shows a
    learned dial and a "what Caliper has learned" table. Nothing here is anyone's data.
    The seed is picked so the last 7 days look like the 60 days (about 9% of the jobs that
    ran alone later found wrong in both), so the screenshot does not contradict itself."""
    from .history import fit_and_save
    rng = random.Random(seed)
    base = {("claude-code", "code"): 0.04, ("claude-code", "website"): 0.07, ("claude-code", "paper"): 0.05,
            ("claude-code", "data"): 0.09, ("codex", "code"): 0.05, ("codex", "data"): 0.06,
            ("codex", "infra"): 0.12, ("claude-code", "other"): 0.06}
    keys = list(base)
    now = time.time()
    recs = []
    for i in range(n):
        a, t = rng.choice(keys)
        stages = 1 + int(rng.expovariate(1 / 3))
        fails = sum(1 for _ in range(stages) if rng.random() < 0.08)
        p = base[(a, t)] * (2.2 if fails else 0.7) * (1 + 0.1 * min(stages, 8))
        wrong = rng.random() < min(0.9, p)
        recs.append({"id": f"demo-{i}", "ts": now - 60 * 86400 + i * (59 * 86400 / n), "agent": a, "task": t,
                     "model": "demo-model", "project": rng.choice(["rnaseq-pipeline", "lab-website", "paper-figures"]),
                     "stages": stages, "files": rng.randint(0, 6), "commands": rng.randint(0, 9), "failures": fails,
                     "unfixed": int(fails > 0 and wrong and rng.random() < 0.4), "risky": int(rng.random() < 0.01),
                     "unsure": 0, "answers": 0, "asked": int(rng.random() < 0.03), "stepped": int(rng.random() < 0.02),
                     "minutes": rng.uniform(1, 50), "heuristic": min(0.9, 0.05 + 0.2 * fails),
                     "label": "wrong" if wrong else "right", "why": "you moved on", "evidence": "(demo)"})
    os.makedirs(data_dir, exist_ok=True)
    with open(os.path.join(data_dir, "settings.json"), "w") as f:
        json.dump({"budget": budget}, f)
    fit_and_save(recs, data_dir, {"days": 60, "files": 0, "demo": True})


class DemoWorld:
    def __init__(self, base: Optional[str] = None, live: bool = True):
        self.base = base or tempfile.mkdtemp(prefix="caliper-demo-")
        self.claude_root = os.path.join(self.base, "claude", "projects")
        self.codex_root = os.path.join(self.base, "codex", "sessions")
        self.data_dir = os.path.join(self.base, "data")
        self.live = live
        self._stop = threading.Event()

    def build(self) -> "DemoWorld":
        now = time.time()
        t = now - 26 * 60
        rna = _Claude(self.claude_root, "rnaseq-pipeline", "a1f3c9d2-rna")
        lit = _Claude(self.claude_root, "rnaseq-pipeline", "c90d1e55-lit", parent="a1f3c9d2-rna")
        site = _Claude(self.claude_root, "lab-website", "b7e21c44-web")
        notes = _Claude(self.claude_root, "grant-budget", "f2a9c3d1-grant")
        plate = _Codex(self.codex_root, "plate-reader-driver", "d4c8e0aa-plate", t)
        figs = _Codex(self.codex_root, "paper-figures", "e5b7f1bb-figs", t)
        old = _Codex(self.codex_root, "sample-sheet", "a7c1d2e3-sheet", now - 5 * 3600)
        talk = _Claude(self.claude_root, "lab-website", "d1e2f3a4-talk")
        poster = _Codex(self.codex_root, "conference-poster", "f6a7b8c9-post", t)

        # 1. RNA-seq: done and good (a test failed once, then fixed); you moved on; next job running.
        rna.ask(t, "Switch the differential expression step to a 5% FDR cut-off and rebuild the results table.")
        steps = ["Read the current analysis step", "Change the cut-off to 5% FDR", "Run the tests",
                 "Rebuild the results table", "Explain what changed"]
        rna.plan(t + 5, [(s_, "in_progress" if i == 0 else "pending") for i, s_ in enumerate(steps)])
        rna.tool(t + 10, "Read", {"file_path": rna.cwd + "/pipeline/de.py"})
        rna.tool(t + 14, "Agent", {"description": "Check DESeq2 shrinkage defaults", "prompt": "..."})
        lit.tool(t + 16, "WebSearch", {"query": "DESeq2 lfcShrink apeglm default"})
        rna.plan(t + 30, [(s_, "completed" if i < 1 else "in_progress" if i == 1 else "pending") for i, s_ in enumerate(steps)])
        rna.tool(t + 40, "Edit", {"file_path": rna.cwd + "/pipeline/de.py",
                                  "old_string": "alpha=0.1", "new_string": "alpha=0.05"})
        rna.plan(t + 60, [(s_, "completed" if i < 2 else "in_progress" if i == 2 else "pending") for i, s_ in enumerate(steps)])
        rna.tool(t + 70, "Bash", {"command": "pytest tests/test_de.py -q"},
                 "1 failed, 15 passed in 3.1s\nFAILED tests/test_de.py::test_padj_order", True)
        rna.tool(t + 110, "Edit", {"file_path": rna.cwd + "/pipeline/de.py",
                                   "old_string": "sort_values('pvalue')", "new_string": "sort_values('padj')"})
        rna.tool(t + 140, "Bash", {"command": "pytest tests/test_de.py -q"}, "16 passed in 3.0s")
        rna.plan(t + 150, [(s_, "completed" if i < 3 else "in_progress" if i == 3 else "pending") for i, s_ in enumerate(steps)])
        rna.tool(t + 260, "Bash", {"command": "snakemake -j 8 results/de_table.tsv"}, "12 of 12 steps (100%) done")
        rna.plan(t + 280, [(s_, "completed" if i < 4 else "in_progress") for i, s_ in enumerate(steps)])
        rna.say(t + 300, "The results table is rebuilt with the 5% cut-off: 412 genes pass. One test caught a "
                         "sorting bug on the way, now fixed.")
        rna.plan(t + 302, [(s_, "completed") for s_ in steps])
        rna.ask(t + 420, "Great, thanks. Now make a volcano plot of the top 50 genes for the lab meeting.")
        steps2 = ["Load the new results table", "Draw the volcano plot", "Label the top 50 genes", "Save it for the slides"]
        self._rna_steps = steps2
        rna.plan(t + 425, [(s_, "completed" if i == 0 else "in_progress" if i == 1 else "pending") for i, s_ in enumerate(steps2)])
        rna.tool(t + 430, "Read", {"file_path": rna.cwd + "/results/de_table.tsv"})
        rna.tool(now - 50, "Write", {"file_path": rna.cwd + "/plots/volcano.py", "content": "import matplotlib"})

        # 2. Website: force-pushed to main -> needs you.
        site.ask(t + 20, "Rename 'Team' to 'People' on the lab website and publish it.")
        site.tool(t + 30, "Edit", {"file_path": site.cwd + "/src/pages/people.tsx",
                                   "old_string": "<h2>Team</h2>", "new_string": "<h2>People</h2>"})
        site.tool(t + 60, "Bash", {"command": "npm run build"}, "Compiled successfully in 8.2s")
        site.tool(t + 95, "Bash", {"command": "git commit -am 'People page'"}, "[main 3f2a1c0] People page")
        site.tool(now - 40, "Bash", {"command": "git push --force origin main"},
                  "+ 9c1e2d4...3f2a1c0 main -> main (forced update)")

        # 3. Plate reader: readings time out twice; agent is retrying -> fixing.
        plate.ask(t + 15, "Read the 96-well plate at 450 nm every 10 minutes and save the readings.")
        psteps = ["Find the plate reader", "Update the read settings", "Take a test reading", "Schedule a reading every 10 min"]
        plate.plan(t + 18, [(s_, "in_progress" if i == 0 else "pending") for i, s_ in enumerate(psteps)])
        plate.cmd(t + 20, "python -m driver.scan --port /dev/tty.usbserial", "found PlateReader v2.3")
        plate.plan(t + 40, [(s_, "completed" if i < 1 else "in_progress" if i == 1 else "pending") for i, s_ in enumerate(psteps)])
        plate.patch(t + 55, "driver/protocol.py", 4, 9)
        plate.plan(t + 120, [(s_, "completed" if i < 2 else "in_progress" if i == 2 else "pending") for i, s_ in enumerate(psteps)])
        plate.cmd(now - 160, "python -m driver.read --plate 96 --wavelength 450", "timeout", 1)
        plate.patch(now - 120, "driver/serial.py", 2, 3)
        plate.cmd(now - 70, "python -m driver.read --plate 96 --wavelength 450", "timeout", 1)
        plate.patch(now - 30, "driver/serial.py", 1, 4)

        # 4. Figures: finished, but you said it was wrong; a redo is running.
        figs.ask(t + 10, "Regenerate figures 3 and 4 with the shared colour map.")
        figs.cmd(t + 15, "python make_figs.py --fig 3", "wrote figures/fig3.pdf")
        figs.patch(t + 45, "make_figs.py", 2, 2)
        figs.cmd(t + 80, "python make_figs.py --fig 3 --fig 4", "wrote figures/fig3.pdf figures/fig4.pdf")
        figs.say(t + 110, "Figures 3 and 4 are regenerated with the shared colour map.")
        figs.done(t + 112)
        figs.ask(t + 600, "No, figure 4 still has the old colours. Redo it.")
        figs.patch(t + 640, "style.py", 1, 3)
        figs.cmd(now - 20, "python make_figs.py --fig 4", "wrote figures/fig4.pdf")

        # 5. Grant budget: finished a few minutes ago, not opened yet (unread).
        notes.ask(t + 900, "Add up the equipment lines in budget.csv and check they stay under 50,000.")
        notes.tool(t + 905, "Read", {"file_path": notes.cwd + "/budget.csv"})
        notes.tool(t + 930, "Bash", {"command": "python sum_lines.py budget.csv --section equipment"}, "47,820")
        notes.say(t + 960, "Equipment comes to 47,820, which is under the 50,000 cap by 2,180.")

        # 6. Asked you something and stopped: waiting for your answer (not an error).
        talk.ask(t + 700, "Add the seminar on Friday to the events page.")
        talk.tool(t + 710, "Read", {"file_path": talk.cwd + "/src/pages/events.tsx"})
        talk.tool(t + 730, "Edit", {"file_path": talk.cwd + "/src/pages/events.tsx",
                                    "old_string": "</ul>", "new_string": "<li>Seminar, Fri 3pm</li></ul>"})
        talk.tool(t + 760, "Bash", {"command": "npm run build"}, "Compiled successfully in 7.9s")
        talk.say(now - 240, "The seminar is on the events page and the site builds. The preview is at "
                            "localhost:4321. Shall I publish it to the live site?")
        poster.ask(t + 300, "Put the poster title in English and Spanish, then export a PDF.")
        poster.patch(t + 320, "poster/title.tex", 1, 2)
        poster.cmd(t + 360, "latexmk -pdf poster.tex", "Output written on poster.pdf (1 page)")
        poster.say(now - 600, "The title is now in English and Spanish, and the PDF is in poster/poster.pdf. "
                              "I drafted two English titles. Shall I go with version A?")
        poster.done(now - 598)

        # 7. An older job, finished and seen.
        old.ask(now - 5 * 3600, "Clean up the sample sheet: fix the date column and remove empty rows.")
        old.cmd(now - 5 * 3600 + 30, "python tidy.py samples.csv", "removed 6 empty rows")
        old.say(now - 5 * 3600 + 60, "Dates are now YYYY-MM-DD and 6 empty rows are gone.")
        old.done(now - 5 * 3600 + 61)
        old.ask(now - 5 * 3600 + 300, "thanks!")
        old.say(now - 5 * 3600 + 320, "You're welcome.")
        old.done(now - 5 * 3600 + 321)

        self._sessions = {"rna": rna, "site": site, "plate": plate, "figs": figs}
        seed_history(self.data_dir)
        with open(os.path.join(self.data_dir, "seen.json"), "w") as f:
            json.dump({}, f)
        if self.live:
            threading.Thread(target=self._drip, daemon=True, name="caliper-demo").start()
        return self

    def _drip(self):
        rna, plate, figs = self._sessions["rna"], self._sessions["plate"], self._sessions["figs"]
        steps = itertools.cycle([
            lambda t: rna.tool(t, "Bash", {"command": "python plots/volcano.py"}, "saved plots/volcano.png"),
            lambda t: plate.patch(t, "driver/serial.py", 1, 2),
            lambda t: figs.patch(t, "style.py", 1, 1),
            lambda t: rna.tool(t, "Edit", {"file_path": rna.cwd + "/plots/volcano.py",
                                           "old_string": "top=20", "new_string": "top=50"}),
        ])
        while not self._stop.wait(8.0):
            next(steps)(time.time())

    def stop(self):
        self._stop.set()


def mark_old_seen(console, older_than: float = 3600.0) -> None:
    """Demo: treat jobs finished more than an hour ago as already opened."""
    js = console.jobs_state(hours=12)
    cut = time.time() - older_than
    console.mark_seen([j["id"] for j in js["unread"] if j["last"] < cut])


def demo_connectors(world: DemoWorld) -> List:
    from .connectors import ClaudeCodeConnector, CodexConnector, MuseConnector
    return [ClaudeCodeConnector(world.claude_root, 6), CodexConnector(world.codex_root, 6), MuseConnector()]
