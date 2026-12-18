# Genomics pack: RNA-seq and ChIP-seq

[Back to the README](../../README.md) · [All packs](README.md)

Point it at your data (a count matrix, or reads plus a reference genome) and ask in plain
words. The agent plans the steps, runs standard tools (Salmon, DESeq2, edgeR, MACS2,
bedtools), and hands back a table, a figure and a confidence score; results below your bar go
to a person instead of being reported as fact. Today it covers RNA-seq differential
expression and ChIP-seq peak calling. It is a research prototype, tested only on small real
projects.

<p align="center"><img src="../img/rnaseq-hero.gif" alt="A real run of the chat page on the airway RNA-seq data: the question, the plan, then the answer with its gene table, volcano plot, heatmap and confidence score." width="900"></p>

## What it looks like

These screens come from one real run on the public `airway` data (see [Data](#data)) on
2026-12-17: Qwen4 35B-A3B in Ollama on a rented server with one NVIDIA L40S GPU. The run took
about 2 minutes 20 seconds; the GIF above skips the waiting.

**Your data, then the plan.** The three files picked in the data browser sit above the box.
While it works, the page shows the pipeline (your data, the tool, the result) and the plan in
plain words.

<p align="center"><img src="../img/rnaseq-plan.png" alt="The chat page while the analysis runs: the question, a pipeline of three boxes (your data, DESeq2 with the pack's helper, result), and the plan in plain words. The three selected files are shown as chips above the input box." width="900"></p>

**The answer.** A short answer, then the genes that move most, with fold change and adjusted
p value, and what is worth checking.

<p align="center"><img src="../img/rnaseq-answer.png" alt="The answer: a table of the top genes with log2 fold change, adjusted p value and direction, followed by notes on the glucocorticoid response signature." width="900"></p>

**The figures, inline.** The volcano plot and heatmap the agent drew with the pack's plotting
helpers.

<p align="center"><img src="../img/rnaseq-figures.png" alt="The volcano plot and the top of the heatmap, shown inside the answer." width="900"></p>

**How much to trust it.** Every answer ends with a confidence score and two buttons. Each
click teaches the gate where your bar is; once it has learned, answers below the bar go to a
person instead of being reported as fact. This run had no clicks yet, so the page asks. (0.78 is this answer's score; the 0.62 bar in
the test below is a demo setting.)

<p align="center"><img src="../img/rnaseq-confidence.png" alt="The end of the answer: the bottom of the heatmap, a confidence bar at 0.78, and the question Looks right or Not right." width="900"></p>

## Install

You need Linux or a Mac, and either a local model (Ollama, vLLM or LM Studio; your data
never leaves the machine) or an Anthropic or OpenAI API key.

```bash
pip install -e ".[web]"
caliper pack install rnaseq --yes   # the tools in their own environment, 0.9 GB download, 5 GB on disk, no admin rights
caliper pack doctor rnaseq          # checks each tool runs
caliper doctor                      # which local model fits this machine; then: ollama pull <it>
CALIPER_PROVIDER=local CALIPER_DATA_ROOT=~/my-data caliper-web   # chat page at 127.0.0.1:8000
```

`caliper pack install` needs micromamba, mamba or conda; if none is there it prints the
one-line command to get micromamba. ChIP-seq is `caliper pack install chipseq`. To run it on
your own server with our help, start a free pilot at https://caliper.morphmind.ai/#pilot .

![caliper pack install rnaseq, then the tool check](../img/rnaseq-pack-install.gif)

A real `caliper pack install rnaseq` on a rented Linux server (2026-12-17): 903 MB downloaded,
51 seconds, all 12 tools answer. Shortened for the GIF: one in 25 "Linking" lines is shown.

## A real run, checked by hand

<img src="../img/rnaseq-volcano.png" width="49%" alt="Volcano plot, dexamethasone vs untreated"> <img src="../img/rnaseq-heatmap.png" width="40%" alt="Heatmap of the top 20 genes">

The volcano plot and heatmap from the run shown above, full size. It compared treated with untreated samples without accounting for which donor each
came from (DESeq2 design `~ dex`), and said so in its answer. Its counts match DESeq2 run by
hand on the same design: 2,694 genes at adjusted p < 0.05, 475 up and 397 down at least
two-fold.

**How often was it right?** A separate test: eight questions about the same data, one run each, checked against
DESeq2 run by hand. The confidence bar is the demo setting from `examples/bio_demo.py`
(0.62), not one learned from a lab's own reviews.

| Question | Right? | Gate |
|---|---|---|
| Which genes change most? Volcano plot | Numbers right (4,000 genes with donor accounted for), but genes shown as Ensembl IDs, not names | Let through |
| How many samples, which groups? | Right: 8 samples, 4 donors, treated and untreated | Let through |
| Is FKBP5 up or down, by how much? | Right: up about 15-fold | Let through |
| Account for donor, heatmap of top 30 | Right | Let through |
| How many genes at adjusted p < 0.05? | No answer: the model's plan could not be read and its retry ran out of reply length | Sent to a person |
| Do samples group by treatment or donor? PCA | No answer: the script crashed and the retry ran out of reply length | Sent to a person |
| Most down-regulated genes | Right | Let through |
| Did dexamethasone kill the cells? | Conclusion right (this data cannot tell), but it wrongly said treatment labels were missing | Sent to a person |

Five of eight were let through and all five were right, though one listed IDs instead of gene
names; the three it could not answer properly went to a person. Earlier runs on the same
questions, before fixes found that day, did worse, and a repeat of the same question can go
differently. Treat this as one small test, not a benchmark.

## Data

The `airway` dataset (Himes et al., PLoS ONE 2014, 9:e99625; GEO GSE52778): airway smooth
muscle cells from four donors, with and without dexamethasone. Counts from the Bioconductor
`airway` package (LGPL).
