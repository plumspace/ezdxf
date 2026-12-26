"""Print medians, median absolute deviations and peak bytes for two runs."""

import json
from pathlib import Path
from statistics import median
import sys


def describe(values):
    m = median(values)
    return m, median(abs(v - m) for v in values)


def summarize(a, b):
    assert a["first"] != b["first"]
    assert a["calls"] == b["calls"]
    assert a["environment"] == b["environment"]
    assert a["checks"] == b["checks"]
    for case in a["calls"]:
        results = {}
        peaks = []
        for side in ("base", "patch"):
            samples = a["ms"][case][side] + b["ms"][case][side]
            results[side] = describe(samples)
            peaks.append(
                median(a["peak_bytes"][side][case] + b["peak_bytes"][side][case])
            )
        x, xm = results["base"]
        y, ym = results["patch"]
        print(
            f"{case:10} {x:.6f} ± {xm:.6f} -> {y:.6f} ± {ym:.6f} ms"
            f" {100 * (y / x - 1):+.1f}%  peaks {peaks} bytes"
        )


if __name__ == "__main__":
    files = sys.argv[1:] or ["forward.json", "reverse.json"]
    summarize(*(json.loads(Path(f).read_bytes()) for f in files))
