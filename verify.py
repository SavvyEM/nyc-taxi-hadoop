"""Compare the HDFS pipeline's output with the local reference by group."""

import json
import re
import sys
from pathlib import Path


def data(path):
    html = Path(path).read_text(encoding="utf-8")
    match = re.search(r'<script type="application/json" id="dataset">(.+?)</script>', html, re.S)
    if match is None:
        raise ValueError(f"Cannot locate the dataset in {path}.")
    return json.loads(match.group(1))


def indexed(rows):
    return {(r["origin"], r["destination"], r["weekend"], r["hour"]): r for r in rows}


def compare(reference, actual):
    if reference["stats"] != actual["stats"]:
        raise ValueError("Source SHA-256 or dataset counts disagree.")
    if reference["zones"] != actual["zones"]:
        raise ValueError("Zone tables disagree.")

    expected, observed = indexed(reference["metrics"]), indexed(actual["metrics"])
    if len(expected) != len(reference["metrics"]) or len(observed) != len(actual["metrics"]):
        raise ValueError("Duplicate hourly groups.")
    if expected.keys() != observed.keys():
        raise ValueError("Hourly group keys disagree.")

    quantiles = ("p50", "p90", "baseline_p50")
    maxima = dict.fromkeys(quantiles, 0.0)
    for key, ref in expected.items():
        row = observed[key]
        for field in ("count", "baseline_count"):
            if row[field] != ref[field]:
                raise ValueError(f"{field} differs for group {key}.")
        for field in quantiles:
            maxima[field] = max(maxima[field], abs(row[field] - ref[field]))

    print("Source SHA-256, dataset counts, zone table, group keys and group counts match.")
    print(f"Groups compared: {len(expected)}")
    print("Largest absolute differences in approximate percentiles, minutes:")
    for field, difference in maxima.items():
        print(f"  {field}: {difference:.2f}")
    if any(difference > 0 for difference in maxima.values()):
        print("Approximate percentile values differ. Review the reported differences.")
        return 1
    print("All displayed percentile values match.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python verify.py LOCAL_DASHBOARD HADOOP_DASHBOARD")
    raise SystemExit(compare(data(sys.argv[1]), data(sys.argv[2])))
