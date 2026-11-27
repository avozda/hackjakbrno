"""Menu lookup and ground truth loading."""
import pandas as pd
from .config import MENU_CSV, GT_PAIRING_CSV, GT_OVERVIEW_CSV, DIET_REMAP, EXTRA_MEALS

NUTR = ["energie_kj_vysledek", "bilkoviny_g_vysledek", "sacharidy_g_vysledek", "tuky_g_vysledek"]


def load_menu() -> pd.DataFrame:
    return pd.read_csv(MENU_CSV)


def tray_meals(meal: str, label_diet: int) -> list[str]:
    return [meal] + EXTRA_MEALS.get((label_diet, meal), [])


def candidates(menu: pd.DataFrame, date: str, meal: str, label_diet: int, scope: str = "tray") -> pd.DataFrame:
    """Recipes expected on the tray.

    scope="tray": meals on this tray (normal operation)
    scope="day":  every recipe of that diet for the whole day (stress test, e.g. misread label)
    """
    diet = DIET_REMAP.get(label_diet, label_diet)
    m = menu[(menu.datum == date) & (menu.dieta == diet)]
    if scope == "tray":
        m = m[m.jidlo.isin(tray_meals(meal, label_diet))]
    m = m.drop_duplicates("receptura")
    return m[["jidlo", "receptura"] + NUTR].reset_index(drop=True)


def load_gt():
    ov = pd.read_csv(GT_OVERVIEW_CSV)
    pa = pd.read_csv(GT_PAIRING_CSV)
    photos = []
    for _, r in ov.iterrows():
        rows = pa[pa.foto == r.foto]
        photos.append({
            "foto": r.foto, "datum": r.datum, "meal": r.stitek_jidlo, "label_diet": int(r.stitek_dieta),
            "visible": sorted(rows[rows.na_fotce == "ano"].receptura.tolist()),
            "substituted": {x.receptura: x.na_fotce_popis for x in rows[rows.na_fotce == "jine"].itertuples()},
            "extra": [x.na_fotce_popis for x in rows[rows.na_fotce == "navic"].itertuples()],
        })
    return photos
