"""Compare each batch to the public point-by-point API in one source tree."""

import hashlib
import io
import json
import os
from pathlib import Path
import random
import sys

sys.path.insert(0, str(Path.cwd() / "src"))
os.environ["EZDXF_DISABLE_C_EXT"] = "1"
import ezdxf
from ezdxf.addons import geo
from ezdxf.entities import LWPolyline
from ezdxf.lldxf.tagwriter import TagCollector
import numpy as np

assert Path(ezdxf.__file__).resolve().is_relative_to(Path.cwd() / "src")
rng = random.Random(2468)
digest = hashlib.sha256()
count = 0


def run(points, fmt, initial, replace, batch):
    line = LWPolyline.new()
    for point in initial:
        line.append(point)
    error = None
    try:
        if batch:
            method = line.set_points if replace else line.append_points
            method(points, format=fmt)
        else:
            if replace:
                line.clear()
            for p in points:
                line.append(p, format=fmt)
    except (TypeError, ValueError, IndexError) as e:
        error = (type(e).__name__, str(e))
    tags = TagCollector.dxftags(line)
    return error, line.lwpoints.values.tobytes(), repr(list(tags))


def check(factory, fmt, initial, replace):
    global count
    expected = run(factory(), fmt, initial, replace, False)
    actual = run(factory(), fmt, initial, replace, True)
    assert expected == actual, (fmt, count)
    digest.update(repr(actual).encode())
    count += 1


for n in (0, 1, 2, 3, 5, 16, 64, 101):
    rows = [[rng.uniform(-10, 10) for _ in range(5)] for _ in range(n)]
    for initial in ([], [(1, 2, 3, 4, -0.25)]):
        for replace in (True, False):
            for fmt in ("xy", "xyseb", "XYB", "yeXsb", "x_y", "", "yyxx"):
                for converter in (list, tuple, iter, np.asarray):
                    check(lambda: converter(rows), fmt, initial, replace)
            for fmt in ("vb", "VseB"):
                check(lambda: [(p[:3], *p[2:]) for p in rows], fmt, initial, replace)
            for fmt in ("xyseb", "xyb"):
                check(
                    lambda: [p[: i % 6] for i, p in enumerate(rows)],
                    fmt,
                    initial,
                    replace,
                )
            for pos in (0, n // 2, n):
                check(
                    lambda: rows[:pos] + [("bad", 1)] + rows[pos:],
                    "xy",
                    initial,
                    replace,
                )

# Repeated indices, v followed by scalar overrides, changing row lengths
# and position-dependent failures. Compare aggregate output across trees.
for _ in range(256):
    fmt = "".join(rng.choices("xYvVsEB,?_", k=rng.randrange(1, 14)))
    codes = [c for c in fmt.lower() if c in "xysebv"]
    points = []
    for i in range(rng.randrange(2, 10)):
        values = [
            (rng.random(), rng.random(), -1.0) if c == "v" else rng.random()
            for c in codes
        ]
        if values and i % 3 == 0:
            values.pop()
        points.append(values)
    for factory in (list, iter):
        check(lambda: factory(points), fmt, [(1, 2)], False)
        check(lambda: factory(points), fmt, [], True)

sample = Path("examples/addons/drawing/data/usa.dxf")
source = list(ezdxf.readfile(sample).modelspace().query("LWPOLYLINE"))
rebuilt = ezdxf.new("R2010")
for entity in source:
    rebuilt.modelspace().add_lwpolyline(entity.get_points(), close=entity.closed)
stream = io.StringIO()
rebuilt.write(stream)
stream.seek(0)
new = list(ezdxf.read(stream).modelspace())
assert len(new) == len(source)
for first, second in zip(source, new):
    assert first.closed == second.closed
    assert first.get_points() == second.get_points()
    digest.update(second.lwpoints.values.tobytes())

rings = json.loads(
    Path("integration_tests/mapbox-test-data/water-huge.json").read_bytes()
)
proxy = geo.GeoProxy.parse(dict(type="Polygon", coordinates=rings))
doc = ezdxf.new("R2010")
for entity in proxy.to_dxf_entities(polygon=geo.PolygonConversion.POLYLINE):
    doc.modelspace().add_entity(entity)
stream = io.StringIO()
doc.write(stream)
stream.seek(0)
lines = list(ezdxf.read(stream).modelspace())
assert len(lines) == len(rings)
for line, ring in zip(lines, rings):
    assert line.dxftype() == "LWPOLYLINE"
    assert line.get_points("xy") == list(map(tuple, ring))
    digest.update(line.lwpoints.values.tobytes())
print(
    json.dumps(
        dict(
            cases=count,
            usa_lines=len(source),
            water_rings=len(lines),
            sha256=digest.hexdigest(),
        )
    )
)
