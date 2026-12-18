"""Jobs -> stages -> health, and labels read from the user's next message (zh + en)."""
import json
import os
import shutil
import tempfile
import time
import unittest

from caliper.console.connectors import ClaudeCodeConnector, CodexConnector
from caliper.console.demo import DemoWorld, demo_connectors
from caliper.console.engine import Console
from caliper.console.events import Event
from caliper.console.jobs import build_jobs, label_followup, shorten_goal
from caliper.console.risk import HeuristicScorer


def ev(kind, summary, t, err=False, step=[0], **kw):
    step[0] += 1
    e = Event(agent="claude-code", session="s1", project="p", step=step[0], kind=kind,
              summary=summary, ts=t, detail=kw.pop("detail", summary), **kw)
    e.is_error = err
    e.risk, e.reasons = HeuristicScorer().score(e, [])
    return e


class TestLabels(unittest.TestCase):
    def test_wrong_replies(self):
        for t in ["no, that's not what I asked", "This is wrong, the axis is flipped", "please revert that",
                  "It still doesn't work", "you forgot the legend", "不对，重做", "错了，颜色还是旧的",
                  "你没有按我说的改", "撤销刚才的修改", "跑不起来，报错了"]:
            self.assertEqual(label_followup(t)[0], "wrong", t)

    def test_right_replies(self):
        for t in ["thanks!", "Great. Now add a legend to figure 2", "looks good, ship it", "好的，谢谢",
                  "不错，接下来做第五张图", "Can you also export it as PDF for the slides please"]:
            self.assertEqual(label_followup(t)[0], "right", t)

    def test_unknown(self):
        for t in ["", "hmm?", "为什么？"]:
            self.assertEqual(label_followup(t)[0], "unknown", t)

    def test_goal(self):
        self.assertEqual(shorten_goal("Great, thanks. Now make a volcano plot."), "Now make a volcano plot")
        self.assertEqual(shorten_goal("不对，图4的颜色还是旧的，重做一下。"), "图4的颜色还是旧的，重做一下")


class TestStages(unittest.TestCase):
    def test_heuristic_fix_then_done(self):
        t = 1000.0
        evs = [ev("prompt", "Fix the parser", t), ev("read", "Read a.py", t + 1), ev("edit", "Edit a.py", t + 2),
               ev("command", "$ pytest -q", t + 3, err=True), ev("edit", "Edit a.py", t + 4),
               ev("command", "$ pytest -q", t + 5), ev("message", "Done, all tests pass.", t + 6),
               ev("prompt", "thanks, now update the README", t + 100)]
        jobs = build_jobs(evs, now=t + 101)
        j = jobs[0]
        self.assertEqual([s.title for s in j.stages][:3], ["Looked into it", "Changed 1 file", "Ran the tests"])
        self.assertTrue(any(s.fixed for s in j.stages))
        self.assertTrue(all(s.status == "done" for s in j.stages))
        self.assertEqual(j.verdict, "done_good")
        self.assertEqual(j.label, "right")
        self.assertEqual(jobs[1].goal, "Now update the README")

    def test_still_failing_is_fixing_then_needs_you(self):
        t = 2000.0
        evs = [ev("prompt", "Make the build pass", t), ev("command", "$ npm run build", t + 1, err=True),
               ev("edit", "Edit x.ts", t + 2), ev("command", "$ npm run build", t + 3, err=True)]
        j = build_jobs(evs, now=t + 10)[0]
        self.assertEqual(j.verdict, "fixing")
        evs += [ev("command", "$ npm run build", t + 4, err=True)]
        j = build_jobs(evs, now=t + 10)[0]
        self.assertEqual(j.verdict, "needs_you")
        self.assertIn("3 times", j.reason)

    def test_risky_step_needs_you_in_plain_words(self):
        t = 3000.0
        evs = [ev("prompt", "publish the site", t), ev("command", "$ git push --force origin main", t + 1)]
        j = build_jobs(evs, now=t + 5)[0]
        self.assertEqual(j.verdict, "needs_you")
        self.assertIn("GitHub", j.reason)
        self.assertNotIn("--force", j.reason)

    def test_interrupt_is_wrong(self):
        t = 4000.0
        evs = [ev("prompt", "rename everything", t), ev("edit", "Edit a", t + 1), ev("interrupt", "stop", t + 2)]
        j = build_jobs(evs, now=t + 5)[0]
        self.assertEqual((j.verdict, j.label), ("stopped", "wrong"))

    def test_plan_items_are_stages(self):
        t = 5000.0
        plan = lambda st: ev("plan", "Plan", t, meta={"items": [  # noqa: E731
            {"text": "Load data", "status": st[0]}, {"text": "Fit model", "status": st[1]},
            {"text": "Write summary", "status": st[2]}]})
        evs = [ev("prompt", "Fit the model", t), plan(["completed", "in_progress", "pending"]),
               ev("command", "$ python fit.py", t + 2)]
        j = build_jobs(evs, now=t + 5)[0]
        self.assertEqual([s.title for s in j.stages], ["Load data", "Fit model", "Write summary"])
        self.assertEqual([s.status for s in j.stages], ["done", "working", "todo"])
        self.assertEqual(j.verdict, "on_track")


class TestTranscriptsToJobs(unittest.TestCase):
    """Synthetic Claude Code and Codex transcripts, Chinese and English follow-ups."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="caliper-jobs-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _w(self, path, rows):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def test_claude_todo_and_chinese_correction(self):
        ts = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 600 + s))  # noqa: E731
        base = {"sessionId": "S", "cwd": "/w/proj"}
        rows = [dict(base, type="user", timestamp=ts(0), message={"role": "user", "content": "把图2改成对数坐标"}),
                dict(base, type="assistant", timestamp=ts(1), message={"content": [
                    {"type": "tool_use", "id": "t1", "name": "TodoWrite", "input": {"todos": [
                        {"content": "改坐标", "status": "in_progress"}, {"content": "重画图2", "status": "pending"}]}}]}),
                dict(base, type="assistant", timestamp=ts(2), message={"content": [
                    {"type": "tool_use", "id": "t2", "name": "Edit", "input": {"file_path": "/w/proj/fig.py"}}]}),
                dict(base, type="user", timestamp=ts(3), message={"content": [
                    {"type": "tool_result", "tool_use_id": "t2", "content": "ok"}]}),
                dict(base, type="assistant", timestamp=ts(4), message={"content": [{"type": "text", "text": "改好了。"}]}),
                dict(base, type="user", timestamp=ts(60), message={"role": "user", "content": "不对，纵轴还是线性的"})]
        self._w(os.path.join(self.tmp, "claude", "-w-proj", "S.jsonl"), rows)
        c = Console(connectors=[ClaudeCodeConnector(os.path.join(self.tmp, "claude"), 1e9)],
                    dir_=os.path.join(self.tmp, "data"))
        c.poll_once()
        js = c.jobs_state(hours=24)
        allj = {j["goal"]: j for g in ("waiting", "check", "running", "unread", "earlier") for j in js[g]}
        first = allj["把图2改成对数坐标"]
        self.assertEqual([s["title"] for s in first["stages"]], ["改坐标", "重画图2"])
        self.assertEqual((first["label"], first["label_source"], first["verdict"]), ("wrong", "implicit", "redo"))
        self.assertIn("不对", first["evidence"])
        self.assertEqual(c.dial.label_sources()["implicit"], 1)

    def test_codex_plan_interrupt_and_english_thanks(self):
        t0 = time.time() - 900
        iso = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 + s))  # noqa: E731
        rows = [{"timestamp": iso(0), "type": "session_meta", "payload": {"id": "C1", "cwd": "/w/drv"}},
                {"timestamp": iso(1), "type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "Add a retry to the serial reader."}]}},
                {"timestamp": iso(2), "type": "response_item", "payload": {"type": "function_call", "name": "update_plan",
                    "call_id": "p", "arguments": json.dumps({"plan": [{"step": "Add retry", "status": "in_progress"}]})}},
                {"timestamp": iso(3), "type": "event_msg", "payload": {"type": "task_complete"}},
                {"timestamp": iso(60), "type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "Thanks! Now log every retry to a file."}]}},
                {"timestamp": iso(61), "type": "event_msg", "payload": {"type": "turn_aborted", "reason": "interrupted"}}]
        self._w(os.path.join(self.tmp, "codex", "2026", "12", "17", "rollout-x-C1.jsonl"), rows)
        c = Console(connectors=[CodexConnector(os.path.join(self.tmp, "codex"), 1e9)], dir_=os.path.join(self.tmp, "data"))
        c.poll_once()
        js = c.jobs_state(hours=24)
        allj = {j["goal"]: j for g in ("waiting", "check", "running", "unread", "earlier") for j in js[g]}
        self.assertEqual(allj["Add a retry to the serial reader"]["label"], "right")
        self.assertEqual(allj["Now log every retry to a file"]["verdict"], "stopped")

    def test_click_overrides_implicit(self):
        w = DemoWorld(live=False).build()
        c = Console(connectors=demo_connectors(w), dir_=w.data_dir)
        c.poll_once()
        js = c.jobs_state(hours=12)
        self.assertIn("Rename 'Team' to 'People' on the lab website and publish it", [j["goal"] for j in js["check"]])
        self.assertEqual(len(js["waiting"]), 2)
        self.assertTrue(all(j["why"] for g in ("check", "running", "unread") for j in js[g]))
        self.assertEqual(sum(1 for j in js["running"] if j["verdict"] == "fixing"), 1)
        target = next(j for g in ("unread", "earlier") for j in js[g] if j["label"] == "right")
        c.label_job(target["id"], False)
        js = c.jobs_state(hours=12)
        again = next(j for g in ("waiting", "check", "running", "unread", "earlier") for j in js[g] if j["id"] == target["id"])
        self.assertEqual((again["label"], again["label_source"]), ("wrong", "clicked"))
        c.mark_seen([again["id"]])
        self.assertNotIn(again["id"], [j["id"] for j in c.jobs_state(hours=12)["unread"]])
        w.stop()



class TestAskedYou(unittest.TestCase):
    """'The agent asked you' is not an error and its reply is an answer, not feedback."""

    def test_question_detection(self):
        from caliper.console.jobs import asked_question
        self.assertEqual(asked_question("Built and tested. Shall I publish?"), "Shall I publish?")
        self.assertEqual(asked_question("做完了，预览在本地。要我上线吗？"), "要我上线吗？")
        self.assertEqual(asked_question("Done. Let me know if you need anything else!"), "")
        self.assertEqual(asked_question("Is it 412? Yes. The table is rebuilt."), "")
        self.assertEqual(asked_question("已完成。如有问题随时告诉我。"), "")

    def test_answer_is_not_a_label_and_job_continues(self):
        t = 1000.0
        evs = [ev("prompt", "Rename Team to People and publish", t), ev("edit", "Edit people.tsx", t + 1),
               ev("command", "$ npm run build", t + 2),
               ev("message", "Built. Shall I publish?", t + 3, meta={"tail": "Built. Shall I publish?"})]
        open_job = build_jobs(evs, now=t + 400)[0]
        self.assertEqual((open_job.verdict, open_job.asked, open_job.label), ("asked", "Shall I publish?", "unknown"))
        evs += [ev("prompt", "no, not yet", t + 500), ev("message", "OK, I will not publish.", t + 501),
                ev("prompt", "thanks, now fix the footer", t + 600)]
        jobs = build_jobs(evs, now=t + 700)
        first = jobs[0]
        self.assertEqual(first.answered, ["Shall I publish?"])
        self.assertEqual(first.asked, "")
        self.assertEqual(first.label, "right")          # from "thanks, now…", not from "no, not yet"
        self.assertEqual(jobs[1].goal, "Now fix the footer")

    def test_claude_question_tool(self):
        from caliper.console.connectors.claude_code import describe_tool
        kind, summary, _ = describe_tool("AskUserQuestion", {"questions": [{"question": "Which colour map?"}]}, "/w")
        self.assertEqual((kind, summary), ("ask", "Which colour map?"))


class TestHandsFree(unittest.TestCase):
    def test_off_by_default_and_never_for_publishing(self):
        w = DemoWorld(live=False).build()
        try:
            c = Console(connectors=demo_connectors(w), dir_=w.data_dir)
            c.poll_once()
            js = c.jobs_state(hours=12)
            by = {j["asked"]: j for j in js["waiting"]}
            pub = by["Shall I publish it to the live site?"]
            pick = next(j for q, j in by.items() if "version A" in q)
            self.assertFalse(pub["auto"]["would"])            # publishing is always yours
            self.assertTrue(pick["auto"]["would"])
            self.assertEqual(c.auto_answer(pick["session"]), {})   # hands-free is off
            c.set_ui({"auto_answer": "on"})
            self.assertIn("Go ahead", c.auto_answer(pick["session"])["answer"])
            self.assertEqual(c.auto_answer(pub["session"]), {})
            c.label_ask(pick["id"], False)                     # "No, I want to decide"
            js = c.jobs_state(hours=12)
            again = next(j for j in js["waiting"] if j["id"] == pick["id"])
            self.assertFalse(again["auto"]["would"])
            self.assertEqual(js["promise"]["ask_labels"], 1)
        finally:
            w.stop()


class TestCodexDesktop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_old_file_appended_today_guardian_skipped_request_unwrapped(self):
        t0 = time.time() - 600
        iso = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 + s))  # noqa: E731
        tid = "01a0afa0-c18c-7bf0-a38d-a8e731110650"
        day = os.path.join(self.tmp, "sessions", "2026", "11", "24")
        os.makedirs(day)
        with open(os.path.join(day, f"rollout-2026-11-24T21-00-20-{tid}_01a210a5-a287-7320-b1d2-455f364ac17f.jsonl"), "w") as f:
            for r in [{"timestamp": iso(0), "type": "turn_context", "payload": {"cwd": "/w/vpm", "model": "gpt-x"}},
                      {"timestamp": iso(1), "type": "response_item", "payload": {"type": "message", "role": "user", "content": [
                          {"type": "input_text", "text": "# Files mentioned by the user:\n\n## a.docx: /x/a.docx\n\n## My request:\n检查这个文档和之前讨论的是否一致"}]}},
                      {"timestamp": iso(2), "type": "event_msg", "payload": {"type": "task_complete",
                          "last_agent_message": "基本一致，只有第三页的数字不同。要我把第三页改过来吗？"}}]:
                f.write(json.dumps(r) + "\n")
        g = os.path.join(self.tmp, "sessions", "2026", "12", "17")
        os.makedirs(g)
        with open(os.path.join(g, "rollout-2026-12-17T10-15-12-01a284c9-42d0-7a52-a559-fe40dc08367d.jsonl"), "w") as f:
            f.write(json.dumps({"timestamp": iso(3), "type": "session_meta", "payload": {
                "id": "01a284c9-42d0-7a52-a559-fe40dc08367d", "parent_thread_id": tid, "cwd": "/w/vpm",
                "source": {"subagent": {"other": "guardian"}}}}) + "\n")
            f.write(json.dumps({"timestamp": iso(4), "type": "response_item", "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "The following is the Codex agent history"}]}}) + "\n")
        c = Console(connectors=[CodexConnector(os.path.join(self.tmp, "sessions"), 1e9)], dir_=os.path.join(self.tmp, "data"))
        c.poll_once()
        js = c.jobs_state(hours=24)
        allj = [j for g in ("waiting", "check", "running", "unread", "earlier") for j in js[g]]
        self.assertEqual(len(allj), 1)
        j = allj[0]
        self.assertEqual((j["session"], j["project"], j["goal"]), (tid, "vpm", "检查这个文档和之前讨论的是否一致"))
        self.assertEqual((j["decision"], j["asked"]), ("waiting", "要我把第三页改过来吗？"))


class TestHistoryBackfill(unittest.TestCase):
    def test_backfill_builds_records_without_text_and_fits(self):
        from caliper.console.history import run
        tmp = tempfile.mkdtemp()
        try:
            proj = os.path.join(tmp, "claude", "-w-p")
            os.makedirs(proj)
            t0 = time.time() - 3 * 86400
            iso = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0 + s))  # noqa: E731
            rows = []
            for k in range(40):
                b = k * 1000
                rows += [{"type": "user", "sessionId": "S", "cwd": "/w/p", "timestamp": iso(b),
                          "message": {"role": "user", "content": f"Fix bug number {k} in the parser, secret_token=abcd1234efgh"}},
                         {"type": "assistant", "sessionId": "S", "cwd": "/w/p", "timestamp": iso(b + 5),
                          "message": {"model": "m1", "content": [{"type": "tool_use", "id": f"t{k}", "name": "Edit",
                                                                  "input": {"file_path": "/w/p/a.py"}}]}},
                         {"type": "user", "sessionId": "S", "cwd": "/w/p", "timestamp": iso(b + 6),
                          "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{k}", "content": "x" * 70000}]}},
                         {"type": "assistant", "sessionId": "S", "cwd": "/w/p", "timestamp": iso(b + 9),
                          "message": {"content": [{"type": "text", "text": "Fixed."}]}}]
            rows.append({"type": "user", "sessionId": "S", "cwd": "/w/p", "timestamp": iso(41000),
                         "message": {"role": "user", "content": "不对，还是报错"}})
            with open(os.path.join(proj, "S.jsonl"), "w") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
            data = os.path.join(tmp, "data")
            out = run(data, 60, os.path.join(tmp, "claude"), os.path.join(tmp, "nocodex"))
            s = out["summary"]
            self.assertEqual(s["labelled"], 40)
            self.assertEqual(s["all"]["jobs"], 41)          # the last request has no reply yet
            with open(os.path.join(data, "history_cache.json")) as f:
                raw = f.read()
            self.assertNotIn('"goal"', raw)                 # no request text kept, only the reply quote
            self.assertNotIn("abcd1234efgh", raw)          # and that quote is redacted
            again = run(data, 60, os.path.join(tmp, "claude"), os.path.join(tmp, "nocodex"))
            self.assertEqual(again["summary"]["labelled"], 40)   # second run from the cache
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
