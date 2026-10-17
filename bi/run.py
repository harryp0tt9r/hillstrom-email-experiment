"""Load the verified BTS extracts into PostgreSQL and publish aggregate reports."""

import argparse
import csv
import io
import json
import os
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

import matplotlib
import psycopg
from psycopg.rows import dict_row

from tools.data_sources import ROOT, verify

matplotlib.use("Agg")
import matplotlib.pyplot as plt


HERE = Path(__file__).parent
# Scheduled, on time, 15+ minutes late, cancelled, and diverted, respectively.
EXPECTED = {
    6: (651_799, 483_975, 157_404, 8_315, 2_105),
    7: (676_807, 463_055, 191_746, 19_574, 2_432),
    8: (660_639, 495_021, 150_010, 13_434, 2_174),
}
FIELDS = (
    "FlightDate", "DOT_ID_Marketing_Airline", "Marketing_Airline_Network",
    "DOT_ID_Operating_Airline", "Operating_Airline",
    "OriginAirportID", "Origin", "OriginCityName", "DestAirportID", "Dest", "DestCityName",
    "Flight_Number_Marketing_Airline", "CRSDepTime", "ArrDelay", "ArrDel15", "Cancelled", "Diverted",
)


def boolean(value: str) -> bool:
    if value not in ("0.00", "1.00"):
        raise ValueError(f"Unexpected BTS flag: {value!r}")
    return value == "1.00"


def rows(path: Path):
    with zipfile.ZipFile(path) as archive:
        [member] = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        with archive.open(member) as binary, io.TextIOWrapper(binary, encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream)
            header = [column.strip() for column in next(reader)]
            indices = [header.index(field) for field in FIELDS]
            for source_row, entry in enumerate(reader, 1):
                # The source records integer minutes and uses .00 in its exported representation.
                values = [entry[index] for index in indices]
                values[11] = values[11] or None
                values[13] = int(values[13].removesuffix(".00")) if values[13] else None
                values[14] = boolean(values[14]) if values[14] else None
                values[15] = boolean(values[15])
                values[16] = boolean(values[16])
                yield (*values, source_row)


def monthly_metrics(db) -> list[dict]:
    return db.execute("""
        SELECT to_char(month, 'YYYY-MM') AS month,
               sum(scheduled)::integer AS scheduled, sum(on_time)::integer AS on_time,
               sum(late)::integer AS late, sum(cancelled)::integer AS cancelled,
               sum(diverted)::integer AS diverted
        FROM aviation.bi_route_day GROUP BY month ORDER BY month
    """).fetchall()


def load(db, data_dir: Path) -> list[dict]:
    # Serializes concurrent refreshes. Facts, audit records, and the published mart commit together.
    db.execute("SELECT pg_advisory_xact_lock(1287489077)")
    db.execute((HERE / "schema.sql").read_text())
    db.execute((HERE / "staging.sql").read_text())
    for month, (expected_count, *_) in EXPECTED.items():
        path = data_dir / f"bts-2024-{month:02d}.zip"
        sha256 = verify(path)
        first_day = date(2024, month, 1)
        following_month = date(2024, month + 1, 1)
        loaded_sha = db.execute(
            "SELECT sha256 FROM aviation.load_manifest WHERE month = %s", (first_day,)
        ).fetchone()
        if loaded_sha and loaded_sha["sha256"] == sha256:
            print(f"{first_day:%Y-%m}: checksum already loaded", flush=True)
            continue
        db.execute("TRUNCATE stage_flight")
        with db.cursor().copy("COPY stage_flight FROM STDIN") as copy:
            for row in rows(path):
                copy.write_row(row)
        profile = db.execute("""
            SELECT count(*) AS rows, min(flight_date) AS first_day, max(flight_date) AS last_day
            FROM stage_flight
        """).fetchone()
        if profile["rows"] != expected_count or not first_day <= profile["first_day"] <= profile["last_day"] < following_month:
            raise ValueError(f"Unexpected staging coverage for {first_day:%Y-%m}: {profile}")
        db.execute(
            "DELETE FROM aviation.fact_flight WHERE flight_date >= %s AND flight_date < %s",
            (first_day, following_month),
        )
        db.execute((HERE / "merge.sql").read_text())
        db.execute("""
            INSERT INTO aviation.load_manifest (month, sha256, row_count) VALUES (%s, %s, %s)
            ON CONFLICT (month) DO UPDATE SET sha256 = EXCLUDED.sha256,
                row_count = EXCLUDED.row_count, loaded_at = current_timestamp
        """, (first_day, sha256, expected_count))
        print(f"{first_day:%Y-%m}: loaded {expected_count:,} segments", flush=True)

    db.execute("REFRESH MATERIALIZED VIEW aviation.mart_route_day")
    metrics = monthly_metrics(db)
    observed = {
        int(record["month"][-2:]): tuple(record[k] for k in ("scheduled", "on_time", "late", "cancelled", "diverted"))
        for record in metrics
    }
    if observed != EXPECTED:
        raise ValueError(f"BTS reconciliation failed: {observed}")
    if any(row["scheduled"] != row["on_time"] + row["late"] + row["cancelled"] + row["diverted"]
           for row in metrics):
        raise ValueError("Flight status counts do not add up")
    return metrics


def dashboard_data(db, metrics: list[dict], ranks: list[dict]) -> dict:
    shortlist = []
    daily = []
    by_network = Counter()
    for rank in ranks:
        marketing, origin, destination = (rank[field] for field in ("marketing_carrier", "origin", "destination"))
        if by_network[marketing] >= 6:
            continue
        by_network[marketing] += 1
        shortlist.append(rank)
        series = db.execute("""
            SELECT flight_date::text AS day, sum(scheduled)::integer AS scheduled,
                   sum(late + cancelled + diverted)::integer AS disrupted
            FROM aviation.bi_route_day
            WHERE marketing_carrier = %s AND origin = %s AND destination = %s
            GROUP BY flight_date ORDER BY flight_date
        """, (marketing, origin, destination)).fetchall()
        daily.append(series)
    return {"months": metrics, "routes": shortlist, "daily": daily}


def write_csv(records: list[dict], path: Path) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def save_reports(payload: dict, ranks: list[dict], output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    write_csv(payload["months"], output / "monthly.csv")
    write_csv(ranks, output / "priority-routes.csv")
    contents = (HERE / "dashboard.html").read_text()
    # Escape HTML-significant characters before embedding data in the script element.
    data_json = json.dumps(payload, separators=(",", ":")).replace("<", "\\u003c")
    (output / "dashboard.html").write_text(contents.replace("__REPORT_DATA__", data_json))
    data = payload["months"]
    labels = ["Июнь", "Июль", "Август"]
    fig, axis = plt.subplots(figsize=(8, 3.8), layout="constrained")
    fig.patch.set_facecolor("#f8f6f1")
    axis.set_facecolor("#f8f6f1")
    share = [100 * row["on_time"] / row["scheduled"] for row in data]
    bars = axis.bar(labels, share, width=0.46, color=["#12635b", "#bb6733", "#12635b"])
    axis.bar_label(bars, labels=[f"{rate:.1f} %".replace(".", ",") for rate in share], padding=5)
    axis.set(ylim=(0, 90), ylabel="Доля запланированных сегментов, %",
             title="Вовремя прибыли 68,4% июльских рейсов")
    axis.spines[["top", "right"]].set_visible(False)
    fig.savefig(output / "punctuality.png", dpi=170)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=os.environ.get("PORTFOLIO_DSN"))
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--output", type=Path, default=HERE / "results")
    args = parser.parse_args()
    if not args.dsn:
        parser.error("Provide --dsn or set PORTFOLIO_DSN to an empty project database")
    with psycopg.connect(args.dsn, row_factory=dict_row) as db:
        monthly = load(db, args.data_dir)
        priority = db.execute((HERE / "routes.sql").read_text()).fetchall()
        payload = dashboard_data(db, monthly, priority)
    save_reports(payload, priority, args.output)
    print(f"Reconciled {sum(month['scheduled'] for month in monthly):,} scheduled segments")


if __name__ == "__main__":
    main()
