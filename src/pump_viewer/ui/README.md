# Pump Viewer — Gate 2 / module E


Baseline is optional; without one, **head** mode is available and **Δh is disabled**. NPZ must contain a numeric `natural_heads` 3D array shaped `(nlay,nrow,ncol)` (or `(1,nlay,nrow,ncol)`). A binary baseline is accepted only if the standard MODFLOW HEAD reader recognizes exactly one complete stored frame. The user is asserting that this single frame is their steady background; the application cannot independently prove it represents natural conditions. It is **never** inferred from BAS/`STRT`. Time-varying binary baselines require an explicit frame correspondence and are rejected in E. The initial pumping source uses the PMWIN adapter's discovery (`heads.dat` preferred, then `last_heads.bin`).

Both views show only a frame that has finished loading; slider position can temporarily differ from displayed TOTIM while reading. Frame requests use one worker for thread-safe access to module B's shared seek/read file handle. `ScaleScanner` runs on that same pool and uses module D's masks, preserving negative Δh. Until the complete fixed scale exists, the Δh color field is **not rendered**, rather than inventing a temporary range. This can delay a requested frame while a large scan is running, although the GUI event loop remains responsive.

Map cell colors and selections correspond to MODFLOW row 0 at the north edge; 3D color sampling uses original `source_cell_id` after extracting mesh surfaces and fixed quadrant removal. The visible 3D geometry is geological top/bottom geometry, **not** a water table. The map and the 3D block are permanent for routine time switching; cutaway toggle explicitly rebuilds the 3D surface, and changing VE alters only display coordinates. The cutaway removes the northeastern quadrant in local model coordinates; it does not use destructive VTK booleans. Corner elevations are averaged from adjacent cell values for a continuous geological display; this is a visualization convention, not new hydrologic data.

Export map or block PNG through the toolbar. A screenshot gets a metadata banner, the scene's VTK scalar legend and, for the map, a physical scale bar and north indicator. A `*.png.json` file beside the PNG records exact TOTIM, mode, layer, color limits and source-file provenance. Images represent the **displayed** frame, not an in-flight slider request. No drawing or read/write changes are made to PMWIN model input files.


## Testing

Run the native GUI tests and the structured VTK acceptance described in the root VTK_CORE.md. Keep private model inputs and results outside the checkout.

