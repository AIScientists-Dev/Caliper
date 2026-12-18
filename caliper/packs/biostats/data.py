"""Public example datasets with known published results.

Nothing is vendored: both datasets ship inside the lifelines package (MIT licence), which
the pack installs. Columns are renamed to plain words; values are unchanged.
"""
from __future__ import annotations

import pandas as pd

SOURCES = {
    "gbsg2": (
        "GBSG2 trial, 686 women with node-positive breast cancer (Schumacher et al., J Clin "
        "Oncol 1994;12:2086-93; data as in Sauerbrei & Royston, JRSS-A 1999). Public copy "
        "shipped with lifelines (MIT) and the R package TH.data."),
    "lung": (
        "NCCTG advanced lung cancer, 228 patients (Loprinzi et al., J Clin Oncol "
        "1994;12:601-7). Public copy shipped with R survival and lifelines (MIT)."),
}


def load_example(name: str) -> pd.DataFrame:
    """'gbsg2' (two-arm hormone-therapy comparison) or 'lung' (NCCTG cohort)."""
    from lifelines import datasets as ld
    if name == "gbsg2":
        g = ld.load_gbsg2()
        return pd.DataFrame({
            "arm": g["horTh"].map({"no": "No hormone therapy", "yes": "Hormone therapy"}),
            "age": g["age"],
            "menopause": g["menostat"].map({"Pre": "Pre-menopausal", "Post": "Post-menopausal"}),
            "tumour_size_mm": g["tsize"],
            "tumour_grade": "Grade " + g["tgrade"].astype(str),
            "positive_nodes": g["pnodes"],
            "progesterone_fmol": g["progrec"],
            "oestrogen_fmol": g["estrec"],
            "days": g["time"],
            "event": g["cens"].astype(int),   # 1 = recurrence or death (lifelines' 'cens')
        })
    if name == "lung":
        lu = ld.load_lung()
        return pd.DataFrame({
            "institution": lu["inst"],
            "days": lu["time"],
            "event": lu["status"].astype(int),   # 1 = died (already recoded from R's 1/2)
            "age": lu["age"],
            "sex": lu["sex"].map({1: "Male", 2: "Female"}),
            "ecog": lu["ph.ecog"],
            "karnofsky_md": lu["ph.karno"],
            "karnofsky_patient": lu["pat.karno"],
            "meal_calories": lu["meal.cal"],
            "weight_loss_lb": lu["wt.loss"],
        })
    raise ValueError(f"unknown example {name!r}; use 'gbsg2' or 'lung'")
