"""One-off operator backfill for the 2024-H2 and 2025-H1 Q12 waves.

Uses 2025-H2 as the source wave and writes both historical waves in one
transaction. For an authorized target, supply DATABASE_URL in the environment
and run python -m datagen.additions.backfill_q12_history from the root. An
exact rerun is a no-op. A conflicting historical wave aborts the transaction.
"""
import math
import os
import random
from datetime import date
from pathlib import Path
from statistics import NormalDist

import psycopg
from dotenv import dotenv_values
from psycopg.rows import dict_row

# Q00 is the separate satisfaction item present in every recorded survey.
# Each pair is a Branch Operations target for 2024-H2, then 2025-H1.
TEAM_TARGETS = {
    "Q00": (3.57, 3.61), "Q01": (4.15, 4.29), "Q02": (4.33, 4.27),
    "Q03": (3.47, 3.89), "Q04": (2.46, 2.40), "Q05": (4.07, 4.00),
    "Q06": (3.84, 3.17), "Q07": (3.31, 3.50), "Q08": (4.35, 4.40),
    "Q09": (4.21, 4.26), "Q10": (2.72, 2.62), "Q11": (3.62, 3.35),
    "Q12": (3.10, 2.83),
}
WAVES = [
    ("2024-H2", date(2024, 10, 1), date(2024, 10, 21), 1975),
    ("2025-H1", date(2025, 4, 1), date(2025, 4, 21), 2125),
]
BINS = [f"score_{i}_count" for i in range(1, 6)]
FIELDS = ["group_id", "question_id", "response_count", "mean_score", "top_box_pct",
          *BINS, "benchmark_pct", "is_suppressed"]


def distribution(target, spread, n, rng):
    """Fit a rounded 1–5 normal distribution, including its endpoint tails."""
    lo, hi = -4.0, 10.0
    for _ in range(32):
        center = (lo + hi) / 2
        normal = NormalDist(center, spread)
        cumulative = [normal.cdf(score + .5) for score in range(1, 5)]
        if 5 - sum(cumulative) < target:
            lo = center
        else:
            hi = center
    # Stratified sampling keeps small groups integral and large groups close
    # to target while varying the allocation at each response boundary.
    cuts = [0] + [math.floor(n * p + rng.random()) for p in cumulative] + [n]
    for i in range(1, len(cuts)):
        cuts[i] = max(cuts[i], cuts[i-1])
    return [b - a for a, b in zip(cuts, cuts[1:])]


def generate(source, index, respondents, baseline_n):
    rng = random.Random(4289 + index)
    counts = {}
    rows = []
    for row in source:
        gid, q = row["group_id"], row["question_id"]
        if gid not in counts:
            ratio = 1 if gid == 1 else rng.uniform(.97, 1.03)
            counts[gid] = max(1, round(row["response_count"] * respondents / baseline_n * ratio))
        n = counts[gid]
        if n < 5:
            # Small groups retain only participation and the item's benchmark.
            rows.append((gid, q, n, None, None, *([None] * 5), row["benchmark_pct"], True))
            continue
        mean = row["mean_score"]
        movement = .075 if row["group_type"] in {"Company", "Department"} else .22
        target = TEAM_TARGETS[q][index] if gid == 12 else mean + rng.uniform(-movement, movement)
        target = max(1.05, min(4.95, target))
        variance = sum(row[col] * (score - mean)**2 for score, col in enumerate(BINS, 1))
        spread = math.sqrt(variance / row["response_count"]) * rng.uniform(.90, 1.09)
        bins = distribution(target, max(.60, min(1.25, spread)), n, rng)
        weighted = sum(score * count for score, count in enumerate(bins, 1))
        rows.append((gid, q, n, weighted / n, 100 * bins[-1] / n, *bins,
                     row["benchmark_pct"], False))
    return rows


def backfill(db):
    db.execute("SET LOCAL search_path TO public")
    db.execute("SET LOCAL lock_timeout TO '5s'")
    db.execute("LOCK TABLE q12_surveys, q12_results IN SHARE ROW EXCLUSIVE MODE")
    anchor = db.execute("SELECT * FROM q12_surveys WHERE reporting_period='2025-H2'").fetchall()
    if len(anchor) != 1:
        raise ValueError("Expected one 2025-H2 source survey")
    survey = anchor[0]
    source = db.execute("""
        SELECT r.*, g.group_type FROM q12_results r JOIN q12_groups g USING (group_id)
        WHERE survey_id=%s ORDER BY group_id, question_id
    """, (survey["survey_id"],)).fetchall()
    groups = db.execute("SELECT group_id FROM q12_groups").fetchall()
    if {(r["group_id"], r["question_id"]) for r in source} != {
        (g["group_id"], q) for g in groups for q in TEAM_TARGETS
    }:
        raise ValueError("Incomplete or unexpected source group/question coverage")
    columns = ", ".join(FIELDS)
    for index, (period, start, end, n) in enumerate(WAVES):
        expected = generate(source, index, n, survey["respondent_count"])
        metadata = (start, end, survey["eligible_employees"], n)
        if n > survey["eligible_employees"]:
            raise ValueError("Wave respondents exceed eligibility")
        existing = db.execute("SELECT * FROM q12_surveys WHERE reporting_period=%s", (period,)).fetchall()
        if existing:
            keys = ("start_date", "end_date", "eligible_employees", "respondent_count")
            if len(existing) != 1 or tuple(existing[0][k] for k in keys) != metadata:
                raise ValueError(f"Conflicting survey metadata for {period}")
            sid = existing[0]["survey_id"]
        else:
            sid = db.execute("SELECT max(survey_id)+1 AS id FROM q12_surveys").fetchone()["id"]
            db.execute("""INSERT INTO q12_surveys
                (survey_id, reporting_period, start_date, end_date, eligible_employees, respondent_count)
                VALUES (%s,%s,%s,%s,%s,%s)""", (sid, period, *metadata))
            with db.cursor() as cur:
                cur.executemany(f"INSERT INTO q12_results (survey_id, {columns}) VALUES "
                                f"({', '.join(['%s'] * (1 + len(FIELDS)))})",
                                [(sid, *row) for row in expected])
        actual = db.execute(f"SELECT {columns} FROM q12_results WHERE survey_id=%s "
                            "ORDER BY group_id, question_id", (sid,)).fetchall()
        if [tuple(row[k] for k in FIELDS) for row in actual] != expected:
            raise ValueError(f"Result verification failed for {period}")


if __name__ == "__main__":
    env_file = Path(__file__).resolve().parents[1] / ".env"
    url = os.environ.get("DATABASE_URL") or dotenv_values(env_file, interpolate=False)["DATABASE_URL"]
    with psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://", 1),
                         row_factory=dict_row, connect_timeout=8) as connection:
        backfill(connection)
    print("Verified both historical Q12 waves and committed the transaction.")
