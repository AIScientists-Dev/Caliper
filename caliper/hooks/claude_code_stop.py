"""Hands-free mode for Claude Code (coming; OFF by default; never installed for you).

When Claude Code finishes a turn by asking you something low-risk ("Shall I go ahead?"),
this Stop hook asks the local Caliper console whether it would answer for you. If the
console says yes, the hook tells Claude Code to continue with
"Go ahead with your recommended option." Otherwise it does nothing and the question
waits for you as usual.

It only acts when ALL of these hold:
  * the console is running on this machine and hands-free is switched on there
    (ui.json: "auto_answer": "on");
  * the question is below the console's flag threshold, no safety rule fired, and you
    have not said "No, I want to decide" to questions scoring as high;
  * Claude Code is not already continuing because of a stop hook (no loops).
Any error, timeout or missing console: it stays silent and Claude Code stops normally.

To try it, add this to ~/.claude/settings.json yourself (Caliper never edits it):

  {"hooks": {"Stop": [{"hooks": [{"type": "command",
      "command": "python3 -m caliper.hooks.claude_code_stop"}]}]}}

and set CALIPER_CONSOLE_URL if the console is not on http://127.0.0.1:8765.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    if event.get("stop_hook_active"):
        return 0
    url = os.environ.get("CALIPER_CONSOLE_URL", "http://127.0.0.1:8765").rstrip("/") + "/api/auto_answer"
    body = json.dumps({"session": str(event.get("session_id", ""))}).encode()
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=1.5) as r:
            got = json.loads(r.read().decode() or "{}")
    except Exception:  # noqa: BLE001 - never get in the user's way
        return 0
    answer = got.get("answer")
    if answer:
        print(json.dumps({"decision": "block", "reason": answer}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
