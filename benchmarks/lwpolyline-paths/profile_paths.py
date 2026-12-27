"""Run from an ezdxf checkout with src on sys.path."""

import cProfile
import pstats
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path("src").resolve()))

import ezdxf
from ezdxf.math import Vec2
from ezdxf.path import make_path

doc = ezdxf.readfile("examples/addons/drawing/data/usa.dxf")
lines = list(doc.modelspace().query("LWPOLYLINE"))
print(
    "polylines",
    len(lines),
    "vertices",
    sum(map(len, lines)),
    "bulges",
    sum(p.has_arc for p in lines),
)


def extract():
    return [Vec2.list(make_path(e).flattening(0.01)) for e in lines]


tracemalloc.start()
result = extract()
print("peak bytes", tracemalloc.get_traced_memory()[1])
tracemalloc.stop()
print("vertices after flattening", sum(map(len, result)))
for _ in range(4):
    start = time.perf_counter()
    extract()
    print("ms", round((time.perf_counter() - start) * 1000, 3))
prof = cProfile.Profile()
prof.runcall(extract)
pstats.Stats(prof).strip_dirs().sort_stats("cumulative").print_stats(16)
