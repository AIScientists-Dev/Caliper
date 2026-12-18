"""Code executor with a confined working directory.

Safety model — **read anywhere, write only in the workspace**:
the agent may READ any path it has OS permission to, but every WRITE, temp file, and
output is confined to one workspace directory the user chooses. Two layers:

  1. Workspace confinement (portable): each step runs in a fresh subdir under the
     workspace, with TMPDIR redirected there, plus a static guard that BLOCKS
     catastrophic or read-only-input-violating operations before they run.
  2. OS sandbox (Linux, auto when available): if `bwrap` (bubblewrap) is present, the
     step runs with the whole filesystem mounted READ-ONLY except the workspace and
     /tmp — so writing outside the workspace is impossible at the OS level.

Configure the workspace via `caliper init`, the CALIPER_WORKSPACE env var, or
Executor(workspace=...). If unset, it defaults to ./caliper_workspace.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Iterable, List, Optional

from ..config import DEFAULT_TIMEOUT_SEC, get_workspace


class WorkspacePolicyError(RuntimeError):
    pass


@dataclass
class ExecResult:
    ok: bool
    stdout: str
    stderr: str
    returncode: int
    blocked: bool = False


# Operations refused outright, anywhere in a step's code.
_CATASTROPHIC = [
    (re.compile(r"\brm\s+-\w*[rf]\w*\b"), "recursive/forced rm"),
    (re.compile(r"\bshutil\.rmtree\b"), "shutil.rmtree"),
    (re.compile(r"\b(mkfs|fdisk|parted)\b"), "disk-formatting command"),
    (re.compile(r"\bdd\b[^\n]*\bof=/"), "dd writing to an absolute path/device"),
    (re.compile(r"\bsudo\b"), "sudo / privilege escalation"),
    (re.compile(r":\s*\(\)\s*\{\s*:\s*\|\s*:"), "fork bomb"),
    (re.compile(r"\bchmod\s+-R\b|\bchown\s+-R\b"), "recursive chmod/chown"),
    (re.compile(r">\s*/dev/(sd|nvme|disk)"), "write to a raw disk device"),
]

# Idioms that write to / delete / move a path. Whole words only: a plain substring test on
# "rm " blocked ordinary code such as `norm = ...` or `transform (...)`.
_WRITE_VERBS = re.compile(r"(?<![\w.])(rm|rmdir|mv|truncate|rsync)\b|"
                          r"\b(shutil\.move|shutil\.rmtree|os\.remove|os\.unlink|os\.rename)\b")


def check_code(code: str, workspace: str, readonly_paths: Iterable[str]) -> List[str]:
    """Return policy violations for a step's code; empty list means allowed.

    Conservative by design: a false block is recoverable (the agent retries), a missed
    destructive op is not. This is the portable policy layer; `bwrap` is the hard layer.
    """
    violations: List[str] = []
    for pat, msg in _CATASTROPHIC:
        if pat.search(code):
            violations.append(msg)
    for ro in readonly_paths:
        if ro and ro in code:
            if _WRITE_VERBS.search(code) or re.search(r">>?\s*" + re.escape(ro), code):
                violations.append(f"write/delete touching read-only input: {ro}")
    # Writing to an absolute path outside the workspace (e.g. open('/data/x','w')).
    ws = workspace.rstrip("/")
    for m in re.finditer(r"""open\(\s*['"](/[^'"]+)['"]\s*,\s*['"]([^'"]+)['"]""", code):
        path, mode = m.group(1), m.group(2)
        if any(ch in mode for ch in "wax+") and not (path == ws or path.startswith(ws + "/")):
            violations.append(f"write to a path outside the workspace: {path}")
    return sorted(set(violations))


class Executor:
    def __init__(self, workspace: Optional[str] = None,
                 readonly_inputs: Optional[List[str]] = None,
                 confine: str = "auto", timeout: int = DEFAULT_TIMEOUT_SEC,
                 python: Optional[str] = None, pack: Optional[str] = None):
        ws = workspace or get_workspace()
        self.workspace = (os.path.abspath(os.path.expanduser(ws)) if ws
                          else os.path.join(os.getcwd(), "caliper_workspace"))
        self.workspace_explicit = bool(ws)
        self.readonly_inputs = [os.path.abspath(os.path.expanduser(p)) for p in (readonly_inputs or [])]
        self.confine = confine
        self.timeout = timeout
        self._python = python
        self.pack = pack   # analysis-agent pack name; picks which installed env runs steps
        self.shared_dir: Optional[str] = None   # set by begin(): steps of one task share a folder

    @property
    def python(self) -> str:
        """Interpreter for steps: explicit, else the installed env serving this pack (it has
        the libraries the steps need), else the one running Caliper."""
        if self._python:
            return self._python
        from ..packs.install import installed_python
        return installed_python(self.pack) or sys.executable

    @python.setter
    def python(self, value: str) -> None:
        self._python = value

    def _use_bwrap(self) -> bool:
        if self.confine in ("none", "guard"):
            return False
        if self.confine == "bwrap":
            return True
        return (sys.platform.startswith("linux") and shutil.which("bwrap") is not None)

    def begin(self) -> str:
        """Start one task: its steps then run in the same folder, so step 2 can read what
        step 1 wrote. Without begin() every step gets a fresh folder."""
        runs = os.path.join(self.workspace, ".caliper_runs")
        os.makedirs(runs, exist_ok=True)
        self.shared_dir = tempfile.mkdtemp(prefix="run_", dir=runs)
        return self.shared_dir

    def run(self, code: str, inputs: Optional[List[dict]] = None, on_output=None) -> ExecResult:
        os.makedirs(self.workspace, exist_ok=True)

        readonly = set(self.readonly_inputs)
        for f in (inputs or []):
            if f.get("path"):
                readonly.add(os.path.abspath(os.path.expanduser(f["path"])))

        violations = check_code(code, self.workspace, readonly)
        if violations:
            return ExecResult(False, "", "BLOCKED by workspace policy: " + "; ".join(violations),
                              -3, blocked=True)

        runs = os.path.join(self.workspace, ".caliper_runs")
        os.makedirs(runs, exist_ok=True)
        rundir = self.shared_dir or tempfile.mkdtemp(prefix="run_", dir=runs)
        script = tempfile.NamedTemporaryFile("w", prefix="step_", suffix=".py", dir=rundir,
                                             delete=False).name
        with open(script, "w") as fh:
            fh.write(code)

        env = dict(os.environ)
        env["CALIPER_INPUTS"] = json.dumps(inputs or [])
        env["TMPDIR"] = rundir
        env["CALIPER_WORKSPACE"] = self.workspace
        from ..packs.install import HELPERS_DIR, installed_bin_dirs   # tools from `caliper pack install`
        env["PATH"] = os.pathsep.join(installed_bin_dirs() + [env.get("PATH", "")])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (HELPERS_DIR, env.get("PYTHONPATH", "")) if p)

        if self._use_bwrap():
            cmd = ["bwrap", "--die-with-parent", "--unshare-pid",
                   "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                   "--tmpfs", "/tmp", "--bind", self.workspace, self.workspace,
                   self.python, script]
        else:
            cmd = [self.python, script]

        try:
            proc = subprocess.run(cmd, cwd=rundir, env=env, capture_output=True,
                                  text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            return ExecResult(False, e.stdout or "", f"timeout after {self.timeout}s", -1)
        if on_output and proc.stdout:
            on_output(proc.stdout)
        return ExecResult(proc.returncode == 0, proc.stdout, proc.stderr, proc.returncode)

    def provision(self, install_cmd: str, on_output=None) -> ExecResult:
        """Run a vetted install command (from the pack allow-list) in the workspace."""
        os.makedirs(self.workspace, exist_ok=True)
        try:
            proc = subprocess.run(install_cmd, shell=True, cwd=self.workspace,
                                  env=dict(os.environ), capture_output=True, text=True,
                                  timeout=self.timeout)
        except subprocess.TimeoutExpired as e:
            return ExecResult(False, e.stdout or "", "timeout", -1)
        if on_output and proc.stdout:
            on_output(proc.stdout)
        return ExecResult(proc.returncode == 0, proc.stdout, proc.stderr, proc.returncode)
