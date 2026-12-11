# Pump Viewer 0.10.0 beta — final PMWIN desktop workflow

Overlay for local 0a6bd0c (MVP-01–16.1). No new tests, acceptance stages, mandatory dependencies or publication. This patch changes the desktop workflow, not the underlying MODFLOW results. Source reference data are never written back.

## Build on the Mac (once)

From the existing source checkout/copy, in the same arm64 build venv as cycle 16.1:

```bash
unzip -o ~/Downloads/PumpViewer_MF6-MVP-17-final.zip -d .
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pv-final.XXXXXXXX")
python -m PyInstaller --noconfirm --clean --distpath "$WORK/dist" --workpath "$WORK/work" build/pump_viewer.spec
APP="$WORK/dist/PumpViewer.app"
codesign --force --sign - --timestamp=none "$APP"
codesign --verify --deep --strict "$APP"
open "$APP"
```

This builds without the acceptance orchestrator. Do not replace /Applications/PumpViewer.app automatically. Copy the new app to a separate permanent folder before deleting WORK. No notarization.

## Manual workflow (no Terminal required)

## What changed

- One-action PMWIN opening, drop support, latest state, source provenance for all downstream dialogs and video; clean File/Analysis/View/Export menus.
- Explicit first-saved relative drawdown; independent baseline remains selectable. Fixed scales prepared in background, hidden budget/section work deferred, no contour rebuild during playback.
- Observation and measured CSV workflow, CBC flow-cell markers, meaningful selection and charts.
- Current state transferred into GIS, Diagnostics, PDF; automatic preview, prioritized diagnostics, direct PDF opening.
- Finder-safe FFmpeg lookup and practical video defaults; exports include reference provenance.

## Limits of this delivery

## MVP-17.1 — startup correction

Apply `PumpViewer_MF6-MVP-17.1.zip` over MVP-17-final (do not reapply the previous archive). Rebuild using the commands above, replacing the unzip filename with the new archive.
