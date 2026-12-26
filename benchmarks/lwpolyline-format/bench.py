"""Time two source trees with warm workers. See README.md for the commands."""

import argparse
import cProfile
import gc
import hashlib
import io
import json
import os
import pstats
from pathlib import Path
from statistics import median
import subprocess
import sys
import time
import tracemalloc

# Each sample is the mean time for this many calls.
REPEATS = {
    "geo": 3,
    "rebuild": 2,
    "read": 2,
    "empty": 1000,
    "write": 1,
    "one": 1000,
    "four": 500,
    "array": 5,
    "long": 2,
    "generator": 10,
    "append": 600,
    "vb": 5,
}
WORKER = [str(Path(__file__).resolve()), "worker"]


def setup():
    sys.path.insert(0, str(Path.cwd() / "src"))
    os.environ["EZDXF_DISABLE_C_EXT"] = "1"
    import ezdxf
    import numpy as np
    from ezdxf.addons import geo
    from ezdxf.entities import LWPolyline

    assert not ezdxf.options.use_c_ext
    assert Path(ezdxf.__file__).resolve().is_relative_to(Path.cwd() / "src")
    ezdxf.options.write_fixed_meta_data_for_testing = True
    data = Path("integration_tests/mapbox-test-data/water-huge.json").read_bytes()
    rings = json.loads(data)
    proxy = geo.GeoProxy.parse(dict(type="Polygon", coordinates=rings))

    sample = Path("examples/addons/drawing/data/usa.dxf")
    doc = ezdxf.readfile(sample)
    originals = list(doc.modelspace().query("LWPOLYLINE"))
    vertices = [(line.get_points(), line.closed) for line in originals]

    def rebuild():
        result = []
        for points, closed in vertices:
            line = LWPolyline.new()
            line.set_points(points)
            line.closed = closed
            result.append(line)
        return result

    def read():
        return [line.get_points() for line in originals]

    def convert():
        return list(proxy.to_dxf_entities(polygon=geo.PolygonConversion.POLYLINE))

    def write():
        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        for points, closed in vertices:
            msp.add_lwpolyline(points, close=closed)
        stream = io.StringIO()
        doc.write(stream)
        return stream.getvalue()

    def make(points, fmt="xyseb"):
        line = LWPolyline.new()
        line.append_points(points, format=fmt)
        return line

    def append():
        line = LWPolyline.new()
        for point in few:
            line.append(point)
        return line

    one = [(1, 2)]
    few = [(0, 0), (1, 0), (1, 1), (0, 1)]
    many = tuple((i, i % 13) for i in range(16384))
    middle = many[:1024]
    arr = np.array(many[:2048], dtype=np.float64)
    vb = [(p, 0.125 if i % 2 else -0.25) for i, p in enumerate(many[:2048])]
    cases = {
        "rebuild": rebuild,
        "read": read,
        "vb": lambda: make(vb, "v,b"),
        "empty": lambda: make([]),
        "geo": convert,
        "write": write,
        "one": lambda: make(one),
        "four": lambda: make(few),
        "array": lambda: make(arr),
        "long": lambda: make(many),
        "generator": lambda: make(iter(middle)),
        "append": append,
    }
    info = dict(
        python=sys.version,
        numpy=np.__version__,
        ezdxf=ezdxf.__version__,
        usa_lines=len(vertices),
        usa_vertices=sum(len(v) for v, _ in vertices),
        usa_sha256=hashlib.sha256(sample.read_bytes()).hexdigest(),
        rings=len(rings),
        vertices=sum(map(len, rings)),
        longest=max(map(len, rings)),
        fixture_sha256=hashlib.sha256(data).hexdigest(),
    )
    return cases, info


def measure(fn, n):
    gc.collect()
    gc.disable()
    try:
        start = time.perf_counter_ns()
        for _ in range(n):
            fn()
        return (time.perf_counter_ns() - start) / n / 1e6
    finally:
        gc.enable()


def peak(fn):
    gc.collect()
    tracemalloc.start()
    result = fn()
    total = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    del result
    return total


def check(cases):
    from ezdxf.lldxf.packedtags import VertexArray
    from ezdxf.lldxf.tagwriter import TagCollector

    counts = {}
    parses = {}
    summary = {}
    for name, fn in cases.items():
        prof = cProfile.Profile()
        result = prof.runcall(fn)
        counts[name] = sum(
            e.callcount
            for e in prof.getstats()
            if e.code == VertexArray.extend.__code__
        )
        # On CPython, each format parse calls str.lower once. Count only
        # calls directly inside the old and new format parsing functions.

        stats = pstats.Stats(prof).stats
        parses[name] = sum(
            caller_stats[0]
            for (_, _, op), (_, _, _, _, callers) in stats.items()
            if op == "<method 'lower' of 'str' objects>"
            for (filename, _, caller), caller_stats in callers.items()
            if filename.endswith("lwpolyline.py")
            and caller in ("compile_array", "_point_indices")
        )
        if name == "read":
            raw = repr(result).encode()
        elif isinstance(result, str):
            raw = result.encode()
        else:
            lines = result if isinstance(result, list) else [result]
            raw = repr([list(TagCollector.dxftags(p)) for p in lines]).encode()
        summary[name] = hashlib.sha256(raw).hexdigest()
    return dict(extend_calls=counts, format_parses=parses, sha256=summary)


def worker():
    cases, info = setup()
    print(json.dumps(info), flush=True)
    for line in sys.stdin:
        command = line.strip()
        if command == "check":
            value = check(cases)
        elif command == "peak":
            value = {k: [peak(fn) for _ in range(3)] for k, fn in cases.items()}
        else:
            value = measure(cases[command], REPEATS[command])
        print(json.dumps(value), flush=True)


def request(p, name):
    print(name, file=p.stdin, flush=True)
    return json.loads(p.stdout.readline())


def run(base, patch, out, reverse=False, rounds=12):
    paths = dict(base=base, patch=patch)
    order = list(paths)
    if reverse:
        order.reverse()
    # A stable hash seed fixes the order of DXF CLASS records across workers.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(PYTHONHASHSEED="0", OPENBLAS_NUM_THREADS="1")
    workers = {}
    try:
        info = {}
        for name in order:
            p = subprocess.Popen(
                [sys.executable, "-s", "-P", "-B", "-X", "utf8", *WORKER],
                cwd=paths[name],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                encoding="utf8",
                env=env,
            )
            workers[name] = p
            info[name] = json.loads(p.stdout.readline())
        assert info["base"] == info["patch"]
        checks = {k: request(workers[k], "check") for k in order}
        assert checks["base"]["sha256"] == checks["patch"]["sha256"], checks
        record = dict(
            environment=info["base"],
            checks=checks,
            calls=REPEATS,
            first=order[0],
            warmups=2,
            ms={},
        )
        for case in REPEATS:
            samples = {k: [] for k in order}
            for i in range(-2, rounds):
                for k in (order if i % 2 == 0 else order[::-1]):
                    ms = request(workers[k], case)
                    if i >= 0:
                        samples[k].append(ms)
            record["ms"][case] = samples
            print(case, *(round(median(samples[k]), 6) for k in paths), flush=True)
        record["peak_bytes"] = {k: request(workers[k], "peak") for k in order}
        Path(out).write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")
    finally:
        for p in workers.values():
            p.stdin.close()
            p.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    elif sys.argv[1:2] == ["example"]:
        cases, _ = setup()
        Path(sys.argv[2]).write_text(cases["write"](), encoding="utf8")
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("base")
        parser.add_argument("patch")
        parser.add_argument("out")
        parser.add_argument("--reverse", action="store_true")
        run(**vars(parser.parse_args()))
