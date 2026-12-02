# Changelog

## 0.10.0 beta — local candidate

- MVP-04 candidate: coupled GWF/GWT DIS import, concentration views and cell series; real solver acceptance pending.

- Read calculated MODFLOW 6 single GWF/DIS simulations via `mfsim.nam`, with lazy saved heads, time steps, IDOMAIN masking, maps, 3D and sections.
- Whole-model saved CBC budget via FloPy; explicit baseline for drawdown.
- Metric TWRI and transient demo generators; numerical solver comparison tests.
- FloPy 3.12 ATS template resolution; reject unsupported ATS and malformed output names; serialize CBC reads and close; reject missing CBC records.
- Updated version metadata and acceptance documentation. macOS candidate not yet validated or published.

## 0.9.0 beta

Initial public MIT source release; PMWIN and supported MODFLOW-2005/NWT result visualization. See [historical release notes](RELEASE_NOTES_0.9.0-beta.md).
