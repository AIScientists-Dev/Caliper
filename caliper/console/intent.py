"""Command bar: plain English / Chinese instructions -> a patch on a FIXED set of UI settings.

Deterministic rules first. If they do not match and a local OpenAI-compatible model is
configured, the model may map the phrase onto the same settings; its answer is
validated against the schema below and anything else is dropped. The model never
writes code or HTML.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional, Tuple

DEFAULT_UI = {
    "preset": "default",      # default | focus | wall
    "theme": "auto",          # auto | light | dark
    "font_scale": 1.0,        # 0.85 .. 1.6
    "agents": [],             # [] = all; else subset of AGENTS
    "status": "all",          # all | attention (hide passed) | red (only stops)
    "spot_checks": "auto",    # auto | on | off  (auto: off once your replies give enough labels)
    "auto_answer": "off",     # off | on   hands-free mode (needs the optional hook in caliper/hooks)
    "kinds": [],              # [] = all; else subset of KINDS
    "group_by": "session",    # session | project | agent
    "window_hours": 2,        # how far back the stream and queue look
    "notify": False,          # browser notifications for new amber/red items
}
PRESETS = ("default", "focus", "wall")
THEMES = ("auto", "light", "dark")
STATUSES = ("all", "attention", "red")
GROUPS = ("session", "project", "agent")
AGENTS = ("claude-code", "codex", "muse")
KINDS = ("edit", "command", "web", "message", "read", "other")


def validate(patch: dict) -> dict:
    """Keep only known keys with legal values."""
    out: dict = {}
    for k, v in (patch or {}).items():
        if k == "preset" and v in PRESETS:
            out[k] = v
        elif k == "theme" and v in THEMES:
            out[k] = v
        elif k == "status" and v in STATUSES:
            out[k] = v
        elif k == "group_by" and v in GROUPS:
            out[k] = v
        elif k == "font_scale":
            try:
                out[k] = round(min(1.6, max(0.85, float(v))), 2)
            except (TypeError, ValueError):
                pass
        elif k == "window_hours":
            try:
                out[k] = round(min(48.0, max(0.25, float(v))), 2)
            except (TypeError, ValueError):
                pass
        elif k == "agents" and isinstance(v, list):
            out[k] = [a for a in v if a in AGENTS]
        elif k == "kinds" and isinstance(v, list):
            out[k] = [a for a in v if a in KINDS]
        elif k == "auto_answer" and v in ("on", "off"):
            out[k] = v
        elif k == "spot_checks" and v in ("auto", "on", "off"):
            out[k] = v
        elif k == "notify" and isinstance(v, bool):
            out[k] = v
    return out


_AGENT_WORDS = {
    "claude-code": r"claude(\s*code)?|cc\b",
    "codex": r"codex",
    "muse": r"muse",
}
_KIND_WORDS = {
    "edit": r"edits?|file changes?|改动|编辑|修改",
    "command": r"commands?|shell|terminal|命令",
    "web": r"web|brows(er|ing)|网页|浏览",
    "message": r"messages?|chat|消息|对话",
}
_CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "八": 8, "十": 10, "十二": 12, "半": 0.5}

Rule = Tuple[re.Pattern, Callable[[re.Match, dict], dict]]


def _num(s: str) -> float:
    s = s.strip()
    if s in _CN_NUM:
        return _CN_NUM[s]
    return float(s)


def _rules() -> List[Rule]:
    R: List[Tuple[str, Callable[[re.Match, dict], dict]]] = [
        # presets
        (r"\b(focus|simple|minimal)\b|简化|简洁|专注", lambda m, s: {"preset": "focus"}),
        (r"\b(wall|big\s*screen|tv|second\s*monitor)\b|大屏|墙", lambda m, s: {"preset": "wall"}),
        (r"\b(default|normal|standard)\s*(view|layout|mode)?\b|默认", lambda m, s: {"preset": "default"}),
        # theme
        (r"\bdark\b|暗色|深色|夜间", lambda m, s: {"theme": "dark"}),
        (r"\blight\b|亮色|浅色|白天", lambda m, s: {"theme": "light"}),
        # font size
        (r"\b(bigger|larger|increase)\b.*\b(text|font|type)\b|\b(text|font)\b.*\b(bigger|larger)\b|字.*大|放大",
         lambda m, s: {"font_scale": s.get("font_scale", 1.0) + 0.15}),
        (r"\b(smaller|decrease)\b.*\b(text|font|type)\b|\b(text|font)\b.*\bsmaller\b|字.*小|缩小",
         lambda m, s: {"font_scale": s.get("font_scale", 1.0) - 0.15}),
        # status filters
        (r"only\s+(show\s+)?(red|stops?|danger|critical)|just\s+(the\s+)?red|只看红|只要红|红色的",
         lambda m, s: {"status": "red"}),
        (r"hide\s+(the\s+)?(passed|green|ok)|only\s+(show\s+)?(flagged|problems?|issues?|amber|attention)|"
         r"隐藏.*(通过|绿)|只看(有问题|需要|黄|标记)",
         lambda m, s: {"status": "attention"}),
        (r"show\s+(all|everything)(\s+steps)?|显示全部|全部显示|所有步骤",
         lambda m, s: {"status": "all", "agents": [], "kinds": []}),
        # grouping
        (r"group\s+by\s+project|按项目", lambda m, s: {"group_by": "project"}),
        (r"group\s+by\s+agent|按(智能体|代理|agent)", lambda m, s: {"group_by": "agent"}),
        (r"group\s+by\s+session|按会话", lambda m, s: {"group_by": "session"}),
        # time window
        (r"(last|past)\s+(\d+(?:\.\d+)?)\s*(h|hours?)\b", lambda m, s: {"window_hours": float(m.group(2))}),
        (r"(last|past)\s+(\d+)\s*(m|min|minutes?)\b", lambda m, s: {"window_hours": float(m.group(2)) / 60}),
        (r"(last|past)\s+hour\b", lambda m, s: {"window_hours": 1}),
        (r"(?:最近|过去)\s*([0-9]+(?:\.[0-9]+)?|十二|[一两二三四五六八十半])\s*(?:个)?\s*小时",
         lambda m, s: {"window_hours": _num(m.group(1))}),
        (r"(?:最近|过去)\s*([0-9]+)\s*分钟", lambda m, s: {"window_hours": float(m.group(1)) / 60}),
        (r"\btoday\b|今天", lambda m, s: {"window_hours": 24}),
        # notifications
        (r"(turn\s+on|enable)\s+notif|notify\s+me|打开通知|开启通知", lambda m, s: {"notify": True}),
        (r"(turn\s+off|disable|mute)\s+notif|关闭通知|别通知|静音", lambda m, s: {"notify": False}),
    ]
    return [(re.compile(p, re.I), f) for p, f in R]


_RULES = _rules()


def _agent_kind_filters(text: str) -> dict:
    """'only show Claude Code', '只看 codex 的命令' -> agents / kinds subsets."""
    t = text.lower()
    restrict = re.search(r"\b(only|just)\b|只看|只显示|仅", t)
    hide = re.search(r"\b(hide|without|no)\b|隐藏|不看|不要", t)
    agents = [a for a, p in _AGENT_WORDS.items() if re.search(p, t, re.I)]
    kinds = [k for k, p in _KIND_WORDS.items() if re.search(p, t, re.I)]
    patch: dict = {}
    if agents and (restrict or not hide):
        patch["agents"] = agents
    elif agents and hide:
        patch["agents"] = [a for a in AGENTS if a not in agents]
    if kinds and restrict:
        patch["kinds"] = kinds
    elif kinds and hide:
        patch["kinds"] = [k for k in KINDS if k not in kinds]
    return patch


def parse(text: str, state: Optional[dict] = None) -> dict:
    """Deterministic parse. Returns a validated patch ({} if nothing matched)."""
    state = dict(DEFAULT_UI, **(state or {}))
    patch: dict = {}
    for pat, fn in _RULES:
        m = pat.search(text)
        if m:
            patch.update(fn(m, dict(state, **patch)))
    patch.update(_agent_kind_filters(text))
    if re.search(r"\b(reset|clear)\b.*\b(filters?|view|all)?|重置|恢复默认|清除", text, re.I) and not patch:
        patch = {k: DEFAULT_UI[k] for k in ("agents", "kinds", "status", "window_hours", "font_scale")}
    return validate(patch)


_LLM_PROMPT = """Map the user's request onto these dashboard settings. Reply with a JSON object
containing ONLY the keys that should change, or {{}} if nothing fits.

Settings and allowed values:
  preset: "default" | "focus" | "wall"
  theme: "auto" | "light" | "dark"
  font_scale: number 0.85-1.6 (current {font_scale})
  agents: list from ["claude-code","codex","muse"] ([] = all)
  status: "all" | "attention" (hide passed steps) | "red" (only always-ask steps)
  kinds: list from ["edit","command","web","message","read","other"] ([] = all)
  group_by: "session" | "project" | "agent"
  window_hours: number 0.25-48
  notify: true | false

Request: {text}
JSON:"""


def parse_with_fallback(text: str, state: Optional[dict] = None, llm=None) -> Dict:
    """Rules first; then the local model (if any). Returns {patch, source}."""
    patch = parse(text, state)
    if patch:
        return {"patch": patch, "source": "rules"}
    if llm is not None:
        try:
            from ..util import extract_json
            raw = llm(_LLM_PROMPT.format(text=text[:300],
                                         font_scale=(state or {}).get("font_scale", 1.0)))
            patch = validate(extract_json(raw))
            if patch:
                return {"patch": patch, "source": "local-model"}
        except Exception:  # noqa: BLE001
            pass
    return {"patch": {}, "source": "none"}


def describe(patch: dict) -> List[dict]:
    """Human-readable chips for a patch: [{key, text}]."""
    names = {"claude-code": "Claude Code", "codex": "Codex", "muse": "Muse"}
    chips = []
    for k, v in patch.items():
        if k == "agents":
            t = "All agents" if not v else "Showing: " + ", ".join(names.get(a, a) for a in v) + " only"
        elif k == "kinds":
            t = "All step kinds" if not v else "Kinds: " + ", ".join(v)
        elif k == "status":
            t = {"all": "All steps", "attention": "Hiding passed steps", "red": "Only always-ask steps"}[v]
        elif k == "preset":
            t = "Layout: " + {"default": "Default", "focus": "Focus", "wall": "Wall"}[v]
        elif k == "theme":
            t = "Theme: " + v
        elif k == "font_scale":
            t = f"Text size {int(round(v * 100))}%"
        elif k == "group_by":
            t = "Grouped by " + v
        elif k == "window_hours":
            t = f"Last {v:g} h" if v >= 1 else f"Last {int(round(v * 60))} min"
        elif k == "notify":
            t = "Notifications " + ("on" if v else "off")
        else:
            t = f"{k}: {json.dumps(v)}"
        chips.append({"key": k, "text": t})
    return chips
