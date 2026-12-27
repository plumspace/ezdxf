"""Measure make_path in two ezdxf trees. Python 3.11, no installed ezdxf needed."""

import gc
import hashlib
import itertools
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import tracemalloc

WORKER = [str(Path(__file__).resolve()), "worker"]
BATCH = {
    "flatten": 2,
    "read_flatten": 1,
    "convert": 2,
    "long": 1,
    "two": 1500,
    "empty": 2000,
    "curves": 10,
    "line_control": 2500,
}
SAMPLE = Path("examples/addons/drawing/data/usa.dxf")


def worker():
    sys.path.insert(0, str(Path("src").resolve()))
    import ezdxf
    import numpy
    from ezdxf.entities import LWPolyline, Line
    from ezdxf.math import Vec2
    from ezdxf.path import make_path

    assert Path(ezdxf.__file__).resolve().is_relative_to(Path.cwd() / "src")
    assert not ezdxf.acc.USE_C_EXT

    def lines():
        return list(ezdxf.readfile(SAMPLE).modelspace().query("LWPOLYLINE"))

    original = lines()
    assert len(original) == 59 and sum(map(len, original)) == 5650

    def extract(polylines):
        return [Vec2.list(make_path(e).flattening(0.01)) for e in polylines]

    def poly(points, close=False, normal=(0, 0, 1), height=0):
        e = LWPolyline.new(dxfattribs={"extrusion": normal, "elevation": height})
        e.append_points(points)
        e.closed = close
        return e

    long_line = poly([(i, i % 71, 0, 0, 0) for i in range(12000)])
    tiny = poly([(0, 0, 0, 0, 0), (1, 2, 0, 0, 0)])
    empty = poly([])
    curved = poly([(i, i % 2, 3, 4, (-1) ** i * 0.5) for i in range(24)], True)
    control = Line.new(dxfattribs={"start": (1, 2), "end": (3, 4)})
    cases = dict(
        flatten=lambda: extract(original),
        read_flatten=lambda: extract(lines()),
        convert=lambda: [make_path(p) for p in original],
        long=lambda: make_path(long_line),
        two=lambda: make_path(tiny),
        empty=lambda: make_path(empty),
        curves=lambda: make_path(curved),
        line_control=lambda: make_path(control),
    )

    def check():
        digest = hashlib.sha256()
        count = 0

        def update(obj):
            digest.update(
                json.dumps(obj, separators=(",", ":"), allow_nan=False).encode()
            )
            digest.update(b"\n")

        def path(e, segments):
            nonlocal count
            before = e.lwpoints.values.tobytes()
            a = make_path(e, segments=segments)
            assert before == e.lwpoints.values.tobytes()
            update(
                [
                    tuple(a.start),
                    tuple(a.end),
                    a.is_closed,
                    a.command_codes(),
                    list(map(tuple, a.control_vertices())),
                    list(map(tuple, a.flattening(0.01))),
                ]
            )
            count += 1

        for e in original + [tiny, long_line, empty, curved]:
            path(e, 1)
        update([list(map(tuple, pts)) for pts in extract(original)])
        for size, closed, normal, height, bulge, segments in itertools.product(
            (0, 1, 2, 6),
            (False, True),
            ((0, 0, 1), (0, 0, -1), (2, 1, 3)),
            (0, 7.25),
            (0, -1, 1, -0.2, 1e-7, 1e-6),
            (1, 5),
        ):
            pts = [(float(i), i % 2, i + 0.5, i + 1.5, bulge) for i in range(size)]
            if size == 6:
                pts[1] = pts[0]  # zero-length edge
            path(poly(pts, closed, normal, height), segments)
        return dict(
            paths=count,
            sha256=digest.hexdigest(),
            numpy=numpy.__version__,
            python=sys.version.split()[0],
            fixture_vertices=sum(map(len, extract(original))),
        )

    for request in sys.stdin:
        key = request.strip()
        if key == "compare":
            value = check()
        elif key.startswith("peak:"):
            fn = cases[key[5:]]
            gc.collect()
            tracemalloc.start()
            result = fn()
            value = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            del result
        else:
            fn = cases[key]
            loops = BATCH[key]
            gc.collect()
            gc.disable()
            try:
                start = time.perf_counter_ns()
                for _ in range(loops):
                    fn()
                value = (time.perf_counter_ns() - start) / loops / 1e6
            finally:
                gc.enable()
        print(json.dumps(value), flush=True)


def run(base, patch, destination, reverse=False, rounds=12):
    env = dict(os.environ, EZDXF_DISABLE_C_EXT="1", OPENBLAS_NUM_THREADS="1")
    workers = [
        subprocess.Popen(
            [sys.executable, "-B", "-I", "-X", "utf8", *WORKER],
            cwd=tree,
            env=env,
            text=True,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        for tree in (base, patch)
    ]

    def ask(i, key):
        p = workers[i]
        p.stdin.write(key + "\n")
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    try:
        signatures = [ask(i, "compare") for i in (0, 1)]
        if signatures[0] != signatures[1]:
            raise ValueError(signatures)
        times = {k: [] for k in BATCH}
        for turn in range(-2, rounds):
            for j, key in enumerate(BATCH):
                order = (0, 1) if (turn + j + int(reverse)) % 2 == 0 else (1, 0)
                pair = [None, None]
                for i in order:
                    pair[i] = ask(i, key)
                if turn >= 0:
                    times[key].append(pair)
        peaks = {
            k: [[ask(i, "peak:" + k) for i in (0, 1)] for _ in range(3)]
            for k in ("flatten", "long", "two", "curves", "empty")
        }
        record = dict(
            checks=signatures,
            reverse=reverse,
            batch=BATCH,
            warmups=2,
            milliseconds=times,
            peak_bytes=peaks,
        )
        with open(destination, "x", encoding="utf8") as out:
            json.dump(record, out, indent=2)
            out.write("\n")
    finally:
        for p in workers:
            p.stdin.close()
            if p.wait(timeout=20):
                raise RuntimeError("Worker failed")


def summary(files):
    records = [json.loads(Path(f).read_text(encoding="utf8")) for f in files]
    assert all(r["checks"] == records[0]["checks"] for r in records)
    print(records[0]["checks"][0])
    for kind in ("milliseconds", "peak_bytes"):
        print(kind, "baseline median, MAD, patch median, MAD, % change, wins")
        for key in records[0][kind]:
            pairs = [p for r in records for p in r[kind][key]]

            def stats(values):
                med = statistics.median(values)
                return med, statistics.median(abs(x - med) for x in values)

            (a, da), (b, db) = map(stats, zip(*pairs))
            print(
                f"{key:14s} {a:.7f} {da:.7f} {b:.7f} {db:.7f} {(b/a-1)*100:+.2f}% {sum(y<x for x,y in pairs)}/{len(pairs)}"
            )


if __name__ == "__main__":
    if sys.argv[1] == "worker":
        worker()
    elif sys.argv[1] == "summary":
        summary(sys.argv[2:])
    else:
        run(*sys.argv[1:4], reverse="--reverse" in sys.argv[4:])
