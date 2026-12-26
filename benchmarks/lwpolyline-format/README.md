# Resolve the vertex format once per polyline

26 December 2026 · [Baseline](https://github.com/mozman/ezdxf/commit/43c7cd229438c59fb7ce5516283a25af81399e87) · [Change](https://github.com/plumspace/ezdxf/commit/4a55aec5cfa7a8cf3e9b31792d80906d8163505d)

The [review of #1552](https://github.com/mozman/ezdxf/pull/1552#pullrequestreview-6492750219) identified repeated format parsing inside `LWPolyline.append_points()`. The baseline already includes the batching change from #1552. The new experiment measures the additional benefit of resolving the coordinate, width and bulge positions once for a nonempty call. No format information is shared between calls. Iterators still see each vertex before they yield the next one.

## What changed

Rebuilding the 59 polylines in [usa.dxf](https://github.com/mozman/ezdxf/blob/43c7cd229438c59fb7ce5516283a25af81399e87/examples/addons/drawing/data/usa.dxf) from 5,650 vertices took **7.93 → 4.45 ms**. The profiler counted 5,650 → 59 format parses. Rebuilding was faster in all 24 pairs. In a fresh drawing that also included modelspace insertion and DXF writing to memory, time fell from **30.78 to 27.25 ms** in the pooled medians. The change was faster in 23 of 24 pairs.

The separate GeoProxy case converts [water-huge.json](https://github.com/mozman/ezdxf/blob/43c7cd229438c59fb7ce5516283a25af81399e87/integration_tests/mapbox-test-data/water-huge.json) to 193 polylines. It exercises the same API as this [polygon export example](https://github.com/SnirNehemia/antenna-generation-python/blob/e5e2aadc34ab3f445ef7e5080632ed2ef2a97c96/main.py#L145-L157). The fixture has 5,667 vertices. The profiler counted 193 format parses after the change. Only the library was timed.

## Measurements

Milliseconds per call, median ± median absolute deviation. The percentage compares pooled medians. Peak columns show median traced bytes across six extra calls per version.

| Case | Base ms | Patch ms | Change | Peak bytes, base → patch |
| --- | ---: | ---: | ---: | ---: |
| Rebuild USA polylines with set_points | 7.929 ± 0.125 | 4.452 ± 0.064 | −43.8% | 277,513 → 277,577 |
| New drawing through StringIO output | 30.777 ± 0.711 | 27.246 ± 0.782 | −11.5% | 1,363,024 → 1,363,024 |
| Read existing USA vertices with get_points | 6.809 ± 0.192 | 6.911 ± 0.259 | +1.5% | 1,184,814 → 1,184,814 |
| GeoProxy, water rings | 7.524 ± 0.051 | 5.490 ± 0.073 | −27.0% | 380,401 → 380,433 |
| Empty list | 0.00384 ± 0.00008 | 0.00391 ± 0.00011 | +2.0% | 2,369 → 2,369 |
| One point | 0.00636 ± 0.00025 | 0.00617 ± 0.00029 | −2.9% | 2,313 → 2,313 |
| Four points | 0.00980 ± 0.00036 | 0.00867 ± 0.00033 | −11.6% | 2,409 → 2,473 |
| Four individual append calls | 0.01419 ± 0.00012 | 0.01429 ± 0.00034 | +0.7% | 2,320 → 2,320 |
| Array, 2,048 points | 3.036 ± 0.130 | 2.170 ± 0.139 | −28.5% | 169,321 → 169,385 |
| Tuple, 16,384 points | 16.862 ± 0.543 | 9.535 ± 0.297 | −43.4% | 1,335,481 → 1,335,545 |
| Iterator, 1,024 points | 3.324 ± 0.066 | 2.677 ± 0.052 | −19.5% | 83,784 → 83,848 |
| Vector and bulge pairs, 2,048 points | 3.365 ± 0.046 | 2.676 ± 0.052 | −20.5% | 169,321 → 169,353 |

Rebuild time fell 43.8% and 43.7% in the two independent runs. Writing took 11.4% and 10.9% less time. Empty input and individual appends showed small slowdowns. The read-only control never calls the changed parser. Its median rose 1.1% in the first run and 12.7% in the second, so small timing changes need caution. Tracemalloc tracks allocations and does not measure total process memory. These results apply to this machine and the tested Python implementation.

## Method and validation

- Windows x64 build 26300, AMD Ryzen 5 7600, CPython 3.11.9, NumPy 2.4.6. Both trees used ezdxf 1.5.0b1 with C extensions disabled. Local workers ran with a restricted environment, file access and network access.
- [Forward](forward.json) and [reverse](reverse.json) used fresh process pairs. Each case had two warm-up pairs and 12 timed pairs, alternating AB and BA. The second run started in the opposite order. Only one worker timed a call at a time. Each sample averages the number of repetitions in the JSON field `calls`. Cyclic GC ran before each sample and was disabled inside the timed block.
- Input loading, JSON parsing, extracting the original coordinates and disk I/O are outside the timer. Each build includes entity creation and format setup. The USA cases preserve the vertex components and closed flag. They do not copy unrelated drawing attributes. The small and scaling cases use generated data.
- Profiling and memory checks are separate from timing. The profiler counts calls to `str.lower` directly from the old and new format parsers. The workers compared hashes of exported tags, read results and full serialized DXF text. Fixed metadata and a shared hash seed stabilize serialization.
- [verify.py](verify.py) compared batches against individual appends, with partial failures, repeated and unknown codes, mixed case, vectors, short rows, existing points and replacement. Both trees produced the [same digest](verify.json) for 2,144 cases and DXF write/read checks of the 59 USA polylines and 193 water rings.
- Local tests passed for 157 focused cases. The full suite had 10,525 passes, 134 skips and one warning. Skips included optional dependencies, compiled extensions and external files. The matrix warning also occurred in the baseline test for non-finite directions. The local CLI launcher used the source tree's `ezdxf.__main__.main`. Mypy 2.5.0 passed on 342 files and Black 26.12.0 passed on both changed files.

## Reproduce

Run in this directory with a fresh Python 3.11 environment. The fixture files come from the corresponding checkout. Use a POSIX shell for the test command.

```sh
python -m pip install numpy==2.4.6 pyparsing==3.3.4 typing_extensions==4.16.0 fonttools==4.69.1
git clone --no-checkout --branch codex/lwpolyline-format https://github.com/plumspace/ezdxf.git patch
git -C patch checkout --detach 4a55aec5cfa7a8cf3e9b31792d80906d8163505d
git -C patch worktree add --detach ../base 43c7cd229438c59fb7ce5516283a25af81399e87
python bench.py base patch local-forward.json
python bench.py base patch local-reverse.json --reverse
python summarize.py local-forward.json local-reverse.json
(cd base && python ../verify.py)
(cd patch && python ../verify.py)
(cd patch && python ../bench.py example ../usa-rebuilt.dxf)
python -m pip install pytest==9.2.0 Pillow==13.0.0 shapely==2.2.0
cd patch
PYTHONPATH=src EZDXF_DISABLE_C_EXT=1 python -m pytest -q tests/test_02_dxf_graphics/test_220_lwpolyline*.py tests/test_08_addons/test_813_geo_interface.py integration_tests/test_geo.py integration_tests/test_polyline_entity.py
```

OpenAI Codex assisted with the implementation, tests, experiments and report.
