# Building lightweight polylines in ezdxf

24 December 2026 · [Baseline](https://github.com/mozman/ezdxf/commit/fa28efeb36133aadf3026b1ad9dade1741269eb9) · [Change](https://github.com/plumspace/ezdxf/commit/2af09d2d97589868d803583925ea20b8f862bffb)

An [antenna design tool](https://github.com/SnirNehemia/antenna-generation-python/blob/e5e2aadc34ab3f445ef7e5080632ed2ef2a97c96/main.py#L145-L157) exports polygons with `GeoProxy.to_dxf_entities(polygon=2)`. This experiment exercises the same API with the [water-huge fixture](https://github.com/mozman/ezdxf/blob/fa28efeb36133aadf3026b1ad9dade1741269eb9/integration_tests/mapbox-test-data/water-huge.json) from ezdxf. It measures this workload only. No third-party application was timed.

The polygon has 193 rings and 5,667 vertices. The longest ring has 4,603 vertices. The baseline calls `VertexArray.extend` 5,667 times and copies the preceding rows on each growth of a nonempty array. The change compiles each point as before, collects the five doubles per point in a temporary buffer and extends once per ring. The profiler counted 193 calls. Lists, tuples and NumPy arrays with at least two points take this path. Iterators still append one point at a time so they can read the current polyline between yields. A failed conversion retains the valid prefix.

## Results

Each timing is the median of 24 samples in milliseconds. The number after ± is the median absolute deviation. Change compares the two medians. Peak is the median of six separate tracemalloc peaks in bytes per version.

| Workload | Base ms | Change ms | Time change | Peak bytes, base → change |
| --- | ---: | ---: | ---: | ---: |
| Convert 193 rings | 31.162 ± 1.986 | 9.938 ± 0.736 | −68.1% | 375,200 → 380,241 |
| New drawing, convert, add entities and write to memory | 60.703 ± 3.267 | 39.671 ± 1.522 | −34.6% | 1,626,070 → 1,626,038 |
| List, one point | 0.00776 ± 0.00043 | 0.00803 ± 0.00031 | +3.5% | 2,145 → 2,145 |
| List, four points | 0.01993 ± 0.00196 | 0.01271 ± 0.00101 | −36.2% | 2,160 → 2,249 |
| NumPy array, 2,048 points | 11.193 ± 0.959 | 3.854 ± 0.455 | −65.6% | 165,616 → 169,161 |
| Tuple, 16,384 points | 192.049 ± 19.466 | 23.202 ± 3.783 | −87.9% | 1,312,424 → 1,335,321 |
| Iterator, 1,024 points | 4.491 ± 0.295 | 4.550 ± 0.520 | +1.3% | 83,624 → 83,624 |
| Four separate calls to append | 0.02141 ± 0.00370 | 0.02083 ± 0.00319 | −2.7% | 2,160 → 2,160 |

Conversion took 67.6% and 69.3% less time in the two runs. The drawing and write case took 34.2% and 36.5% less. Single-point times rose 6.4% and 0.2%. Iterator times changed by −2.1% and +8.0%. Small differences are within the spread of the samples. The machine was shared and elapsed times varied between runs. The temporary buffer adds memory proportional to batch size. The peak for conversion rose by 5,041 bytes. Tracemalloc does not measure total process memory.

## Method and checks

- Windows x64 build 26300, Ryzen 5 7600, CPython 3.11.9, NumPy 2.4.6, ezdxf 1.5.0b1 from source with C extensions disabled. Each run used two resident processes in separate worktrees. The local launcher restricted file access and network use and redirected the user cache.
- Two warm-up pairs per case, then 12 alternating pairs. The second run starts in the opposite order. One worker runs at a time. Each sample averages the number of calls under `calls` in [forward.json](forward.json) or [reverse.json](reverse.json). Collection runs before the timer. Cyclic GC is off during each timed block. Memory tracing and profiling run separately.
- All cases include entity creation. The two map cases start with a parsed GeoProxy. The write case includes document setup and DXF serialization to StringIO. Import, input preparation, JSON parsing and disk I/O are outside the timer. Other inputs are synthetic.
- The workers compare exported tags and the full serialized drawing. Fixed metadata and a shared hash seed keep dates, GUIDs and the order of DXF CLASS records stable. With random seeds even two baseline processes can emit those records in different orders.
- [verify.py](verify.py) checks 1,120 combinations against individual appends in each worktree, including custom formats, existing rows, replacement, empty input and partial failures. It writes and reopens the drawing and checks all 193 rings against the input. Both worktrees produced the [same digest](verify.json).
- The new regression test observed two extensions instead of one on the baseline. The changed tree passed 142 focused tests and 9,408 tests across `tests integration_tests` with 134 skips and two warnings. Skips include optional packages, C extensions and missing external drawings. The local CLI launcher called the checkout's `ezdxf.__main__.main`. Mypy passed for 344 source files. Black passed on the changed lines. Whole-file formatting still flags unrelated pre-existing lines.

## Reproduce

Use Python 3.11 in a fresh environment. Run these commands in a directory that contains this folder's scripts. The input stays in the upstream checkout. The example command writes a new DXF for inspection.

```sh
python -m pip install numpy==2.4.6 pyparsing==3.3.4 typing_extensions==4.16.0 fonttools==4.69.1
git clone --no-checkout --branch codex/batch-lwpolyline-points https://github.com/plumspace/ezdxf.git patch
git -C patch checkout --detach 2af09d2d97589868d803583925ea20b8f862bffb
git -C patch worktree add --detach ../base fa28efeb36133aadf3026b1ad9dade1741269eb9
python bench.py base patch local-forward.json
python bench.py base patch local-reverse.json --reverse
python summarize.py local-forward.json local-reverse.json
(cd base && python ../verify.py)
(cd patch && python ../verify.py)
(cd patch && python ../bench.py example ../water.dxf)
```

For a focused test run on a POSIX shell, use the same environment and run the following commands.

```sh
python -m pip install pytest==9.2.0 Pillow==13.0.0 shapely==2.2.0
cd patch
PYTHONPATH=src EZDXF_DISABLE_C_EXT=1 python -m pytest -q tests/test_02_dxf_graphics/test_220_lwpolyline*.py tests/test_08_addons/test_813_geo_interface.py integration_tests/test_geo.py integration_tests/test_polyline_entity.py
```

OpenAI Codex assisted with the implementation, tests, measurements and this report.
