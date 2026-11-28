import csv
from pathlib import Path

from app.config import ROOT, iris_connection

DATA = ROOT / "hack-jak-brno-kolik-toho-pacient-snedl"
CONTEXT_CSV = ROOT / "app" / "vision" / "kontext_jidel.csv"

NUTR = "energie_kj NUMERIC(10,2), bilkoviny_g NUMERIC(10,2), sacharidy_g NUMERIC(10,2), tuky_g NUMERIC(10,2)"


def _opt_num(val: str | None) -> str | None:
    s = (val or "").strip()
    return s if s else None


TABLES = {
    "Kitchen.Recipe": (
        f"datum VARCHAR(10), den VARCHAR(20), dieta INT, jidlo VARCHAR(4), jidlo_nazev VARCHAR(40), "
        f"receptura VARCHAR(200), {NUTR}, energie_kcal NUMERIC(10,1), zmena VARCHAR(200)",
        DATA / "nutricni-hodnoty-receptury-doplnene.csv",
        lambda r: [r["datum"], r["den"], int(r["dieta"]), r["jidlo"], r["jidlo_nazev"], r["receptura"],
                   r["energie_kj_vysledek"], r["bilkoviny_g_vysledek"], r["sacharidy_g_vysledek"],
                   r["tuky_g_vysledek"], r["energie_kcal_vysledek"], r["zmena"] or None],
    ),
    "Kitchen.Ingredient": (
        f"datum VARCHAR(10), dieta INT, jidlo VARCHAR(4), receptura VARCHAR(200), surovina VARCHAR(200), {NUTR}",
        DATA / "nutricni-hodnoty-suroviny.csv",
        lambda r: [r["datum"], int(r["dieta"]), r["jidlo"], r["receptura"], r["surovina"],
                   r["energie_kj"], r["bilkoviny_g"], r["sacharidy_g"], r["tuky_g"]],
    ),
    "Kitchen.MealSummary": (
        f"datum VARCHAR(10), dieta INT, uroven VARCHAR(10), jidlo VARCHAR(10), jidlo_nazev VARCHAR(40), {NUTR}, "
        f"energie_kcal NUMERIC(10,1)",
        DATA / "nutricni-hodnoty-souhrny-doplnene.csv",
        lambda r: [r["datum"], int(r["dieta"]), r["uroven"], r["jidlo"], r["jidlo_nazev"],
                   r["energie_kj_vysledek"], r["bilkoviny_g_vysledek"], r["sacharidy_g_vysledek"],
                   r["tuky_g_vysledek"], r["energie_kcal_vysledek"]],
    ),
    "Kitchen.PortionWeight": (
        "skupina VARCHAR(100), pokrm VARCHAR(200), gramaz VARCHAR(40)",
        DATA / "gramaz-pokrmu.csv",
        lambda r: [r["skupina"], r["pokrm"], r["gramaz"]],
    ),
    "Kitchen.MealContext": (
        "datum VARCHAR(10), den VARCHAR(20), jidlo VARCHAR(4), podnos VARCHAR(4), dieta VARCHAR(4), "
        "receptura VARCHAR(200), kategorie VARCHAR(40), forma VARCHAR(20), "
        "gramy_norma NUMERIC(10,1), gramy_min NUMERIC(10,1), gramy_max NUMERIC(10,1), "
        "gramy_zdroj VARCHAR(20), gramy_suroviny NUMERIC(10,1), nadoba VARCHAR(80), "
        "kj NUMERIC(10,2), bilkoviny_g NUMERIC(10,2), sacharidy_g NUMERIC(10,2), tuky_g NUMERIC(10,2), "
        "podil_kj NUMERIC(8,4), prompt VARCHAR(200), foto VARCHAR(100), poznamka VARCHAR(500)",
        CONTEXT_CSV,
        lambda r: [r["datum"], r["den"], r["jidlo"], r["podnos"], str(r["dieta"]), r["receptura"],
                   r["kategorie"], r["forma"], _opt_num(r["gramy_norma"]), _opt_num(r["gramy_min"]),
                   _opt_num(r["gramy_max"]), r["gramy_zdroj"], _opt_num(r["gramy_suroviny"]), r["nadoba"],
                   _opt_num(r["kj"]), _opt_num(r["bilkoviny_g"]), _opt_num(r["sacharidy_g"]), _opt_num(r["tuky_g"]),
                   _opt_num(r["podil_kj"]), r["prompt"], r["foto"], r["poznamka"]],
    ),
}

DIET_MAP = (
    [(2, m, 4, m) for m in ("Sn", "Ob", "Ve", "Sv")]
    + [(3, m, 3, m) for m in ("Sn", "Ob", "Ve", "Sv")]
    + [(4, m, 4, m) for m in ("Sn", "Ob", "Ve", "Sv")]
    + [(9, "Sn", 9, "Sn"), (9, "Sn", 9, "Př"), (9, "Ob", 9, "Ob"), (9, "Sv", 9, "Sv"),
       (9, "Ve", 9, "Ve"), (9, "Ve", 9, "V2"), (9, "Př", 9, "Př"), (9, "V2", 9, "V2")]
)


def _drop(cur, table: str) -> None:
    try:
        cur.execute(f"DROP TABLE {table}")
    except Exception:
        pass


def _has_rows(cur, table: str) -> bool:
    try:
        cur.execute(f"SELECT TOP 1 1 FROM {table}")
        return cur.fetchone() is not None
    except Exception:
        return False


def main(only_if_missing: bool = False) -> None:
    conn = iris_connection()
    cur = conn.cursor()
    if only_if_missing and all(_has_rows(cur, t) for t in [*TABLES, "Kitchen.DietMap"]):
        print("Kitchen.* already loaded")
        conn.close()
        return
    for table, (cols, path, row) in TABLES.items():
        if only_if_missing and _has_rows(cur, table):
            continue
        if not Path(path).exists():
            print(f"{table}: skipped ({path} missing)")
            continue
        _drop(cur, table)
        cur.execute(f"CREATE TABLE {table} ({cols})")
        with open(path, encoding="utf-8") as f:
            rows = [row(r) for r in csv.DictReader(f)]
        marks = ", ".join("?" * len(rows[0]))
        cur.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        print(f"{table}: {len(rows)} rows")

    if not (only_if_missing and _has_rows(cur, "Kitchen.DietMap")):
        _drop(cur, "Kitchen.DietMap")
        cur.execute("CREATE TABLE Kitchen.DietMap (tag_diet INT, tag_meal VARCHAR(4), menu_diet INT, menu_meal VARCHAR(4))")
        cur.executemany("INSERT INTO Kitchen.DietMap VALUES (?, ?, ?, ?)", [list(r) for r in DIET_MAP])
        print(f"Kitchen.DietMap: {len(DIET_MAP)} rows")
    conn.commit()
    conn.close()


if __name__ == "__main__":
    main()
