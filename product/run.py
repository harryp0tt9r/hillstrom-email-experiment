"""Evaluate the original three-arm Hillstrom email experiment."""

import argparse
import csv
import json
import math
import sqlite3
from pathlib import Path

import matplotlib
import numpy as np
from scipy.stats import chisquare, norm

from tools.data_sources import ROOT, verify

matplotlib.use("Agg")
import matplotlib.pyplot as plt


CONTROL = "No E-Mail"
ARMS = ("Mens E-Mail", "Womens E-Mail")
EXPECTED = {CONTROL: (21_306, 122), ARMS[0]: (21_307, 267), ARMS[1]: (21_387, 189)}
Z95 = norm.ppf(0.975)
HISTORY = ("history", "recency", "mens", "womens", "newbie")


def wilson(successes: int, n: int) -> tuple[float, float]:
    p = successes / n
    correction = Z95**2 / n
    mid = (p + correction / 2) / (1 + correction)
    width = Z95 * math.sqrt(p * (1 - p) / n + correction / (4 * n)) / (1 + correction)
    return mid - width, mid + width


def compare(group: dict, control: dict) -> dict:
    x1, n1 = group["purchases"], group["assigned"]
    x0, n0 = control["purchases"], control["assigned"]
    p1, p0 = x1 / n1, x0 / n0
    lower1, upper1 = wilson(x1, n1)
    lower0, upper0 = wilson(x0, n0)
    difference = p1 - p0
    pooled = (x0 + x1) / (n0 + n1)
    standard_error = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n0))
    return {
        "arm": group["segment"],
        "purchase_difference": difference,
        "purchase_ci95": (
            difference - math.hypot(p1 - lower1, upper0 - p0),
            difference + math.hypot(upper1 - p1, p0 - lower0),
        ),
        "score_p_value": float(2 * norm.sf(abs(difference) / standard_error)),
        "revenue_difference": group["revenue_per_customer"] - control["revenue_per_customer"],
    }


def apply_holm(contrasts: list[dict]) -> None:
    adjusted = 0.0
    for index, result in enumerate(sorted(contrasts, key=lambda row: row["score_p_value"])):
        adjusted = max(adjusted, result["score_p_value"] * (len(contrasts) - index))
        result["holm_p_value"] = min(1.0, adjusted)


def mean_bootstrap(values: list[float], rng: np.random.Generator) -> np.ndarray:
    outcomes, counts = np.unique(values, return_counts=True)
    # Sampling the outcome counts is equivalent to bootstrapping each row with replacement.
    return rng.multinomial(len(values), counts / len(values), size=10_000) @ outcomes / len(values)


def plan_sample_size(baseline: float, mde: float, alpha: float = 0.05, power: float = 0.8) -> int:
    treatment = baseline + mde
    mean_rate = (baseline + treatment) / 2
    null_se = math.sqrt(2 * mean_rate * (1 - mean_rate))
    alt_se = math.sqrt(baseline * (1 - baseline) + treatment * (1 - treatment))
    return math.ceil(((norm.ppf(1 - alpha / 2) * null_se + norm.ppf(power) * alt_se) / mde) ** 2)


def analyze(data: Path) -> dict:
    checksum = verify(data)
    pre_assignment = {arm: [] for arm in EXPECTED}
    spend = {arm: [] for arm in EXPECTED}
    with data.open(newline="") as stream, sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.execute("""
            CREATE TABLE assignment (
                segment TEXT NOT NULL, visit INTEGER NOT NULL,
                conversion INTEGER NOT NULL, spend REAL NOT NULL
            )
        """)
        assignments = []
        for row in csv.DictReader(stream):
            segment = row["segment"]
            visit, purchase, revenue = int(row["visit"]), int(row["conversion"]), float(row["spend"])
            if (segment not in EXPECTED or visit not in (0, 1) or purchase not in (0, 1)
                    or purchase > visit or not math.isfinite(revenue) or revenue < 0
                    or bool(revenue) != bool(purchase)):
                raise ValueError("Invalid group, outcome or amount in experiment data")
            assignments.append((segment, visit, purchase, revenue))
            pre_assignment[segment].append([float(row[field]) for field in HISTORY])
            spend[segment].append(revenue)
        db.executemany("INSERT INTO assignment VALUES (?, ?, ?, ?)", assignments)
        sql_path = Path(__file__).with_name("metrics.sql")
        groups = {g["segment"]: dict(g) for g in db.execute(sql_path.read_text())}
    actual = {arm: (row["assigned"], row["purchases"]) for arm, row in groups.items()}
    if actual != EXPECTED:
        raise ValueError(f"Assignment audit failed: {actual}")
    distribution = chisquare([groups[arm]["assigned"] for arm in EXPECTED])
    control_features = np.asarray(pre_assignment[CONTROL])
    rng = np.random.default_rng(42)
    control_means = mean_bootstrap(spend[CONTROL], rng)
    contrasts = []
    for arm in ARMS:
        result = compare(groups[arm], groups[CONTROL])
        features = np.asarray(pre_assignment[arm])
        pooled_sd = np.sqrt((features.var(axis=0, ddof=1) + control_features.var(axis=0, ddof=1)) / 2)
        differences = (features.mean(axis=0) - control_features.mean(axis=0)) / pooled_sd
        result["smd_baseline"] = dict(zip(HISTORY, differences.tolist()))
        revenue_changes = mean_bootstrap(spend[arm], rng) - control_means
        result["revenue_ci95_bootstrap"] = np.quantile(revenue_changes, [0.025, 0.975]).tolist()
        contrasts.append(result)
    apply_holm(contrasts)
    baseline = groups[CONTROL]["purchases"] / groups[CONTROL]["assigned"]
    return {
        "source_sha256": checksum,
        "assignments": sum(row["assigned"] for row in groups.values()),
        "srm_p": float(distribution.pvalue),
        "groups": groups,
        "contrasts_to_control": contrasts,
        "next_test": {
            "baseline": baseline, "mde": 0.002, "alpha": 0.05, "power": 0.8,
            "n_per_arm": plan_sample_size(baseline, 0.002),
        },
    }


def save_reports(report: dict, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    (output / "experiment.json").write_text(json.dumps(report, indent=2) + "\n")
    with (output / "groups.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=report["groups"][CONTROL].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(report["groups"].values())
    comparisons = report["contrasts_to_control"]
    fig, axis = plt.subplots(figsize=(8, 3.2), layout="constrained")
    fig.patch.set_facecolor("#f8f6f1")
    axis.set_facecolor("#f8f6f1")
    for y, row in enumerate(reversed(comparisons)):
        mid, (low, high) = row["purchase_difference"], row["purchase_ci95"]
        span = [[100 * (mid - low)], [100 * (high - mid)]]
        axis.errorbar(100 * mid, y, xerr=span, fmt="o", capsize=5,
                      markersize=8, elinewidth=2.2, color="#12635b")
    axis.axvline(0, color="#73828b", linewidth=1)
    axis.set(yticks=[0, 1], yticklabels=["Женский ассортимент", "Мужской ассортимент"],
             ylim=(-0.55, 1.55), xlim=(-0.06, 0.99),
             xlabel="Прирост конверсии относительно контроля, п. п.",
             title="Покупки за 14 дней после назначения рассылки")
    axis.spines[["top", "left", "right"]].set_visible(False)
    axis.tick_params(axis="both", length=0)
    fig.savefig(output / "conversion.png", dpi=170)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("results"))
    args = parser.parse_args()
    report = analyze(args.data_dir / "hillstrom.csv")
    save_reports(report, args.output)
    print(f"Validated {report['assignments']:,} assignments")


if __name__ == "__main__":
    main()
