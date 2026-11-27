import csv
from pathlib import Path

from app.config import ROOT, iris_connection

DATA = ROOT / "hack-jak-brno-kolik-toho-pacient-snedl"

NUTR = "energie_kj NUMERIC(10,2), bilkoviny_g NUMERIC(10,2), sacharidy_g NUMERIC(10,2), tuky_g NUMERIC(10,2)"

TABLES = {
    "Kitchen.Recipe": (
        f"datum VARCHAR(10), den VARCHAR(20), dieta INT, jidlo VARCHAR(4), jidlo_nazev VARCHAR(40), "
        f"receptura VARCHAR(200), {NUTR}, energie_kcal NUMERIC(10,1), zmena VARCHAR(200)",
        "nutricni-hodnoty-receptury-doplnene.csv",
        lambda r: [r["datum"], r["den"], int(r["dieta"]), r["jidlo"], r["jidlo_nazev"], r["receptura"],
                   r["energie_kj_vysledek"], r["bilkoviny_g_vysledek"], r["sacharidy_g_vysledek"],
                   r["tuky_g_vysledek"], r["energie_kcal_vysledek"], r["zmena"] or None],
    ),
    "Kitchen.Ingredient": (
        f"datum VARCHAR(10), dieta INT, jidlo VARCHAR(4), receptura VARCHAR(200), surovina VARCHAR(200), {NUTR}",
        "nutricni-hodnoty-suroviny.csv",
        lambda r: [r["datum"], int(r["dieta"]), r["jidlo"], r["receptura"], r["surovina"],
                   r["energie_kj"], r["bilkoviny_g"], r["sacharidy_g"], r["tuky_g"]],
    ),
    "Kitchen.MealSummary": (
        f"datum VARCHAR(10), dieta INT, uroven VARCHAR(10), jidlo VARCHAR(10), jidlo_nazev VARCHAR(40), {NUTR}, "
        f"energie_kcal NUMERIC(10,1)",
        "nutricni-hodnoty-souhrny-doplnene.csv",
        lambda r: [r["datum"], int(r["dieta"]), r["uroven"], r["jidlo"], r["jidlo_nazev"],
                   r["energie_kj_vysledek"], r["bilkoviny_g_vysledek"], r["sacharidy_g_vysledek"],
                   r["tuky_g_vysledek"], r["energie_kcal_vysledek"]],
    ),
    "Kitchen.PortionWeight": (
        "skupina VARCHAR(100), pokrm VARCHAR(200), gramaz VARCHAR(40)",
        "gramaz-pokrmu.csv",
        lambda r: [r["skupina"], r["pokrm"], r["gramaz"]],
    ),
}

DIET_MAP = (
    [(2, m, 4, m) for m in ("Sn", "Ob", "Ve")]
    + [(3, m, 3, m) for m in ("Sn", "Ob", "Ve")]
    + [(9, "Sn", 9, "Sn"), (9, "Sn", 9, "Př"), (9, "Ob", 9, "Ob"), (9, "Ve", 9, "Ve"), (9, "Ve", 9, "V2")]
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
    for table, (cols, fname, row) in TABLES.items():
        _drop(cur, table)
        cur.execute(f"CREATE TABLE {table} ({cols})")
        with open(DATA / fname, encoding="utf-8") as f:
            rows = [row(r) for r in csv.DictReader(f)]
        marks = ", ".join("?" * len(rows[0]))
        cur.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)
        print(f"{table}: {len(rows)} rows")

    _drop(cur, "Kitchen.DietMap")
    cur.execute("CREATE TABLE Kitchen.DietMap (tag_diet INT, tag_meal VARCHAR(4), menu_diet INT, menu_meal VARCHAR(4))")
    cur.executemany("INSERT INTO Kitchen.DietMap VALUES (?, ?, ?, ?)", [list(r) for r in DIET_MAP])
    print(f"Kitchen.DietMap: {len(DIET_MAP)} rows")
    conn.commit()
    conn.close()


if __name__ == "__main__":
    main()
