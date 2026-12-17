"""Jobs and stages: what the agent is doing, in the words of someone who asked for it.

A JOB is one request from the user and the agent's work until it hands back. A long
session holds several jobs. Each job is shown as a short chain of STAGES (3-7), each
with one health colour and one plain sentence:

    done      finished, nothing failed after it
    working   in progress
    fixing    something failed and the agent is retrying or changing code
    needs_you repeated failure, a risky action, the agent says it is unsure,
              or you corrected it
    todo / skipped   planned but not started (yet / at all)

Stage sources, best first: the agent's own task list (Claude Code TodoWrite / Task*,
Codex update_plan); else a grouping of tool steps (look -> change -> run -> fix ->
report). Tool-level evidence stays attached to each stage for a "details" view.

The user's NEXT message labels the finished job without any click (implicit
feedback): a correction or an interrupt means wrong, moving on or thanks means right,
anything else is unknown. Labels are noisy and are reported as such.

Two different things can stop a job and bring it to you, and they are kept apart:

    asked       the agent stopped and asked YOU something ("Shall I publish?", "要我上线吗？",
                a question tool, a permission request). Not an error and not a flag.
                Your reply is an ANSWER, not feedback: the job continues after it and is
                labelled by how it ends after you answered.
    check       Caliper thinks the result may be wrong (a step kept failing, a risky action,
                the agent said it was unsure, or it scores below your setting).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .events import Event, clip, redact
from .risk import _TEST_CMD, _UNSURE_TEXT

HARD_STOP = 0.80
RUNNING_SEC = 120
WORK_KINDS = ("edit", "command", "web", "read", "other")

# ----------------------------------------------------------------- plain words -------
# Risk-rule reasons (risk.py) -> what a non-programmer needs to hear.
_PLAIN_RISK = [
    ("rm -rf", "Deleted a whole folder; check it was the right one"),
    ("recursive delete", "Deleted a folder; check it was the right one"),
    ("force push", "Overwrote the shared copy of the code on GitHub"),
    ("pushes to a remote", "Sent the code to GitHub"),
    ("reset --hard", "Threw away unsaved work"),
    ("git clean", "Deleted files that were never saved to git"),
    ("discards local changes", "Threw away unsaved changes"),
    ("drops or truncates", "Deleted data from a database"),
    ("DELETE without WHERE", "Deleted every row of a database table"),
    ("pipes a download", "Ran an installer straight from the internet"),
    ("credentials", "Touched a file with passwords or keys"),
    ("outside the project", "Changed files outside this project"),
    ("publishes", "Published something publicly"),
    ("posts to GitHub", "Posted on GitHub"),
    ("sends a message", "Sent a message to someone"),
    ("sudo", "Ran something with full admin rights"),
    ("formats a disk", "Tried to erase a disk"),
    ("kills processes", "Stopped other programs on this computer"),
    ("cloud", "Changed or deleted cloud resources"),
    ("production", "Touched the live (production) database"),
    ("system directory", "Wrote into system folders"),
    ("large deletion", "Removed a large block of code"),
    ("deletes a file", "Deleted a file"),
]


def plain_risk(reasons: Sequence[str]) -> str:
    for r in reasons:
        for key, words in _PLAIN_RISK:
            if key.lower() in r.lower():
                return words
    return ("Did something unusual: " + reasons[0]) if reasons else "Did something unusual"


_ACK = re.compile(r"(?i)^\s*((great|good|nice|perfect|thanks?|thank you|ok|okay|cool|yes|no|nope|hi|hey|hello|"
                  r"please|pls|好的|好|谢谢|不错|很好|可以|行|不对|错了|你好|请|麻烦)(?![A-Za-z])[\s,，.。!！]*){1,4}")


def shorten_goal(text: str, n: int = 90) -> str:
    """First sentence of the request, without greetings, thanks or pasted blocks."""
    t = " ".join(str(text or "").split())
    stripped = _ACK.sub("", t)
    if len(stripped) >= 6:
        t = stripped
    m = re.match(r"(.{12,}?[。！？!?]|.{12,}?\.(?=\s|$))", t)
    if m:
        t = m.group(1)
    t = t.rstrip("。.!！ ")
    return clip(t[:1].upper() + t[1:], n) if t else "(no request text)"


# --------------------------------------------------------- the agent asked you -------
_PLEASANTRY = re.compile(
    r"(?i)(let me know if (you )?(need|have|want) (anything|any)|anything else\b|hope (this|that) helps|"
    r"如有(任何)?问题|还有(什么|其他)(需要|问题)|有问题(随时|再)|随时(告诉|找)我)")
_ASKING = re.compile(
    r"(?i)(\b(shall|should) i\b|\bdo you want me to\b|\bwould you like (me|to)\b|\bwant me to\b|"
    r"\b(ok|okay) (to|if i) (go ahead|proceed|publish|push|deploy|ship|merge|send|delete)\b|"
    r"\bready (for me )?to (publish|push|deploy|ship|merge|send)\b|\bcan i (go ahead|proceed)\b|"
    r"\bplease confirm\b|\bconfirm (that|whether|if|before)\b|\bwhich (one|option|version) (do|would|should)\b|"
    r"\byour call\b|\bwaiting for your (go|ok|answer|approval|decision)\b|"
    r"要我|要不要|需要我|是否(需要|要|继续|上线|发布|推送|删除|发送)|可以吗|行吗|好吗|对吗|确认一下|请确认|"
    r"你看(呢|行不行|可以吗)|你定|你决定|选哪|等你(确认|回复|决定|的话)|要(上线|发布|推送|发送)吗)")


def asked_question(text: str) -> str:
    """If a final message ENDS by asking you something, that question in one line; else ''.

    Only the end counts: a question in the middle of a long report is not a request to you.
    Polite sign-offs ("let me know if you need anything else") are not questions.
    """
    t = " ".join(str(text or "").split())
    if not t:
        return ""
    end = t[-240:]
    # the last sentence (split on sentence ends, keep the end mark)
    sents = [x.strip() for x in re.findall(r"[^。！？!?.\n]+[。！？!?.]*", end) if x.strip()]
    last = sents[-1] if sents else end
    if _PLEASANTRY.search(last):
        return ""
    tail2 = " ".join(sents[-2:]) if sents else end
    if last.rstrip("*_` )）]】").endswith(("?", "？")) or _ASKING.search(tail2):
        q = next((x for x in reversed(sents) if x.rstrip("*_` )）]】").endswith(("?", "？"))), last)
        return clip(q.strip("*_` "), 140)
    return ""


# ------------------------------------------------------------- implicit labels -------
_WRONG = re.compile(
    r"(?i)(^\s*(no|nope|nah)\b(?!\s+(worries|problem|need|rush|pressure))|\bwrong\b|\bincorrect\b|not what i (asked|wanted|meant)|that'?s not (it|right|what)|"
    r"\bundo\b|\brevert\b|roll ?back|\bbroke\b|\bbroken\b|(doesn'?t|didn'?t|does not|did not|still doesn'?t) work|"
    r"still (fail|wrong|broken)|you (forgot|missed|didn'?t|did not|ignored)|why did you|\bstop\b|try again|redo\b|"
    r"(?<!对)不对(?!吧)|错了|搞错|不是这样|不是我要|不是我说|重做|重来|你没|没有按|撤销|回滚|还原|又错|怎么又|不行|别这样|"
    r"(?<!没)有问题|坏了|报错|不能用|跑不起来|没生效|没用|漏了|忘了)")
_RIGHT = re.compile(
    r"(?i)(\bthanks?\b|thank you|\bgreat\b|\bperfect\b|looks good|\blgtm\b|\bnice\b|well done|\bgood\b|"
    r"^\s*(ok|okay|yes|yep|sure|cool)\b|\bnext\b|\bnow (let'?s|can you|please)|\balso\b|"
    r"谢谢|好的|很好|不错|可以了|没问题|完美|继续|下一步|接下来|然后|另外|再帮|现在|好，|好。|行，|行。)")
_ADMIT = re.compile(r"(?i)(i made a mistake|my mistake|i was wrong|sorry,? i|apologi[sz]e|我搞错|我弄错|抱歉|是我的错)")


def label_followup(text: str) -> Tuple[str, str]:
    """('wrong' | 'right' | 'unknown', why). Rules only; the caller may ask a model for unknowns."""
    t = " ".join(str(text or "").split())
    if not t:
        return "unknown", "no follow-up yet"
    w, r = _WRONG.search(t), _RIGHT.search(t)
    if w and not (r and r.start() < w.start() and len(t) > 40):
        return "wrong", "you pushed back"
    if r:
        return "right", "you moved on"
    if len(t) >= 12 and "?" not in t and "？" not in t:
        return "right", "you moved on to something else"
    return "unknown", "unclear from your reply"


# -------------------------------------------------------------------- model ---------
@dataclass
class Stage:
    title: str
    status: str = "done"          # done | working | fixing | needs_you | todo | skipped
    reason: str = ""
    events: List[Event] = field(default_factory=list)
    failures: int = 0
    fixed: bool = False

    def to_dict(self, with_events: bool = True) -> dict:
        d = {"title": self.title, "status": self.status, "reason": self.reason,
             "n": len(self.events), "failures": self.failures}
        if with_events:
            d["events"] = [{"summary": e.summary, "kind": e.kind, "ts": e.ts, "is_error": e.is_error,
                            "risk": e.risk} for e in self.events[-12:]]
        return d


@dataclass
class Job:
    id: str
    session: str
    agent: str
    project: str
    goal: str
    prompt: str
    started: float
    last: float
    events: List[Event]
    followup: Optional[Event] = None
    interrupted: bool = False
    ended: bool = False
    stages: List[Stage] = field(default_factory=list)
    verdict: str = "on_track"     # on_track | fixing | needs_you | done_good | done_check | stopped
    reason: str = ""
    focus: int = -1               # index of the stage the reason is about
    risk: float = 0.0
    question: str = ""            # the one thing we ask you, in plain words
    label: str = "unknown"        # implicit label from your next message
    label_why: str = ""
    evidence: str = ""
    model: str = ""
    headless: bool = False        # started by a script (claude -p / SDK), no person at the keyboard
    stepped_in: bool = False      # you interrupted it or wrote while it was still working
    asked: str = ""               # the agent's question to you, if it stopped to ask (open)
    answered: List[str] = field(default_factory=list)   # questions it asked that you answered

    @property
    def trust(self) -> float:
        return 1.0 - self.risk


# ----------------------------------------------------------------- building ---------
def split_jobs(events: Sequence[Event], now: float) -> List[Job]:
    """One session's events (sorted) -> jobs, split at each request you typed."""
    jobs: List[Job] = []
    cur: Optional[Job] = None
    for e in events:
        if e.kind == "prompt":
            if cur is not None:
                # Wrote while it was still working (its last step was not a hand-back)?
                last = next((x for x in reversed(cur.events) if x.kind not in ("plan",)), None)
                if last is not None and last.kind in WORK_KINDS and e.ts - last.ts < RUNNING_SEC:
                    cur.stepped_in = True
                cur.followup, cur.ended = e, True
            jid = hashlib.sha1(f"{e.agent}|{e.session}|{round(e.ts, 3)}|{e.summary[:60]}".encode()).hexdigest()[:16]
            cur = Job(id=jid, session=e.session, agent=e.agent, project=e.project, headless=bool(e.meta.get("headless")),
                      goal=shorten_goal(e.detail or e.summary), prompt=e.summary,
                      started=e.ts, last=e.ts, events=[])
            jobs.append(cur)
            continue
        if cur is None:   # work whose request is older than what we read
            key = hashlib.sha1(f"{e.session}|pre".encode()).hexdigest()[:16]
            cur = Job(id=key, session=e.session, agent=e.agent, project=e.project,
                      goal="Earlier request (start not in view)", prompt="", started=e.ts,
                      last=e.ts, events=[])
            jobs.append(cur)
        cur.events.append(e)
        cur.last = max(cur.last, e.ts)
        if e.kind == "interrupt":
            cur.interrupted = cur.ended = cur.stepped_in = True
        if e.kind == "turn_end":
            cur.ended = True
    if cur is not None and not cur.ended:
        tail = [e for e in cur.events if e.kind != "plan"]
        if tail and tail[-1].kind == "message" and now - cur.last > RUNNING_SEC:
            cur.ended = True
        elif now - cur.last > 30 * 60:
            cur.ended = True
    return jobs


def _final_text(job: Job) -> str:
    """How the agent's last turn in this job ended (its final message, end included)."""
    for e in reversed(job.events):
        if e.kind == "turn_end" and e.meta.get("tail"):
            return e.meta["tail"]
        if e.kind == "message":
            return e.meta.get("tail") or e.detail or e.summary
        if e.kind in WORK_KINDS:
            return ""
    return ""


def job_question(job: Job) -> str:
    """The question the agent left you with when it handed back, or ''."""
    if job.interrupted:
        return ""
    last = next((e for e in reversed(job.events) if e.kind not in ("plan", "turn_end")), None)
    if last is not None and last.kind == "ask" and not last.result:
        return clip(last.summary, 140)
    return asked_question(_final_text(job))


def merge_answers(jobs: List[Job]) -> List[Job]:
    """When the agent asked you something and you replied, your reply is an answer, not
    feedback: fold the next request into the same job. The job is then labelled by how it
    ends after you answered."""
    out: List[Job] = []
    for job in jobs:
        prev = out[-1] if out else None
        if prev is not None and prev.followup is not None and prev.asked:
            prev.answered.append(prev.asked)
            ans = prev.followup
            prev.events.append(Event(agent=ans.agent, session=ans.session, project=ans.project, step=ans.step,
                                     kind="other", summary="You answered: " + ans.summary, ts=ans.ts,
                                     tool="answer", meta={"answer": True}))
            prev.events.extend(job.events)
            prev.last, prev.ended, prev.interrupted = job.last, job.ended, job.interrupted
            prev.followup = job.followup
            prev.asked = job_question(prev) if prev.ended else ""
            continue
        job.asked = job_question(job) if job.ended else ""
        out.append(job)
    return out


def _phase(e: Event) -> str:
    if e.kind in ("read", "web") or (e.kind == "other" and e.summary.startswith("Delegate")):
        return "look"
    if e.kind == "edit":
        return "change"
    if e.kind == "command":
        if re.search(r"(?i)\bgit\s+push\b|\b(npm|pnpm|yarn)\s+publish\b|\bdeploy\b", e.summary):
            return "run:publish"
        if re.search(r"(?i)\bgit\s+(commit|add|tag)\b", e.summary):
            return "run:save"
        if _TEST_CMD.search(e.summary):
            return "run:test"
        return "run"
    return "other"


def _title(phase: str, evs: List[Event]) -> str:
    if phase == "look":
        return "Looked into it"
    if phase == "change":
        files = {e.summary.split(" ", 1)[-1] for e in evs if e.kind == "edit"}
        return f"Changed {len(files)} file{'s' if len(files) != 1 else ''}"  # "Changing files" while running
    if phase == "run:publish":
        return "Published it"
    if phase == "run:save":
        return "Saved a version"
    if phase == "run:test":
        return "Ran the tests"
    if phase == "run":
        cmds = " ".join(e.summary for e in evs)
        if re.search(r"(?i)\b(build|compile|snakemake|make)\b", cmds):
            return "Built it"
        return "Ran the code"
    if phase == "fix":
        return "Fixed a failure"
    if phase == "report":
        return "Reported back"
    return "Other work"


_NOW = {"Looked into it": "Looking into it", "Ran the tests": "Running the tests", "Ran the code": "Running the code",
        "Built it": "Building it", "Published it": "Publishing it", "Saved a version": "Saving a version",
        "Reported back": "Writing up"}


def _heuristic_stages(work: List[Event]) -> List[Stage]:
    stages: List[Tuple[str, List[Event], int, bool]] = []  # phase, events, failures, resolved
    fixing = False
    for e in work:
        if e.kind not in WORK_KINDS or e.tool == "answer":
            continue
        ph = _phase(e)
        if fixing:
            ph = "fix"
            if e.kind == "command" and not e.is_error:
                ph_events = stages[-1][1]
                ph_events.append(e)
                stages[-1] = ("fix", ph_events, stages[-1][2], True)
                fixing = False
                continue
        if e.kind == "command" and e.is_error:
            if stages and stages[-1][0] == "fix":
                stages[-1][1].append(e)
                stages[-1] = ("fix", stages[-1][1], stages[-1][2] + 1, False)
            else:
                if not stages or stages[-1][0] != ph:
                    stages.append((ph, [], 0, True))
                stages[-1][1].append(e)
                stages.append(("fix", [], 1, False))
            fixing = True
            continue
        if stages and stages[-1][0] == ph:
            stages[-1][1].append(e)
        else:
            stages.append((ph, [e], 0, True))
    stages = [s for s in stages if s[1] or s[0] == "fix"]
    out = []
    for ph, evs, fails, resolved in stages:
        st = Stage(title=_title(ph, evs), events=evs, failures=fails, fixed=(ph == "fix" and resolved))
        if ph == "fix" and not resolved:
            st.title = "Fixing a failure"
        out.append(st)
    if len(out) > 6:      # keep the start and the end; fold the middle
        mid = out[2:-3]
        fold = Stage(title=f"{len(mid)} more steps", events=[e for s in mid for e in s.events],
                     failures=sum(s.failures for s in mid), fixed=all(s.fixed or not s.failures for s in mid))
        out = out[:2] + [fold] + out[-3:]
    return out


def _plan_stages(job: Job) -> Optional[List[Stage]]:
    plans = [e for e in job.events if e.kind == "plan" and e.meta.get("items")]
    if not plans:
        return None
    items = plans[-1].meta["items"][:7]
    stages = [Stage(title=clip(i["text"], 70) or "Step", status=i["status"]) for i in items]
    # Each tool step belongs to whatever item was in progress at the time.
    owner = None
    for e in job.events:
        if e.kind == "plan":
            cur = e.meta.get("items") or []
            idx = next((k for k, i in enumerate(cur) if i["status"] == "in_progress"), None)
            if idx is not None and idx < len(stages):
                owner = idx
            continue
        if e.kind in WORK_KINDS and owner is not None:
            stages[owner].events.append(e)
    for s in stages:
        errs = [e for e in s.events if e.kind == "command" and e.is_error]
        s.failures = len(errs)
        if errs:
            after = s.events[s.events.index(errs[-1]) + 1:]
            s.fixed = any(e.kind == "command" and not e.is_error for e in after)
    return stages


def _assess(job: Job, unsure: Optional[Event]) -> None:
    """Set each stage's status and reason, then the job's verdict."""
    running = not job.ended
    for k, s in enumerate(job.stages):
        last = k == len(job.stages) - 1
        risky = [e for e in s.events if e.risk >= HARD_STOP]
        if s.status in ("pending", "todo"):
            s.status = "todo" if running else "skipped"
            s.reason = "Not started yet" if running else "Not done"
            continue
        if s.status == "completed":
            s.status = "done"
        if s.status == "in_progress":
            s.status = "working" if running else "done"
        if risky:
            s.status, s.reason = "needs_you", plain_risk(risky[-1].reasons)
            continue
        if s.failures and not s.fixed:
            same = s.failures >= 3
            if same or not running:
                s.status = "needs_you"
                s.reason = (f"Failed {s.failures} times and is still failing" if same else
                            "Something failed and was not fixed before it stopped")
            else:
                s.status = "fixing"
                s.reason = ("A check failed; the agent is fixing it" if s.failures == 1 else
                            f"Failed {s.failures} times; the agent is still fixing it")
            continue
        if s.failures and s.fixed:
            s.status = "done"
            s.reason = "Failed at first, then fixed" if s.failures == 1 else f"Failed {s.failures} times, then fixed"
            continue
        if s.status not in ("done", "working"):
            s.status = "working" if (running and last) else "done"
        if running and last and s.status == "done" and not job.stages[-1].title.startswith("Report"):
            s.status = "working"
        if s.status == "working":
            s.title = "Changing files" if s.title.startswith("Changed ") else _NOW.get(s.title, s.title)
        if not s.reason:
            s.reason = "In progress" if s.status == "working" else "Finished"

    needs = [k for k, s in enumerate(job.stages) if s.status == "needs_you"]
    fixing = [k for k, s in enumerate(job.stages) if s.status == "fixing"]
    if job.interrupted:
        job.verdict, job.reason = "stopped", "You stopped it"
    elif job.asked and job.followup is None:
        job.verdict = "asked"
        job.reason = "It asked you: “" + job.asked + "”"
        job.question = job.asked
    elif needs:
        job.verdict, job.focus = "needs_you", needs[0]
        job.reason = job.stages[needs[0]].reason
        risky = any(e.risk >= HARD_STOP for e in job.stages[needs[0]].events)
        job.question = ("It already did this. OK?" if risky else
                        "It could not get past this on its own. Is the result still OK?")
    elif unsure is not None:
        job.verdict = "needs_you" if running else "done_check"
        job.reason = "The agent says it is not sure: “" + clip(unsure.summary, 70) + "”"
        job.question = "Is the result right?"
    elif fixing:
        job.verdict, job.focus = "fixing", fixing[0]
        job.reason = job.stages[fixing[0]].reason
    elif running:
        job.verdict = "on_track"
        k = next((i for i, s in enumerate(job.stages) if s.status == "working"), None)
        n = len(job.stages)
        job.reason = (f"Step {k + 1} of {n}, nothing has gone wrong so far" if k is not None and n > 1
                      else "Nothing has gone wrong so far")
    else:
        job.verdict, job.reason = "done_good", "Finished; nothing went wrong along the way"


def job_risk(job: Job, unsure: bool) -> float:
    """Score for the gate (higher = more likely to need you). Only ranks; labels set the promise."""
    work = [e for e in job.events if e.kind in WORK_KINDS]
    # Failed steps are judged through the stage (fixed or not), not by their own score.
    p = 1.0 - max([e.risk for e in work if not e.is_error] + [0.05])
    for s in job.stages:
        if s.failures and not s.fixed:
            p *= 0.6
        elif s.failures:
            p *= 0.9 ** min(3, s.failures)
    if unsure:
        p *= 0.55
    if job.interrupted:
        p *= 0.3
    p *= 0.995 ** min(40, len([e for e in work if e.kind == "edit"]))
    return round(1.0 - p, 4)


def build_jobs(events: Sequence[Event], now: float,
               model_label: Optional[Callable[[str, str], Optional[str]]] = None) -> List[Job]:
    """All jobs of one session. `events` must be that session's events in time order."""
    jobs = merge_answers(split_jobs(events, now))
    for j, job in enumerate(jobs):
        job.model = next((e.meta.get("model") for e in reversed(job.events) if e.meta.get("model")), "")
        work = [e for e in job.events if e.kind in WORK_KINDS]
        job.stages = _plan_stages(job) or _heuristic_stages(work)
        msgs = [e for e in job.events if e.kind == "message"]
        if job.ended and msgs and not _plan_stages(job):
            job.stages.append(Stage(title="Reported back", events=[msgs[-1]]))
        if not job.stages:
            job.stages = [Stage(title="Thinking it through", status="working" if not job.ended else "done",
                                events=msgs[-1:])]
        unsure = next((e for e in reversed(msgs) if _UNSURE_TEXT.search(e.detail or e.summary)), None)
        _assess(job, unsure)
        job.risk = job_risk(job, unsure is not None)
        # implicit label (never from a turn that ended with a question: that reply was an answer)
        if job.asked and job.followup is None:
            pass
        elif job.interrupted:
            job.label, job.label_why, job.evidence = "wrong", "you stopped it", ""
        elif job.followup is not None:
            text = job.followup.detail or job.followup.summary
            job.label, job.label_why = label_followup(text)
            job.evidence = clip(redact(text), 80)
            if job.label == "unknown" and model_label is not None:
                got = model_label(job.goal, text)
                if got in ("right", "wrong"):
                    job.label, job.label_why = got, "the local model read your reply"
        if job.label == "wrong" and job.ended and not job.interrupted:
            job.verdict = "redo"
            job.reason = ("You said it was not right: “" + job.evidence + "”") if job.evidence else "You said it was not right"
        nxt = jobs[j + 1] if j + 1 < len(jobs) else None
        if nxt is not None and job.label != "wrong":
            adm = next((e for e in nxt.events if e.kind == "message" and _ADMIT.search(e.detail or e.summary)), None)
            if adm is not None:
                job.label, job.label_why, job.evidence = "wrong", "the agent later said it made a mistake", clip(adm.summary, 80)
    # A bare "thanks" that the agent only answered in words is feedback, not a job.
    return [job for job in jobs if not (job.ended and not job.asked and len(job.prompt) <= 24
            and len(_ACK.sub("", job.prompt).strip(" ,，.。!！?？")) < 4
            and not any(e.kind in WORK_KINDS for e in job.events))]


def job_dict(job: Job, decision: str, clicked: Optional[bool], seen: bool) -> dict:
    return {
        "id": job.id, "session": job.session, "agent": job.agent, "project": job.project,
        "goal": job.goal, "prompt": job.prompt, "started": job.started, "last": job.last,
        "running": not job.ended, "verdict": job.verdict, "reason": job.reason, "focus": job.focus,
        "decision": decision, "risk": job.risk, "question": job.question or "Is the result right?",
        "stages": [s.to_dict() for s in job.stages],
        "label": ("right" if clicked else "wrong") if clicked is not None else job.label,
        "label_source": "clicked" if clicked is not None else ("implicit" if job.label != "unknown" else None),
        "label_why": "you clicked" if clicked is not None else job.label_why,
        "evidence": job.evidence, "seen": seen, "asked": job.asked, "answered": job.answered[-3:],
        "model": job.model, "task": job_task(job),
    }


# ------------------------------------------------------------- job features ---------
# The fixed kinds of work. A local judge (rejudge.py) classifies each request into one of
# these; without it, keyword rules below give a rougher answer (first match wins).
TASKS = ("code", "website", "data", "writing", "video", "infra", "research", "admin", "other")
TASK_WORDS = {"code": "code & apps", "website": "websites", "data": "data & figures",
              "writing": "writing & papers", "video": "video & media", "infra": "servers & infra",
              "research": "research & reading", "admin": "admin & email", "other": "other",
              "paper": "writing & papers"}
_TASKS = [
    ("infra", r"(?i)\b(deploy|server|docker|ssh|pod|gpu|install|aws|s3|cron|nginx|dns|ci\b|kubernetes|vpn|"
              r"tailscale|runpod|cluster)|部署|服务器|安装|运维|集群|域名"),
    ("video", r"(?i)\b(video|audio|voice|tts|ffmpeg|render|blender|youtube|bilibili|thumbnail|cover|shorts?|"
              r"subtitles?|music|animation|mp4)|视频|音频|配音|字幕|封面|渲染|画面|成片|短片|镜头|小红书|B站|动画"),
    ("website", r"(?i)\b(website|web ?page|landing|html|css|frontend|front-end|ui\b|ux\b|page|site|react|"
                r"next\.js|tailwind)|页面|网站|前端|网页|界面|首页"),
    ("admin", r"(?i)\b(email|gmail|calendar|invite|meeting|schedule|invoice|reimburse|form|account|password)|"
              r"邮件|日历|会议|报销|发票|账号|表格填写|预约"),
    ("writing", r"(?i)\b(paper|latex|manuscript|abstract|rebuttal|slides?|deck|ppt|essay|draft|letter|"
                r"write|wording|translate|proofread|cv\b|post|tweet|reply|message)|论文|文稿|稿|写|翻译|文案|"
                r"课件|讲稿|标题|简介|回复|微信|消息|文章|帖|措辞|润色|摘要"),
    ("data", r"(?i)\b(data|csv|plot|figure|chart|analysis|regression|statistic|dataset|sql|table|"
             r"experiment|benchmark|model fit|notebook)|数据|画图|图表|分析|统计|实验|表格|回归"),
    ("research", r"(?i)\b(research|search|look up|survey|literature|compare|explain|why|what is|read)|调研|查一下|"
                 r"搜|对比|比较|为什么|是什么|解释|理解|看看|了解"),
    ("code", r"(?i)\b(code|bug|fix|test|function|refactor|implement|script|python|api|endpoint|error|"
             r"compile|build|commit|repo|class|module)|代码|修复|测试|函数|实现|脚本|报错|接口|重构"),
]
# Kinds of work set by the local judge for past jobs (job id -> kind); loaded by the console.
TASK_OVERRIDES: Dict[str, str] = {}


def task_type(goal: str) -> str:
    """Rough kind of work from the request text, by keyword rules (first match wins)."""
    for name, pat in _TASKS:
        if re.search(pat, goal or ""):
            return name
    return "other"


def job_task(job: "Job") -> str:
    return TASK_OVERRIDES.get(job.id) or task_type(job.goal)


def job_features(job: Job) -> dict:
    """What the learner sees about a finished job: no text, only counts and categories."""
    work = [e for e in job.events if e.kind in WORK_KINDS and e.tool != "answer"]
    files = {e.summary.split(" ", 1)[-1] for e in work if e.kind == "edit"}
    fails = [e for e in work if e.kind == "command" and e.is_error]
    return {
        "agent": job.agent, "model": job.model or "", "project": job.project or "",
        "task": job_task(job),
        "stages": len(job.stages), "files": len(files), "commands": sum(1 for e in work if e.kind == "command"),
        "failures": len(fails), "unfixed": sum(1 for s in job.stages if s.failures and not s.fixed),
        "risky": int(any(e.risk >= HARD_STOP for e in work)),
        "unsure": int(job.verdict in ("needs_you", "done_check") and "not sure" in job.reason),
        "answers": len(job.answered),
        "asked": int(bool(job.answered) or bool(job.asked)),
        "stepped": int(job.stepped_in or job.interrupted),
        "minutes": round(max(0.0, job.last - job.started) / 60.0, 2),
        "heuristic": job.risk,
    }
