"""Reconstruct invoice-before-receipt paths from the original BPI 2019 log."""

import argparse
import csv
import json
import statistics
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from pathlib import Path

import matplotlib

from tools.data_sources import ROOT, verify

matplotlib.use("Agg")
import matplotlib.pyplot as plt


CATEGORY = "3-way match, invoice before GR"
INVOICE = "Record Invoice Receipt"
RECEIPT = "Record Goods Receipt"
CLEAR = "Clear Invoice"
RELEASE = "Remove Payment Block"
CANCEL = {"Cancel Goods Receipt", "Cancel Invoice Receipt"}
ACTIVITIES = {INVOICE, RECEIPT, CLEAR, RELEASE, *CANCEL}
EXPECTED = (251_734, 1_595_923)


def traces(path: Path):
    parser = ET.iterparse(path, events=("start", "end"))
    _, root = next(parser)
    if root.tag != "log":
        raise ValueError(f"Unexpected XES root: {root.tag}")
    for action, element in parser:
        if action == "end" and element.tag == "trace":
            yield element
            root.remove(element)


def read_events(nodes: list[ET.Element]) -> list[tuple[datetime, str]]:
    entries = []
    for node in nodes:
        values = {a.attrib["key"]: a.attrib["value"] for a in node}
        entries.append((datetime.fromisoformat(values["time:timestamp"]), values["concept:name"]))
    # Preserve the source order for ties. Time-based flags below use strict comparisons.
    return sorted(entries, key=lambda event: event[0])


def analyze(data: Path) -> dict:
    sha256 = verify(data)
    n_traces = n_events = 0
    labels = Counter()
    cohort = Counter()
    paths = Counter()
    transitions = Counter()
    delays = []
    case_ids = set()
    for trace in traces(data):
        n_traces += 1
        attrs = {a.attrib["key"]: a.attrib["value"] for a in trace if a.tag != "event"}
        nodes = trace.findall("event")
        n_events += len(nodes)
        case_id = attrs["concept:name"]
        if case_id in case_ids:
            raise ValueError(f"Duplicate case identifier at trace {n_traces}")
        case_ids.add(case_id)
        labels[attrs["Item Category"]] += 1
        if attrs["Item Category"] != CATEGORY:
            continue
        if attrs["Goods Receipt"] != "true" or attrs["GR-Based Inv. Verif."] != "false":
            cohort["category_flag_disagreement"] += 1
            continue
        events = read_events(nodes)
        primary_events = [(when, name) for when, name in events if name in ACTIVITIES]
        invoices = [when for when, name in primary_events if name == INVOICE]
        if not invoices:
            cohort["no_invoice"] += 1
            continue

        cohort["has_invoice"] += 1
        receipts = [when for when, name in primary_events if name == RECEIPT]
        clears = [when for when, name in primary_events if name == CLEAR]
        repeated = len(invoices) > 1 or len(receipts) > 1
        reversal = any(name in CANCEL for _, name in primary_events)
        cohort["ambiguous_multiple_or_reversed"] += repeated or reversal
        cohort["block_removed_logged"] += any(name == RELEASE for _, name in primary_events)

        path_names = tuple(name for _, name in primary_events)
        paths[path_names] += 1
        transitions.update(zip(path_names, path_names[1:]))
        if not receipts:
            cohort["receipt_unobserved"] += 1
        elif receipts[0] < invoices[0]:
            cohort["receipt_before_invoice"] += 1
        elif receipts[0] == invoices[0]:
            cohort["receipt_at_invoice_time"] += 1
        else:
            cohort["invoice_before_receipt_observed"] += 1
            delays.append((receipts[0] - invoices[0]).total_seconds() / 3600)

        first_clear_after_invoice = next((time for time in clears if time >= invoices[0]), None)
        if first_clear_after_invoice is not None and (not receipts or first_clear_after_invoice < receipts[0]):
            cohort["clearing_before_any_observed_receipt"] += 1
            if not repeated and not reversal:
                cohort["clearing_signal_single_invoice_no_reversal"] += 1

    receipt_states = ("receipt_unobserved", "receipt_before_invoice", "receipt_at_invoice_time",
                      "invoice_before_receipt_observed")
    if (n_traces, n_events) != EXPECTED:
        raise ValueError(f"Log reconciliation failed: {(n_traces, n_events)}")
    if sum(cohort[key] for key in receipt_states) != cohort["has_invoice"]:
        raise ValueError("Receipt states do not reconcile to the invoice cohort")
    if (cohort["has_invoice"] + cohort["no_invoice"] + cohort["category_flag_disagreement"]
            != labels[CATEGORY]):
        raise ValueError("Invoice cohort does not reconcile to the category population")

    quantiles = statistics.quantiles(delays, n=10, method="inclusive")
    buckets = [
        ("До 24 ч", sum(x <= 24 for x in delays)),
        ("24–72 ч", sum(24 < x <= 72 for x in delays)),
        ("72–168 ч", sum(72 < x <= 168 for x in delays)),
        ("Свыше 168 ч", sum(x > 168 for x in delays)),
    ]
    return {
        "sha256": sha256, "source_cases": n_traces, "source_events": n_events,
        "category": CATEGORY, "category_cases": labels[CATEGORY], "cohort": dict(cohort),
        "receipt_wait_hours": {
            "n": len(delays), "p50": statistics.median(delays), "p90": quantiles[8],
            "buckets": dict(buckets), "over_72_hours": sum(x > 72 for x in delays),
        },
        "variants": [{"activities": p, "cases": n} for p, n in paths.most_common(12)],
        "transitions": [{"from": a, "to": b, "occurrences": n}
                        for (a, b), n in transitions.most_common()],
    }


def save_reports(report: dict, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    (output / "process.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    with (output / "transitions.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["from", "to", "occurrences"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(report["transitions"])

    fig, axis = plt.subplots(figsize=(8, 3.8), layout="constrained")
    fig.patch.set_facecolor("#f8f6f1")
    axis.set_facecolor("#f8f6f1")
    counts = report["receipt_wait_hours"]["buckets"]
    bars = axis.bar(list(counts), list(counts.values()), color=["#12635b", "#238079", "#d18c45", "#b8642f"])
    axis.bar_label(bars, labels=[f"{n:,}".replace(",", " ") for n in counts.values()], padding=4)
    axis.set(title="Время от первого счёта до первой приёмки",
             ylabel="Позиций заказа", ylim=(0, max(counts.values()) * 1.17))
    axis.spines[["top", "right"]].set_visible(False)
    fig.savefig(output / "receipt-wait.png", dpi=170)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("results"))
    args = parser.parse_args()
    report = analyze(args.data_dir / "bpi2019.xes")
    save_reports(report, args.output)
    print(f"Validated {report['source_cases']:,} cases and {report['source_events']:,} events")


if __name__ == "__main__":
    main()
