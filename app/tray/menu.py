from dataclasses import asdict, dataclass

from app.config import iris_connection

_LOOKUP = """
SELECT r.jidlo, r.receptura, r.energie_kj, r.bilkoviny_g, r.sacharidy_g, r.tuky_g
FROM Kitchen.Recipe r JOIN Kitchen.DietMap m ON r.dieta = m.menu_diet AND r.jidlo = m.menu_meal
WHERE m.tag_diet = ? AND m.tag_meal = ? AND r.datum = ?
ORDER BY r.jidlo, r.receptura
"""


@dataclass
class Recipe:
    meal: str
    name: str
    energy_kj: float
    protein_g: float
    carbs_g: float
    fat_g: float

    def dict(self) -> dict:
        return asdict(self)


def lookup(date: str, tag_diet: int, tag_meal: str, conn=None) -> list[Recipe]:
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute(_LOOKUP, [int(tag_diet), tag_meal, date])
        return [Recipe(r[0], r[1], *(float(x) for x in r[2:])) for r in cur.fetchall()]
    finally:
        if own:
            conn.close()


def menu_dates(conn=None) -> list[str]:
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT datum FROM Kitchen.Recipe ORDER BY datum")
        return [r[0] for r in cur.fetchall()]
    finally:
        if own:
            conn.close()


def totals(recipes: list[Recipe]) -> dict:
    return {k: round(sum(getattr(r, k) for r in recipes), 2) for k in ("energy_kj", "protein_g", "carbs_g", "fat_g")}


def meal_candidates(date: str, tag_diet: int, conn=None) -> dict[str, list[str]]:
    return {m: [r.name for r in lookup(date, tag_diet, m, conn)] for m in ("Sn", "Ob", "Ve")}


def daily_target(date: str, tag_diet: int, conn=None) -> dict | None:
    """Planned daily energy/protein/carbs/fat target from IRIS Kitchen.MealSummary."""
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT TOP 1 s.energie_kj, s.bilkoviny_g, s.sacharidy_g, s.tuky_g, s.energie_kcal
            FROM Kitchen.MealSummary s
            WHERE s.datum = ? AND s.uroven = 'den'
              AND s.dieta = COALESCE(
                  (SELECT TOP 1 m.menu_diet FROM Kitchen.DietMap m WHERE m.tag_diet = ?),
                  ?
              )
            """,
            [date, int(tag_diet), int(tag_diet)],
        )
        row = cur.fetchone()
        if not row:
            return None
        return {
            "date": date,
            "diet": int(tag_diet),
            "energy_kj": float(row[0]),
            "protein_g": float(row[1]),
            "carbs_g": float(row[2]),
            "fat_g": float(row[3]),
            "energy_kcal": float(row[4]),
        }
    finally:
        if own:
            conn.close()


def portion_weights(conn=None) -> list[tuple[str, str, str]]:
    """Kitchen portion norms from IRIS Kitchen.PortionWeight (skupina, pokrm, gramaz)."""
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT skupina, pokrm, gramaz FROM Kitchen.PortionWeight")
        return [(str(r[0]), str(r[1]), str(r[2])) for r in cur.fetchall()]
    finally:
        if own:
            conn.close()
