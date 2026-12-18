"""`caliper pack ...`: the env manager is mocked; nothing is downloaded."""
import os
import types

import pytest

from caliper.cli import main
from caliper.packs import install as pk


@pytest.fixture(autouse=True)
def packs_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CALIPER_PACKS_DIR", str(tmp_path / "packs"))
    return tmp_path / "packs"


def _args(name, yes=False, dry_run=False):
    return types.SimpleNamespace(name=name, yes=yes, dry_run=dry_run)


def _fake_install(name, tools):
    """What a successful micromamba create leaves behind: conda-meta/ and bin/ with tools."""
    p = pk.prefix(name)
    os.makedirs(os.path.join(p, "conda-meta"))
    os.makedirs(os.path.join(p, "bin"))
    for t in tools:
        open(os.path.join(p, "bin", t), "w").close()


class FakeRun:
    def __init__(self, on_create=None):
        self.calls = []
        self.on_create = on_create

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if "create" in cmd and self.on_create:
            self.on_create()
        tool = os.path.basename(cmd[0])
        return types.SimpleNamespace(returncode=0, stdout=f"{tool} 1.2.3\n", stderr="")


def test_list_shows_ready_and_coming(capsys):
    main(["pack", "list"])
    out = capsys.readouterr().out
    assert "rnaseq" in out and "chipseq" in out
    assert "biostats" in out and "hardware" in out and out.count("[coming]") == 2


def test_recipes_parse():
    assert "bioconductor-deseq2" in pk.recipe_packages("rnaseq")
    assert "macs2" in pk.recipe_packages("chipseq")


def test_install_needs_yes(capsys):
    run = FakeRun()
    rc = pk.cmd_install(_args("rnaseq"), run=run, which=lambda m: "/opt/bin/micromamba" if m == "micromamba" else None)
    out = capsys.readouterr().out
    assert rc == 0 and run.calls == []
    assert "GB" in out and "--yes" in out and "salmon" in out


def test_dry_run_downloads_nothing(capsys):
    run = FakeRun()
    pk.cmd_install(_args("chipseq", yes=True, dry_run=True), run=run, which=lambda m: "/x/conda" if m == "conda" else None)
    assert run.calls == []
    assert "conda env create -p" in capsys.readouterr().out


def test_no_manager_prints_one_liner(capsys):
    rc = pk.cmd_install(_args("rnaseq", yes=True), run=FakeRun(), which=lambda m: None)
    out = capsys.readouterr().out
    assert rc == 1 and "micro.mamba.pm/install.sh" in out


def test_manager_preference_and_commands():
    which = lambda m: f"/bin/{m}" if m in ("mamba", "conda") else None
    assert pk.find_manager(which) == ("mamba", "/bin/mamba")
    cmd = pk.install_command("micromamba", "/bin/micromamba", "rnaseq")
    assert cmd[:4] == ["/bin/micromamba", "create", "-y", "-p"]
    assert cmd[4] == pk.prefix("rnaseq") and cmd[-1].endswith("rnaseq.yml")


def test_install_then_doctor(capsys):
    tools = [c[0] for c in pk.PACKS["rnaseq"]["checks"]]
    run = FakeRun(on_create=lambda: _fake_install("rnaseq", tools))
    rc = pk.cmd_install(_args("rnaseq", yes=True), run=run, which=lambda m: "/opt/micromamba" if m == "micromamba" else None)
    assert rc == 0
    assert run.calls[0][1] == "create"
    assert len(run.calls) == 1 + len(tools)
    assert f"{len(tools)} of {len(tools)} tools answer" in capsys.readouterr().out
    assert pk.installed_bin_dirs() == [os.path.join(pk.prefix("rnaseq"), "bin")]


def test_doctor_flags_missing_tool(capsys):
    tools = [c[0] for c in pk.PACKS["chipseq"]["checks"] if c[0] != "macs2"]
    _fake_install("chipseq", tools)
    rc = pk.cmd_doctor(_args("chipseq"), run=FakeRun())
    out = capsys.readouterr().out
    assert rc == 1 and "Not working: macs2" in out


def test_unknown_and_coming(capsys):
    assert pk.cmd_install(_args("biostats"), run=FakeRun(), which=lambda m: None) == 2
    assert "not ready yet" in capsys.readouterr().out


def test_executor_puts_pack_tools_on_path(tmp_path):
    _fake_install("rnaseq", [])
    from caliper.core.executor import Executor
    ex = Executor(workspace=str(tmp_path / "ws"), confine="none")
    r = ex.run("import os; print(os.environ['PATH'].split(os.pathsep)[0])")
    assert r.stdout.strip() == os.path.join(pk.prefix("rnaseq"), "bin")
