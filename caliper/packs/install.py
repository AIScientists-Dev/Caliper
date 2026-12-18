"""Domain packs as one-command installs: `caliper pack list | install <name> | doctor <name>`.

A pack is a conda recipe (caliper/packs/envs/<name>.yml) installed into its own env at
~/.caliper/packs/<name> with whichever of micromamba / mamba / conda is on PATH. No admin
rights, nothing touches the system Python or R. Caliper never downloads a package manager
itself; if none is found it prints the one-line command to get micromamba.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from typing import Dict, List, Optional

_ENVS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "envs")
HELPERS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "helpers")

# Each check is a command run from the pack's own bin/ directory. A tool passes when it
# runs and prints something (some, like bwa, print usage and exit non-zero instead of a version).
PACKS: Dict[str, dict] = {
    "rnaseq": {
        "title": "Bulk RNA-seq: QC, quantification, differential expression",
        "recipe": "rnaseq.yml",
        "serves": ["bio"],   # analysis-agent packs (caliper/packs/<name>/pack.yaml) using this env
        "download": "about 0.9 GB to download, about 5 GB on disk",   # measured 2026-12-17, linux-64, incl. package cache
        "checks": [
            ["prefetch", "--version"], ["fastqc", "--version"], ["fastp", "--version"],
            ["multiqc", "--version"], ["STAR", "--version"], ["hisat2", "--version"],
            ["salmon", "--version"], ["featureCounts", "-v"], ["samtools", "--version"],
            ["R", "--version"],
            ["Rscript", "-e", "suppressMessages({library(DESeq2);library(edgeR);library(limma)});"
                              "cat('DESeq2', as.character(packageVersion('DESeq2')))"],
            ["python", "-c", "import pandas, matplotlib; print('pandas', pandas.__version__, "
                             "'matplotlib', matplotlib.__version__)"],
        ],
        # Told to the analysis agent when this pack is installed.
        "environment": (
            "The rnaseq pack is installed: Python steps run in its env (numpy, pandas, scipy, "
            "matplotlib, gseapy), and salmon, STAR, hisat2, featureCounts, samtools, fastp, "
            "fastqc and Rscript (with DESeq2, edgeR, limma) are on PATH. For differential "
            "expression use the helper module: `import caliper_rnaseq as cr; "
            "res = cr.deseq2(counts_csv_or_df, samples_csv_or_df, design='~ batch + condition', "
            "contrast=['condition','treated','control'])` (real DESeq2 via Rscript; returns a "
            "pandas table indexed by gene, sorted by padj, columns baseMean, log2FoldChange, "
            "lfcSE, stat, pvalue, padj). Figures: `cr.volcano(res, 'volcano.png', title=...)` and "
            "`cr.heatmap(counts, genes, 'heatmap.png', samples=samples, group='condition')`; both "
            "return the PNG path. When a gene-symbol table is given, pass it as gene_names=<its path> "
            "to both (and use cr.symbols(path) for tables) so people read gene names, not Ensembl IDs. "
            "Give heatmap the sample table and the condition column so samples are grouped."
        ),
    },
    "chipseq": {
        "title": "ChIP-seq: alignment, peak calling, coverage tracks",
        "recipe": "chipseq.yml",
        "serves": ["bio"],
        "download": "about 0.8 GB to download, about 4.6 GB on disk",   # measured 2026-12-17, linux-64, incl. package cache
        "checks": [
            ["prefetch", "--version"], ["fastqc", "--version"], ["fastp", "--version"],
            ["multiqc", "--version"], ["bwa"], ["bowtie2", "--version"], ["samtools", "--version"],
            ["macs2", "--version"], ["bedtools", "--version"], ["bamCoverage", "--version"],
            ["bedGraphToBigWig"],
        ],
    },
    "biostats": {
        "title": "Biostatistics: survival, Cox, subgroups, Table 1, CONSORT",
        "recipe": "biostats.yml",
        "serves": ["biostats"],
        "download": "about 0.6 GB to download, about 3.4 GB on disk",   # measured 2026-12-17, linux-64, incl. package cache
        "checks": [
            ["python", "-c", "import lifelines, statsmodels, matplotlib; "
                             "print('lifelines', lifelines.__version__)"],
            ["R", "--version"],
            ["Rscript", "-e", "suppressMessages(library(survival));"
                              "cat('survival', as.character(packageVersion('survival')))"],
        ],
        "environment": (
            "The biostats pack is installed: lifelines, statsmodels and matplotlib are available "
            "and Rscript has the survival package. For trial analyses use `import caliper_biostats "
            "as cb` and print results with cb.emit(...): cb.km, cb.cox, cb.compare_arms, "
            "cb.subgroups, cb.table1, cb.consort, cb.trial_report (signatures in the pack list). "
            "Each returns a verdict saying whether a statistician should review it; keep it."
        ),
    },
}
COMING = {
    "hardware": "Lab hardware: instrument logs and run checks",
}
MICROMAMBA_HINT = ('No conda-style package manager found. Get micromamba (one file, no admin rights):\n'
                   '    "${SHELL}" <(curl -L micro.mamba.pm/install.sh)\n'
                   '  or on a Mac with Homebrew:  brew install micromamba\n'
                   'Then open a new terminal and run this command again.')


def packs_root() -> str:
    return os.environ.get("CALIPER_PACKS_DIR") or os.path.expanduser("~/.caliper/packs")


def prefix(name: str) -> str:
    return os.path.join(packs_root(), name)


def recipe_path(name: str) -> str:
    return os.path.join(_ENVS_DIR, PACKS[name]["recipe"])


def is_installed(name: str) -> bool:
    return os.path.isdir(os.path.join(prefix(name), "conda-meta"))


def _for(agent_pack: Optional[str]) -> List[str]:
    """Installed env packs that serve this analysis-agent pack (all installed ones if None)."""
    return [n for n in PACKS if is_installed(n)
            and (agent_pack is None or agent_pack in PACKS[n].get("serves", []))]


def installed_python(agent_pack: Optional[str] = None) -> Optional[str]:
    """Python of the installed env that serves `agent_pack` (e.g. "bio" -> rnaseq,
    "biostats" -> biostats); it has the libraries the steps need. None if none installed."""
    for n in _for(agent_pack):
        exe = os.path.join(prefix(n), "bin", "python")
        if os.path.exists(exe):
            return exe
    return None


def installed_environment(agent_pack: Optional[str] = None) -> str:
    """What the installed envs add to the analysis agent's environment description."""
    return " ".join(PACKS[n]["environment"] for n in _for(agent_pack) if PACKS[n].get("environment"))


def installed_bin_dirs() -> List[str]:
    """bin/ of every installed pack, so the analysis agent finds the tools on PATH."""
    return [os.path.join(prefix(n), "bin") for n in PACKS if is_installed(n)]


def recipe_packages(name: str) -> List[str]:
    out = []
    with open(recipe_path(name)) as f:
        in_deps = False
        for line in f:
            s = line.split("#", 1)[0].rstrip()
            if s.startswith("dependencies:"):
                in_deps = True
            elif in_deps and s.strip().startswith("- "):
                out.append(s.strip()[2:].strip())
    return out


def find_manager(which=shutil.which) -> Optional[tuple]:
    for m in ("micromamba", "mamba", "conda"):
        path = which(m)
        if path:
            return m, path
    return None


def install_command(manager: str, exe: str, name: str) -> List[str]:
    if manager == "micromamba":
        return [exe, "create", "-y", "-p", prefix(name), "-f", recipe_path(name)]
    return [exe, "env", "create", "-p", prefix(name), "-f", recipe_path(name)]


def install_env(manager: str) -> Dict[str, str]:
    env = dict(os.environ)
    if manager == "micromamba":   # keep its package cache under ~/.caliper too
        env.setdefault("MAMBA_ROOT_PREFIX", os.path.join(os.path.dirname(packs_root()), "mamba"))
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        env.setdefault("CONDA_SUBDIR", "osx-64")   # many bioconda tools have no Apple-silicon build
    return env


def cmd_list(args) -> int:
    print("Domain packs (install with: caliper pack install <name>)\n")
    for n, p in PACKS.items():
        state = "installed" if is_installed(n) else "not installed"
        print(f"  {n:<9} {p['title']}  [{state}]")
    for n, t in COMING.items():
        print(f"  {n:<9} {t}  [coming]")
    print(f"\nPacks live in {packs_root()}")
    return 0


def _unknown(name: str) -> int:
    if name in COMING:
        print(f"The {name} pack is not ready yet.")
    else:
        print(f"No pack named {name!r}. Available: {', '.join(PACKS)}")
    return 2


def cmd_install(args, run=subprocess.run, which=shutil.which) -> int:
    name = args.name
    if name not in PACKS:
        return _unknown(name)
    p = PACKS[name]
    if is_installed(name):
        print(f"{name} is already installed at {prefix(name)}.")
        print(f"Check it with: caliper pack doctor {name}   (delete that folder to reinstall)")
        return 0
    found = find_manager(which)
    pkgs = recipe_packages(name)
    print(f"Pack {name}: {p['title']}")
    print(f"Installs into: {prefix(name)}  (its own environment; no admin rights; system Python/R untouched)")
    print(f"Downloads from conda-forge and bioconda, {p['download']}. A few minutes on a fast connection.")
    print(f"Packages ({len(pkgs)}): " + ", ".join(pkgs))
    if not found:
        print("\n" + MICROMAMBA_HINT)
        return 1
    manager, exe = found
    cmd = install_command(manager, exe, name)
    env = install_env(manager)
    print(f"Using {manager}: {' '.join(cmd)}")
    if env.get("CONDA_SUBDIR") and not os.environ.get("CONDA_SUBDIR"):
        print("Apple silicon: installing Intel builds (CONDA_SUBDIR=osx-64), which run under Rosetta.")
    if args.dry_run:
        print("\nDry run: nothing downloaded.")
        return 0
    if not args.yes:
        print("\nNothing downloaded yet. Run again with --yes to install.")
        return 0
    os.makedirs(packs_root(), exist_ok=True)
    sys.stdout.flush()   # our lines first, then the package manager's (when piped to a log)
    rc = run(cmd, env=env).returncode
    if rc != 0:
        print(f"\nInstall failed ({manager} exit code {rc}). Nothing outside {prefix(name)} was changed.")
        return rc
    print(f"\nInstalled. Checking the tools:\n")
    return cmd_doctor(args, run=run)


def check_tools(name: str, run=subprocess.run) -> List[dict]:
    bindir = os.path.join(prefix(name), "bin")
    rows = []
    for check in PACKS[name]["checks"]:
        exe = os.path.join(bindir, check[0])
        row = {"tool": check[0], "ok": False, "version": ""}
        if os.path.exists(exe):
            try:
                env = dict(os.environ, PATH=bindir + os.pathsep + os.environ.get("PATH", ""))
                r = run([exe] + check[1:], capture_output=True, text=True, timeout=120, env=env)
                text = ((r.stdout or "") + "\n" + (r.stderr or "")).strip()
                lines = [l.strip().replace(bindir + os.sep, "") for l in text.splitlines() if l.strip()]
                row["ok"] = bool(lines) and (r.returncode == 0 or len(check) == 1)
                row["version"] = next((l for l in lines if any(c.isdigit() for c in l)), lines[0] if lines else "")
            except Exception as e:  # noqa: BLE001
                row["version"] = f"error: {e}"
        else:
            row["version"] = "missing"
        rows.append(row)
    return rows


def cmd_doctor(args, run=subprocess.run) -> int:
    name = args.name
    if name not in PACKS:
        return _unknown(name)
    if not is_installed(name):
        print(f"{name} is not installed. Run: caliper pack install {name} --yes")
        return 1
    rows = check_tools(name, run=run)
    for r in rows:
        print(f"  {'ok  ' if r['ok'] else 'FAIL'}  {r['tool']:<16} {r['version'][:70]}")
    bad = [r["tool"] for r in rows if not r["ok"]]
    print(f"\n{len(rows) - len(bad)} of {len(rows)} tools answer." +
          (f" Not working: {', '.join(bad)}" if bad else " The analysis agent will find them on its own."))
    return 1 if bad else 0


def add_parser(sub) -> None:
    pp = sub.add_parser("pack", help="install ready-made tool packs for a field (rnaseq, chipseq, biostats)")
    ps = pp.add_subparsers(dest="pack_cmd")
    pl = ps.add_parser("list", help="show available packs")
    pl.set_defaults(func=cmd_list)
    pi = ps.add_parser("install", help="install a pack into its own environment")
    pi.add_argument("name")
    pi.add_argument("--yes", action="store_true", help="go ahead and download")
    pi.add_argument("--dry-run", action="store_true", help="show what would happen, download nothing")
    pi.set_defaults(func=cmd_install)
    pd = ps.add_parser("doctor", help="check that each tool in an installed pack runs")
    pd.add_argument("name")
    pd.set_defaults(func=cmd_doctor)
    pp.set_defaults(func=lambda a: (pp.print_help(), 0)[1])
