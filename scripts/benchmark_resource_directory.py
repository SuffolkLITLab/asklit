"""Measure CSV validation and lookup against 3,000 synthetic resource rows.

Run from the repository root: python -m scripts.benchmark_resource_directory
"""

import csv
import io
from statistics import median
from time import perf_counter

from asklit.hosted.resource_directory import HEADERS, parse_csv, run


def fixture():
    sheet = io.StringIO(newline="")
    out = csv.writer(sheet)
    out.writerow(HEADERS)
    for i in range(3000):
        out.writerow([f"Test Town {i // 6}", "legal_aid" if i % 2 else "court_help",
                      f"Synthetic office {i}", f"https://example.org/resources/{i}", "",
                      "Fictional resource for the performance benchmark.", "2026-12-01"])
    return sheet.getvalue().encode("utf-8")


def main():
    csv_bytes = fixture()
    start = perf_counter()
    rows = parse_csv(csv_bytes)
    parse_ms = (perf_counter() - start) * 1000
    assert len(rows) == 3000
    timings = []
    for i in range(300):
        start = perf_counter()
        result = run({"town": f"test town {(i * 173) % 500}", "intent": "court_help"}, rows)
        timings.append((perf_counter() - start) * 1000)
        assert len(result["resources"]) == 3
    timings.sort()
    print(f"3,000 rows; {len(csv_bytes):,} bytes; validate/parse {parse_ms:.2f} ms")
    print(f"300 matched lookups; p50 {median(timings):.2f} ms; p95 {timings[284]:.2f} ms")


if __name__ == "__main__":
    main()
