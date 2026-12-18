"""The rnaseq helper module the agent imports, and how steps find it."""
import json
import os

import pytest

from caliper.core.executor import Executor
from caliper.packs.install import HELPERS_DIR


def test_steps_can_import_helpers(tmp_path):
    ex = Executor(workspace=str(tmp_path), confine="none")
    r = ex.run("import caliper_rnaseq, json; print('CALIPER_RESULT:' + json.dumps("
               "{'ok': hasattr(caliper_rnaseq, 'deseq2')}))")
    if not r.ok and "No module named 'numpy'" in r.stderr + r.stdout:
        pytest.skip("numpy not in this interpreter")
    assert r.ok, r.stderr
    assert json.loads(r.stdout.split("CALIPER_RESULT:")[1])["ok"]


def test_volcano_and_heatmap(tmp_path):
    np = pytest.importorskip("numpy")
    pd = pytest.importorskip("pandas")
    pytest.importorskip("matplotlib")
    import sys
    sys.path.insert(0, HELPERS_DIR)
    import caliper_rnaseq as cr
    rng = np.random.default_rng(0)
    genes = [f"g{i}" for i in range(300)]
    res = pd.DataFrame({"log2FoldChange": rng.normal(0, 1.5, 300),
                        "padj": rng.uniform(1e-12, 1, 300)}, index=genes)
    counts = pd.DataFrame(rng.poisson(100, (300, 4)), index=genes, columns=["a", "b", "c", "d"])
    samples = pd.DataFrame({"cond": ["x", "y", "x", "y"]}, index=counts.columns)
    sym = tmp_path / "sym.csv"
    sym.write_text("gene_id,symbol\ng1,ONE\ng2,\n")
    assert cr.symbols(str(sym)) == {"g1": "ONE"}
    v = cr.volcano(res, str(tmp_path / "v.png"), gene_names=str(sym))
    h = cr.heatmap(counts, genes[:20], str(tmp_path / "h.png"), samples=samples, group="cond")
    # sample ids in a column (CSV read without index_col) still line up
    cr.heatmap(counts, genes[:20], str(tmp_path / "h2.png"), samples=samples.reset_index(), group="cond")
    with pytest.raises(ValueError):
        cr.heatmap(counts, genes[:20], str(tmp_path / "h3.png"), samples=samples, group="nope")
    assert os.path.getsize(v) > 10_000 and os.path.getsize(h) > 10_000


def _fake_env(root, name):
    os.makedirs(os.path.join(root, name, "conda-meta"))
    os.makedirs(os.path.join(root, name, "bin"))
    exe = os.path.join(root, name, "bin", "python")
    open(exe, "w").close()
    return exe


def test_steps_run_in_the_env_of_their_own_pack(tmp_path, monkeypatch):
    from caliper import CaliperAgent, MockLLM, load_pack
    monkeypatch.setenv("CALIPER_PACKS_DIR", str(tmp_path))
    rna = _fake_env(str(tmp_path), "rnaseq")
    bio = _fake_env(str(tmp_path), "biostats")
    assert Executor(pack="bio").python == rna
    assert Executor(pack="biostats").python == bio
    a = CaliperAgent(load_pack("biostats"), MockLLM(), executor=Executor(workspace=str(tmp_path / "w")))
    assert a.executor.python == bio
    assert "biostats pack is installed" in a.environment and "rnaseq" not in a.environment
    a = CaliperAgent(load_pack("bio"), MockLLM(), executor=Executor(workspace=str(tmp_path / "w")))
    assert a.executor.python == rna
    assert "rnaseq pack is installed" in a.environment and "biostats" not in a.environment
    assert Executor(python="/x/python", pack="bio").python == "/x/python"


def test_steps_of_one_task_share_a_folder(tmp_path):
    ex = Executor(workspace=str(tmp_path), confine="none")
    ex.begin()
    assert ex.run("open('a.txt', 'w').write('hi')").ok
    r = ex.run("print(open('a.txt').read())")
    assert r.ok and r.stdout.strip() == "hi"
    ex.begin()   # a new task starts clean
    assert not ex.run("open('a.txt')").ok


def test_sample_table_found_by_column():
    pd = pytest.importorskip("pandas")
    import sys
    sys.path.insert(0, HELPERS_DIR)
    import caliper_rnaseq as cr
    counts = pd.DataFrame({"S1": [1], "S2": [2]})
    samples = pd.DataFrame({"Unnamed: 0": ["S1", "S2"], "dex": ["trt", "untrt"]})
    m = cr._match_samples(samples, counts)
    assert list(m.index) == ["S1", "S2"] and list(m.columns) == ["dex"]
    with pytest.raises(ValueError):
        cr._match_samples(pd.DataFrame({"x": ["A", "B"]}), counts)


def test_crashed_last_step_gets_one_repair():
    from caliper import CaliperAgent, MockLLM, load_pack
    from caliper.core.executor import ExecResult

    class Ex:
        calls = 0

        def run(self, code, inputs=None, on_output=None):
            Ex.calls += 1
            if Ex.calls == 1:   # partial result printed, then a crash
                return ExecResult(False, 'CALIPER_RESULT:{"partial": 1}', "NameError: DEX", 1)
            return ExecResult(True, 'CALIPER_RESULT:{"n_de": 5}', "", 0)

    class Prov:
        def record(self, *a, **k):
            return None

    a = CaliperAgent(load_pack("bio"), MockLLM(), executor=Ex(), provenance=Prov(), self_provision=False)
    r = a.run("find DE genes", [])
    assert Ex.calls == 2 and r.answer == {"n_de": 5}


def test_relative_figure_paths_become_absolute(tmp_path):
    from caliper import CaliperAgent, MockLLM, load_pack

    class LLM(MockLLM):
        def complete(self, prompt, system=None):
            if "RESPOND_WITH: plan_json" in prompt:
                code = "import json; print('CALIPER_RESULT:' + json.dumps({'figures': ['out/v.png']}))"
                return json.dumps({"summary": "s", "steps": [{"tool": "t", "rationale": "r", "code": code}]})
            return super().complete(prompt, system)

    class Prov:
        def record(self, *a, **k):
            return None

    ex = Executor(workspace=str(tmp_path), confine="none")
    r = CaliperAgent(load_pack("bio"), LLM(), executor=ex, provenance=Prov()).run("x", [])
    assert r.answer["figures"] == [os.path.join(ex.shared_dir, "out/v.png")]


def test_saved_but_unlisted_figures_are_shown(tmp_path):
    from caliper import CaliperAgent, MockLLM, load_pack

    class LLM(MockLLM):
        def complete(self, prompt, system=None):
            if "RESPOND_WITH: plan_json" in prompt:
                code = "open('volcano.png', 'wb').write(b'x'); print('CALIPER_RESULT:{}')"
                return json.dumps({"summary": "s", "steps": [{"tool": "t", "rationale": "r", "code": code}]})
            return super().complete(prompt, system)

    class Prov:
        def record(self, *a, **k):
            return None

    ex = Executor(workspace=str(tmp_path), confine="none")
    r = CaliperAgent(load_pack("bio"), LLM(), executor=ex, provenance=Prov()).run("x", [])
    assert r.answer["figures"] == [os.path.join(ex.shared_dir, "volcano.png")]
