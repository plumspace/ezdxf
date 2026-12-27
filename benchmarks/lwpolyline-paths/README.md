# Extracting contours from DXF polylines

[Discussion #901](https://github.com/mozman/ezdxf/discussions/901) shows a user flattening paths before polygon analysis. The user asked about intersections. I noticed the allocation while examining the conversion code. Codex assisted with the investigation, implementation, tests and measurements.

The [sample drawing](https://github.com/mozman/ezdxf/blob/f6c3a9dc7c6a41309945a6a0c0b0e5df1b5da2df/examples/addons/drawing/data/usa.dxf) has 59 lightweight polylines with 5,650 vertices and no bulges. The original converter calls `format_point` 5,650 times. It builds one list per entity. The change reads x, y and bulge as the path builder consumes each vertex.

- [Base](https://github.com/mozman/ezdxf/commit/f6c3a9dc7c6a41309945a6a0c0b0e5df1b5da2df)
- [Change and regression test](https://github.com/plumspace/ezdxf/commit/f45ac2e9627656c4bbd53b1bdeccd304691d2b2b)

## Measurements

Median wall time per operation in milliseconds. The last column counts pairs in which the change took less time.

| Operation | Base | Change | Pairs |
| --- | ---: | ---: | ---: |
| Build paths, flatten at distance 0.01 and collect Vec2 lists | 14.162 | 9.349 | 24/24 |
| Read the warm file, select the polylines and extract the same contours | 38.654 | 34.036 | 24/24 |
| Build all 59 paths only | 11.396 | 6.596 | 24/24 |
| One synthetic 12,000-vertex polyline | 22.910 | 12.982 | 24/24 |
| Two vertices | 0.00983 | 0.00802 | 23/24 |
| No vertices | 0.00587 | 0.00591 | 13/24 |
| 24 curved segments | 2.000 | 1.975 | 20/24 |
| Unchanged LINE conversion | 0.000986 | 0.000980 | 14/24 |

The map extraction took 34.0% less time. Including file loading reduced the gain to 11.9% (about 12%). These timings stop before polygon intersection or rendering. The empty case had a slightly higher median, within the observed variation. Curved paths gained little.

Median peak traced allocations for map extraction fell from 818,424 to 610,360 bytes. The two-point and empty cases used 123 and 523 more bytes respectively. These are separate `tracemalloc` runs with the output alive, six samples per version. They measure Python allocations, not total process memory.

## Reproduce

Windows 11 Pro build 26300, Ryzen 5 7600, CPython 3.11.9, NumPy 2.4.6. Both workers use source trees with C extensions disabled and one OpenBLAS thread. Compiled builds may behave differently. Use a clean Python 3.11 environment in a new folder.

```sh
git clone --single-branch --branch bench/lwpolyline-paths https://github.com/plumspace/ezdxf.git evidence
git -C evidence worktree add --detach ../base f6c3a9dc7c6a41309945a6a0c0b0e5df1b5da2df
git -C evidence worktree add --detach ../patch f45ac2e9627656c4bbd53b1bdeccd304691d2b2b
python -m pip install numpy==2.4.6 fonttools==4.69.1 pyparsing==3.3.4 typing-extensions==4.16.0
python evidence/benchmarks/lwpolyline-paths/measure.py base patch forward.json
python evidence/benchmarks/lwpolyline-paths/measure.py base patch reverse.json --reverse
python evidence/benchmarks/lwpolyline-paths/measure.py summary forward.json reverse.json
```

Each run uses two fresh worker processes and two warm-up pairs. The workers alternate order across 12 measured pairs per case. The second run reverses the starting order. Garbage collection runs before each batch and is disabled during timing. The original workers ran under an additional local filesystem and network guard. [Forward samples](forward.json) and [reverse samples](reverse.json) contain pairs in base, patch order. See [the summary](summary.txt) for median absolute deviations and peak allocations. To inspect call counts, run [profile_paths.py](profile_paths.py) from each checkout.

Both workers produced the same digest for 639 paths and the extracted map coordinates. The check covers command codes, control points, endpoints, closure and flattened vertices. Cases include nonzero widths, signed and near-zero bulges, duplicate points, tilted normals and elevation. The source vertex array stayed unchanged. The test uses standard LWPolyline objects. Subclasses overriding iteration or get_points may behave differently.

On the patch, 198 focused tests passed. The full tests and integration_tests run passed 11,121 tests and skipped 136. An existing matrix warning also occurs on the base. Black passed for both edited files. The converter passed a focused mypy check. Full mypy 2.5.0 reported the same two NumPy type errors on both revisions in linalg.py at lines 689 and 974.
