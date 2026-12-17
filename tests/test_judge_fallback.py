"""The local judge is optional: when its endpoint is missing or disappears mid-run, the
console keeps working on rules, without errors."""
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from caliper.console.demo import DemoWorld, demo_connectors
from caliper.console.engine import Console
from caliper.console.judge import JobJudge, JudgeCache
from caliper.console.risk import LLMJudgeScorer

SUMMARY = {"goal": "Rename a page", "stages": [{"name": "Found where the page title lives", "status": "done",
                                                "reason": "ok"}], "verdict": "done_good", "why": "fine"}


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FakeModel:
    """A tiny OpenAI-compatible server. `mode`: ok | reject_reasoning | slow."""

    def __init__(self, mode="ok"):
        self.mode, self.bodies = mode, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self._send(200, {"data": [{"id": "m"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.bodies.append(body)
                if outer.mode == "reject_reasoning" and "reasoning_effort" in body:
                    return self._send(400, {"error": "unknown field reasoning_effort"})
                if outer.mode == "slow":
                    time.sleep(2)
                self._send(200, {"choices": [{"message": {"content": json.dumps(SUMMARY)}}]})

            def _send(self, code, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.port = free_port()
        self.srv = HTTPServer(("127.0.0.1", self.port), H)
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def wait(cond, sec=5.0):
    t = time.time() + sec
    while time.time() < t:
        if cond():
            return True
        time.sleep(0.05)
    return False


class TestScorerFallback(unittest.TestCase):
    def test_no_endpoint_is_not_usable_and_fails_fast(self):
        s = LLMJudgeScorer(url=f"http://127.0.0.1:{free_port()}/v1", model="m")
        self.assertFalse(s.alive())
        t = time.time()
        with self.assertRaises(RuntimeError):
            s.complete_json("x")
        self.assertLess(time.time() - t, 3.0)          # refused connection: no retries
        self.assertFalse(JobJudge(s).usable())

    def test_reasoning_field_dropped_when_server_refuses_it(self):
        m = FakeModel("reject_reasoning")
        try:
            s = LLMJudgeScorer(url=m.url, model="m")
            self.assertIn("Found where", s.complete_json("x"))
            self.assertEqual(s.reasoning, "")
            self.assertNotIn("reasoning_effort", m.bodies[-1])
        finally:
            m.stop()

    def test_timeout_marks_judge_down(self):
        m = FakeModel("slow")
        try:
            s = LLMJudgeScorer(url=m.url, model="m")
            s.json_timeout, s.retries = 0.3, 1
            with self.assertRaises(RuntimeError):
                s.complete_json("x")
            self.assertFalse(s._alive)
            self.assertEqual(s.failures, 1)
        finally:
            m.stop()

    def test_per_step_judging_is_off_by_default(self):
        m = FakeModel()
        try:
            s = LLMJudgeScorer(url=m.url, model="m")
            from caliper.console.events import Event
            e = Event(agent="claude-code", session="s", project="p", step=1, kind="command",
                      summary="$ ls", ts=time.time())
            s.score(e, [])
            self.assertEqual(m.bodies, [])
        finally:
            m.stop()


class TestConsoleSurvivesJudgeLoss(unittest.TestCase):
    def test_endpoint_disappears_mid_run(self):
        m = FakeModel()
        w = DemoWorld(live=False).build()
        try:
            scorer = LLMJudgeScorer(url=m.url, model="m")
            c = Console(connectors=demo_connectors(w), dir_=w.data_dir, scorer=scorer)
            c.poll_once()
            js = c.jobs_state(hours=12)
            asked = [j for j in js["check"] + js["waiting"] if not j.get("judge")]
            self.assertTrue(asked)
            # the judge fills in purpose-level stages in the background
            self.assertTrue(wait(lambda: any(j.get("judge") for g in ("check", "waiting")
                                             for j in c.jobs_state(hours=12)[g])))
            # now the endpoint goes away
            m.stop()
            c.judge.summaries.clear()
            c.judge.cache._d.clear()                  # nothing cached: it must ask, and fail
            js = c.jobs_state(hours=12)              # queues refreshes; they must fail quietly
            wait(lambda: not c.judge._pending, 5.0)
            self.assertFalse(c.judge.usable())
            js = c.jobs_state(hours=12)
            self.assertFalse(js["promise"]["judge"])
            for g in ("check", "waiting"):
                for j in js[g]:
                    self.assertNotIn("judge", j)            # rule-based stages again
                    self.assertTrue(j["stages"])
            st = c.state(hours=12)
            self.assertFalse(st["scorer"]["alive"])
        finally:
            w.stop()

    def test_judge_cache_survives_restart(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "judge_cache.json")
        c = JudgeCache(p)
        k = c.key("sum", "prompt text")
        self.assertNotIn("prompt text", k)
        c.put(k, SUMMARY)
        c.save()
        self.assertEqual(JudgeCache(p).get(k)["goal"], "Rename a page")


class TestJudgedLabelsInRefit(unittest.TestCase):
    def test_apply_judge_overrides_rules(self):
        from caliper.console.history import apply_judge
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "judge_labels.json"), "w") as f:
            json.dump({"jobs": {"a": {"task": "video", "stepped": 0}}}, f)
        recs = [{"id": "a", "task": "other", "stepped": 1}, {"id": "b", "task": "code", "stepped": 1}]
        self.assertEqual(apply_judge(recs, d), 1)
        self.assertEqual((recs[0]["task"], recs[0]["stepped"], recs[0]["stepped_rule"]), ("video", 0, 1))
        self.assertEqual((recs[1]["task"], recs[1]["stepped"]), ("code", 1))

    def test_no_problem_is_not_pushback(self):
        from caliper.console.jobs import label_followup
        self.assertNotEqual(label_followup("好的，没有问题。")[0], "wrong")
        self.assertEqual(label_followup("这里有问题，标题错了")[0], "wrong")


if __name__ == "__main__":
    unittest.main()
