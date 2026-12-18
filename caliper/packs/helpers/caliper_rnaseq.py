"""RNA-seq helpers the analysis agent can import in its steps (`import caliper_rnaseq`).

Standalone on purpose: needs only numpy, pandas and matplotlib (all in the rnaseq pack
env) plus `Rscript` with DESeq2 on PATH for `deseq2()`. The executor puts this folder
on PYTHONPATH, so a step does not need Caliper itself installed.

    import caliper_rnaseq as cr
    res = cr.deseq2("counts.csv", "samples.csv", design="~ cell + dex",
                    contrast=["dex", "trt", "untrt"])
    cr.volcano(res, "volcano.png", title="Dexamethasone vs untreated")
    cr.heatmap("counts.csv", res.index[:30], "heatmap.png", samples="samples.csv", group="dex")
"""
from __future__ import annotations

import os
import subprocess
import tempfile

import numpy as np
import pandas as pd

_INK = "#1c1a15"
_UP = "#b8432f"
_DOWN = "#2b6cb0"
_NS = "#b9b4a8"

_R = r"""
suppressMessages(library(DESeq2))
a <- commandArgs(TRUE)
counts <- as.matrix(read.csv(a[1], row.names = 1, check.names = FALSE))
cd <- read.csv(a[2], row.names = 1, check.names = FALSE, stringsAsFactors = TRUE)
counts <- round(counts[, rownames(cd)])
mode(counts) <- "integer"
if (a[4] != "") cd[[a[4]]] <- relevel(cd[[a[4]]], ref = a[6])
dds <- DESeqDataSetFromMatrix(counts, cd, as.formula(a[3]))
dds <- dds[rowSums(counts(dds)) >= 10, ]
dds <- DESeq(dds, quiet = TRUE)
res <- if (a[4] != "") results(dds, contrast = c(a[4], a[5], a[6])) else results(dds)
out <- as.data.frame(res)
out <- out[order(out$padj), ]
write.csv(out, a[7])
"""


def _read_table(x) -> pd.DataFrame:
    if isinstance(x, pd.DataFrame):
        return x
    sep = "\t" if str(x).endswith((".tsv", ".txt")) else ","
    return pd.read_csv(x, sep=sep, index_col=0)


def deseq2(counts, samples, design: str, contrast=None, out_csv: str = "deseq2_results.csv",
           rscript: str = "Rscript") -> pd.DataFrame:
    """Run DESeq2 through Rscript. counts: genes x samples; samples: one row per sample.

    contrast = [factor, treated_level, reference_level]. Returns the results table sorted by
    adjusted p-value (columns baseMean, log2FoldChange, lfcSE, stat, pvalue, padj) and writes
    it to out_csv.
    """
    tmp = tempfile.mkdtemp(prefix="deseq2_")
    cpath, spath, rpath = (os.path.join(tmp, n) for n in ("counts.csv", "samples.csv", "run.R"))
    _read_table(counts).to_csv(cpath)
    _read_table(samples).to_csv(spath)
    with open(rpath, "w") as f:
        f.write(_R)
    fac, lvl, ref = contrast if contrast else ("", "", "")
    out_csv = os.path.abspath(out_csv)
    r = subprocess.run([rscript, rpath, cpath, spath, design, fac, lvl, ref, out_csv],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("DESeq2 failed:\n" + (r.stderr or r.stdout)[-2000:])
    return pd.read_csv(out_csv, index_col=0)


def _style(plt):
    plt.rcParams.update({
        "font.family": "sans-serif", "font.size": 10, "axes.titlesize": 11,
        "axes.titleweight": "bold", "axes.labelsize": 10, "axes.edgecolor": _INK,
        "axes.labelcolor": _INK, "xtick.color": _INK, "ytick.color": _INK,
        "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
        "savefig.dpi": 300, "figure.dpi": 150,
    })


def volcano(res: pd.DataFrame, path: str = "volcano.png", padj: float = 0.05, lfc: float = 1.0,
            label: int = 12, title: str = "Differential expression", gene_names=None) -> str:
    """Volcano plot of a DESeq2-style table (log2FoldChange, padj). Labels the top genes.

    gene_names: optional dict or Series mapping the table's index (e.g. Ensembl IDs) to symbols.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _style(plt)
    d = res.dropna(subset=["log2FoldChange", "padj"]).copy()
    d["y"] = -np.log10(d["padj"].clip(lower=1e-300))
    up = (d["padj"] < padj) & (d["log2FoldChange"] >= lfc)
    dn = (d["padj"] < padj) & (d["log2FoldChange"] <= -lfc)
    ns = ~(up | dn)
    fig, ax = plt.subplots(figsize=(6, 4.6))
    ax.scatter(d.loc[ns, "log2FoldChange"], d.loc[ns, "y"], s=4, c=_NS, alpha=.5, lw=0, rasterized=True)
    ax.scatter(d.loc[up, "log2FoldChange"], d.loc[up, "y"], s=7, c=_UP, alpha=.85, lw=0,
               label=f"Up ({int(up.sum())})", rasterized=True)
    ax.scatter(d.loc[dn, "log2FoldChange"], d.loc[dn, "y"], s=7, c=_DOWN, alpha=.85, lw=0,
               label=f"Down ({int(dn.sum())})", rasterized=True)
    for x in (-lfc, lfc):
        ax.axvline(x, color=_INK, lw=.5, ls=(0, (3, 3)), alpha=.5)
    ax.axhline(-np.log10(padj), color=_INK, lw=.5, ls=(0, (3, 3)), alpha=.5)
    names = gene_names if gene_names is not None else {}
    top = d[up | dn].sort_values("padj").head(label)
    for gid, row in top.iterrows():
        name = names.get(gid, gid) if hasattr(names, "get") else gid
        ax.annotate(str(name), (row["log2FoldChange"], row["y"]), xytext=(4, 2),
                    textcoords="offset points", fontsize=7.5, color=_INK)
    ax.set_xlabel("log2 fold change")
    ax.set_ylabel("-log10 adjusted p-value")
    ax.set_title(title, loc="left")
    ax.legend(loc="upper left", markerscale=2, fontsize=8.5)
    fig.tight_layout()
    path = os.path.abspath(path)
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def heatmap(counts, genes, path: str = "heatmap.png", samples=None, group: str = "",
            title: str = "Top genes, row z-score of log2 normalised counts", gene_names=None) -> str:
    """Heatmap of the given genes: library-size normalised log2 counts, z-scored per gene,
    with samples ordered by `group` (a column of the samples table) when given."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap
    _style(plt)
    c = _read_table(counts)
    sf = c.sum(axis=0) / c.sum(axis=0).median()
    logn = np.log2(c / sf + 1)
    cols = list(c.columns)
    groups = None
    if samples is not None and group:
        s = _read_table(samples)
        s = s.loc[[x for x in cols if x in s.index]]
        s = s.sort_values(group, kind="stable")
        cols, groups = list(s.index), list(s[group].astype(str))
    genes = [g for g in genes if g in logn.index]
    m = logn.loc[genes, cols]
    z = m.sub(m.mean(axis=1), axis=0).div(m.std(axis=1).replace(0, 1), axis=0)
    cmap = LinearSegmentedColormap.from_list("cal", [_DOWN, "#f4f1ea", _UP])
    fig, ax = plt.subplots(figsize=(1.6 + .42 * len(cols), 1.3 + .2 * len(genes)))
    im = ax.imshow(z.values, aspect="auto", cmap=cmap, vmin=-2.2, vmax=2.2, interpolation="nearest")
    names = gene_names if gene_names is not None else {}
    ax.set_yticks(range(len(genes)))
    ax.set_yticklabels([str(names.get(g, g)) if hasattr(names, "get") else g for g in genes], fontsize=7.5)
    ax.set_xticks(range(len(cols)))
    ax.set_xticklabels([f"{c}\n{g}" if groups else c for c, g in zip(cols, groups or cols)],
                       rotation=90, fontsize=7.5)
    ax.tick_params(length=0)
    for side in ("left", "bottom"):
        ax.spines[side].set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=.04, pad=.02)
    cb.set_label("z-score", fontsize=8)
    cb.outline.set_visible(False)
    ax.set_title(title, loc="left", fontsize=10)
    fig.tight_layout()
    path = os.path.abspath(path)
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path
