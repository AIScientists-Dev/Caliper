"""LocalLLM talks to any OpenAI-compatible server with the standard library."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from caliper.llm import LocalLLM, make_llm


@pytest.fixture
def server():
    seen = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
            out = json.dumps({"choices": [{"message": {"content": "hello from " + body["model"]}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1", seen
    httpd.shutdown()


def test_local_provider_from_env(server, monkeypatch):
    url, seen = server
    monkeypatch.setenv("CALIPER_PROVIDER", "local")
    monkeypatch.setenv("CALIPER_LLM_URL", url)
    monkeypatch.setenv("CALIPER_LLM_MODEL", "qwen3:14b")
    llm = make_llm()
    assert isinstance(llm, LocalLLM)
    assert llm.complete("hi", system="be brief") == "hello from qwen3:14b"
    req = seen[0]
    assert req["path"] == "/v1/chat/completions"
    assert req["body"]["messages"][0] == {"role": "system", "content": "be brief"}
    assert req["body"]["messages"][1] == {"role": "user", "content": "hi"}
    assert req["auth"] is None


def test_key_sent_only_when_set(server, monkeypatch):
    url, seen = server
    LocalLLM(model="m", url=url, api_key="secret").complete("x")
    assert seen[0]["auth"] == "Bearer secret"


def test_default_model_follows_doctor(monkeypatch):
    monkeypatch.delenv("CALIPER_LLM_MODEL", raising=False)
    monkeypatch.setenv("CALIPER_JUDGE_TIER", "small")
    from caliper.console.risk import pick_model
    llm = LocalLLM()
    assert llm.model == pick_model()["model"]
    assert llm.url == "http://127.0.0.1:11434/v1"


def test_unreachable_server_says_what_to_do():
    llm = LocalLLM(model="qwen3:14b", url="http://127.0.0.1:9/v1", timeout=2)
    with pytest.raises(RuntimeError, match="ollama pull qwen3:14b"):
        llm.complete("x")
