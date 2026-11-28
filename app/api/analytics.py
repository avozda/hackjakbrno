"""Ward-level and kitchen-waste analytics powered by IRIS FHIR SQL Builder (`IntakeSQL.*`)
joined with the hospital kitchen tables (`Kitchen.Recipe`, `Kitchen.MealContext`)."""

from __future__ import annotations

from app.config import iris_connection
from app.api.fhir import WRISTBAND_SYSTEM
from app.tray.fhir_store import FLAG_CODE, ITEM_SYSTEM, OBS_CODE


def _wristband_codes(cur) -> dict[str, str]:
    """Patient id -> wristband code from the projected Patient table; the app labels patients by it."""
    try:
        cur.execute("SELECT Key, WristbandCode FROM IntakeSQL.Patient WHERE WristbandSystem = ?", [WRISTBAND_SYSTEM])
        return {str(r[0]).split("/")[-1]: r[1] for r in cur.fetchall() if r[0] and r[1]}
    except Exception:
        return {}


def kitchen_waste_summary(conn=None, limit: int = 50) -> list[dict]:
    """Per-dish leftover share across all patients, joining projected FHIR Observations with Kitchen.*."""
    limit = max(1, min(int(limit), 200))
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT TOP {limit}
                MAX(c.CompText) AS dish,
                COUNT(DISTINCT c.ID) AS meals_observed,
                ROUND(AVG(c.CompValue) * 100, 1) AS avg_percent_left,
                ROUND(AVG(1 - c.CompValue) * 100, 1) AS avg_percent_eaten,
                MAX(r.bilkoviny_g) AS served_protein_g,
                MAX(r.energie_kj) AS served_energy_kj,
                MAX(mc.kategorie) AS category
            FROM IntakeSQL.ObservationComponents c
            JOIN IntakeSQL.Observation o ON c.Observation = o.ID
            LEFT JOIN (
                SELECT receptura, MAX(bilkoviny_g) AS bilkoviny_g, MAX(energie_kj) AS energie_kj
                FROM Kitchen.Recipe
                GROUP BY receptura
            ) r ON r.receptura = c.CompText
            LEFT JOIN (
                SELECT receptura, MAX(kategorie) AS kategorie
                FROM Kitchen.MealContext
                GROUP BY receptura
            ) mc ON mc.receptura = c.CompText
            WHERE o.Code = ?
              AND c.CompSystem = ?
              AND o.Status <> 'cancelled'
            GROUP BY %EXACT(c.CompText)
            ORDER BY avg_percent_left DESC, meals_observed DESC
            """,
            [OBS_CODE, ITEM_SYSTEM],
        )
        return [
            {
                "dish": row[0],
                "meals_observed": int(row[1]),
                "avg_percent_left": float(row[2]) if row[2] is not None else None,
                "avg_percent_eaten": float(row[3]) if row[3] is not None else None,
                "served_protein_g": float(row[4]) if row[4] is not None else None,
                "served_energy_kj": float(row[5]) if row[5] is not None else None,
                "category": row[6],
            }
            for row in cur.fetchall()
        ]
    finally:
        if own:
            conn.close()


def ward_overview(conn=None) -> dict:
    """Population summary across patients from FHIR SQL Builder tables (`IntakeSQL.*`)."""
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT
                o.SubjectRef,
                COUNT(*) AS meals,
                ROUND(AVG(o.EnergyPercent), 1) AS avg_energy_percent,
                SUM(CASE WHEN o.EnergyPercent <= 50 THEN 1 ELSE 0 END) AS low_meals,
                MAX(o.EffectiveDateTime) AS last_meal_at,
                MAX(CASE WHEN f.Status = 'active' THEN 1 ELSE 0 END) AS active_flag,
                SUM(CASE WHEN o.Status = 'preliminary' THEN 1 ELSE 0 END) AS unconfirmed_meals
            FROM IntakeSQL.Observation o
            LEFT JOIN IntakeSQL.Flag f
              ON f.SubjectRef = o.SubjectRef AND f.Code = ?
            WHERE o.Code = ?
              AND o.Status <> 'cancelled'
            GROUP BY o.SubjectRef
            ORDER BY active_flag DESC, avg_energy_percent ASC
            """,
            [FLAG_CODE, OBS_CODE],
        )
        patients = [
            {
                "patient_id": str(r[0]).split("/")[-1] if r[0] else None,
                "meals": int(r[1]),
                "avg_energy_percent": float(r[2]) if r[2] is not None else None,
                "low_meals": int(r[3] or 0),
                "last_meal_at": r[4],
                "low_intake_flag": bool(r[5]),
                "unconfirmed_meals": int(r[6] or 0) if len(r) > 6 else 0,
            }
            for r in cur.fetchall()
        ]
        codes = _wristband_codes(cur)
        for p in patients:
            p["code"] = codes.get(p["patient_id"])
        return {
            "source": "IRIS FHIR SQL Builder (IntakeSQL.*)",
            "patients_tracked": len(patients),
            "patients_flagged": sum(1 for p in patients if p["low_intake_flag"]),
            "unconfirmed_total": sum(p["unconfirmed_meals"] for p in patients),
            "patients": patients,
        }
    finally:
        if own:
            conn.close()


def alert_history(conn=None, limit: int = 50) -> list[dict]:
    """Recent low-intake alert events recorded by IRIS Interoperability (Stoptusin.AlertOperation)."""
    limit = max(1, min(int(limit), 200))
    own = conn is None
    conn = conn or iris_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT TOP {limit}
                ID, PatientId, ObservationId, FlagId, Active, LowMeals, EvaluatedMeals,
                LatestEnergyPercent, RuleText, EventTimeUTC
            FROM Stoptusin.AlertLog
            ORDER BY ID DESC
            """
        )
        alerts = [
            {
                "id": int(r[0]),
                "patient_id": r[1],
                "observation_id": r[2],
                "flag_id": r[3],
                "active": bool(r[4]),
                "low_meals": int(r[5]) if r[5] is not None else None,
                "evaluated_meals": int(r[6]) if r[6] is not None else None,
                "latest_energy_percent": float(r[7]) if r[7] is not None else None,
                "rule": r[8],
                "event_time_utc": r[9],
            }
            for r in cur.fetchall()
        ]
        codes = _wristband_codes(cur) if alerts else {}
        for a in alerts:
            a["code"] = codes.get(str(a["patient_id"]).split("/")[-1])
        return alerts
    finally:
        if own:
            conn.close()
