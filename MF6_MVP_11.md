# MVP-11 — larger models (local development)

Base: reconstructed 9dbe192 + MVP-01–10, corresponding to c8c2b5b. Version remains 0.10.0 beta. No publication.

## Run

From the repository root, overlay the ZIP, then:

```sh
python -m pip install -e '.[test]' --no-deps
python -m pip check
export PV_MF6_EXE="$(command -v mf6)"
git diff --check
bash scripts/run_mvp11_checks.sh
```

The script generates synthetic binary data (no solver needed for benchmark), requires FloPy CBC comparison, records JSON and logs in a temporary directory, runs targeted tests and full regression. Existing solver tests need mf6 on PATH. Expected new tests: 19 numerical/reader/benchmark + 4 GUI/geometry. Expected full regression on the same environment: 651 passed, 23 skipped, 0 failed. These are targets, not a completed full regression.

Standalone benchmark:

```sh
pump-viewer benchmark --sizes 100000 1000000 --steps 8 --cache-mib 32 --require-flopy --strict --output benchmark.json
```

`PV_MVP11_STRICT_BENCH=0` permits collecting timing evidence on slower hardware; it does not waive numerical equality. Each size runs in an isolated subprocess. Benchmark measures binary reader opening/indexing, selected-layer/frame reads, dense CBC reads, process peak RSS and DISV index queries. OS cache is warm; this is not full MFSimulation loading, GUI rendering or solver runtime.

| Target | 100k | 1M |
|---|---:|---:|
| Reader open/index, s | 1.5 | 2.5 |
| Layer p95, s | 0.05 | 0.10 |
| Full frame p95, s | 0.15 | 0.40 |
| CBC layer p95, s | 0.05 | 0.10 |
| Peak RSS, MiB | 384 | 512 |

All binary values must equal the independent eager reference exactly; gross sums checked with tolerance. Local reference run (without FloPy): 100k open 0.00177 s, layer p95 0.112 ms, full frame p95 1.398 ms, CBC p95 0.111 ms, peak RSS 111.57 MiB; 1M open 0.00188 s, layer 0.594 ms, full frame 5.359 ms, CBC 0.381 ms, peak RSS 197.11 MiB. These are illustrative measured results, not promises for another machine. FloPy/PySide6/PyVista/VTK unavailable in development environment.

## Semantics and scope

- HDS and MF6 UCN use indexed record offsets and bounded, copied memory mappings. Classic UCN uses FloPy offsets when unambiguous. Dense CBC layers are mapped directly; sparse CBC uses the existing FloPy/legacy decoder for the selected record, not full-file loading. Zone Budget still needs all relevant edges for the selected time. Files must remain unchanged while open.
- `PV_RESULT_CACHE_MIB=32` is the default per-source cache, `PV_FRAME_CACHE_MIB=64` the per-window numerical frame cache. Oversize entries bypass cache. Neither setting caps process RSS or operating-system page cache. Structured map+3D uses full selected frames; DISV map reads only selected layer. Fixed scale scans and robust percentiles may still need substantial memory.
- Structured MF6 opening and DISV view preparation run in workers with phase progress and cooperative cancellation. Superseded frame requests cancel at safe checkpoints. Calls inside FloPy or Matplotlib may complete before cancellation is observed. VTK rendering and structured geometry creation remain on the GUI thread; there is no guarantee of zero stalls.
- LOD samples original cells, deterministically, without scalar averaging. It is display-only, can leave gaps, and never changes probes, statistics or exports of numerical data. GUI default is approximately 100,000 3D cells (structured per-layer allocation); DISV CLI 3D export defaults to full resolution unless `--lod-cells` is supplied. Structured offscreen export retains full geometry.
- DISV spatial index uses conservative AABB candidates followed by exact polygon predicates. Index created on first probe/section, reused while model remains open. Reload the model if files change.

## Manual Mac checks

Use existing calculated DISV examples. `pump-viewer disv --modflow "$D/refined/mfsim.nam" --gui --lod-cells 25000`. Refresh map, change layer/time, probe and section, open 3D, cancel a pending request, reload. Check the original structured GUI with a known project and close while loading. Build and publish nothing during this cycle.
