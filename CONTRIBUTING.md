# Contributing to Pump Viewer

Pump Viewer is an MIT-licensed groundwater-model post-processor maintained by Daria Ermakova. Hydrogeologists, scientific Python developers, testers and documentation contributors are welcome. Read [the scientific assumptions](SCIENTIFIC_ASSUMPTIONS.md) and [known limitations](KNOWN_LIMITATIONS.md) before proposing numerical changes.

## Set up a development environment

Fork the repository on GitHub, then clone your fork. Use Python 3.12 or newer (3.13 was used for the 1.0 acceptance), Git and a graphical environment with OpenGL support. macOS arm64 and Linux source workflows are the initial development targets.

```bash
git clone https://github.com/YOUR-USERNAME/pump-viewer.git
cd pump-viewer
git remote add upstream https://github.com/dayermakova/pump-viewer.git
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[test]'
python -m pip check
pump-viewer --version
pump-viewer
```

For GIS work install `python -m pip install -e '.[test,gis]'`. For animation work install Pillow in the development environment if not already present; MP4 export requires an external FFmpeg executable with libx264. Neither external solvers nor proprietary model data are bundled. Do not install or redistribute a solver without checking its terms.

## Tests and scientific checks

```bash
# Focused numerical and I/O checks
python -m pytest -q tests/analysis tests/io
# Full source suite (native graphics environment required for GUI tests)
python -m pytest -q -rs
# Packaging checks are explicitly selected because pytest ignores build directories by default
python -m pytest -q tests/build
# macOS GUI checks
QT_QPA_PLATFORM=cocoa python -m pytest -q tests/ui
```

On Linux, use a working display/GLX environment for GUI tests; Qt offscreen alone is not guaranteed to provide OpenGL. For solver-dependent tests supply the documented executable paths (e.g. `PV_MF6_EXE`, `PV_MP7_EXE`) only when available. Record skipped tests and their reasons. See the relevant `MF6_MVP_*.md` notes for feature-specific checks. Do not commit generated models, reports, virtual environments, credentials or private paths. Use synthetic fixtures or openly redistributable examples, with documented provenance and units.

Numerical changes should state the governing assumptions, sign convention, units, time/reference selection, tolerances and independently calculated expected results. Include a small regression fixture; never change expected values just to make a test pass. Keep inactive/dry cells masked and distinguish measured observations from calculated series. Do not claim scientific validation from GUI screenshots alone.

## Workflow and pull requests

1. Discuss large changes in [Discussions](https://github.com/dayermakova/pump-viewer/discussions) or open an issue; browse the [1.1 roadmap](roadmap-1.1.md).
2. Start a focused branch from current upstream main (`git fetch upstream`, then `git switch -c fix/short-description upstream/main`). Avoid unrelated formatting changes.
3. Add or update relevant tests and documentation. Run the focused checks, and report commands, results, environment and any skipped checks honestly.
4. Commit your changes and push the branch to your fork. Open a PR targeting upstream `main`, link the issue, and complete the PR template. Include before/after screenshots for visual changes.
5. Respond to review. At least one eligible reviewer other than the PR author must approve before merging under the proposed repository policy. Direct pushes and force pushes to main are not part of this workflow. Maintainers may request independent numerical verification.

Do not change release tags or bypass LIC-02. Local source builds are welcome; new redistributable binaries require a separate release and third-party licence review. There is no CI configuration in this contribution package; report local checks in the PR.

## Contribution licence and conduct

By submitting a contribution intended for inclusion, you confirm that you have the right to submit it and agree that it may be distributed under the project's [MIT licence](LICENSE). Retain applicable copyright and licence notices. Identify third-party code, data and assets with their source and terms; MIT does not override their licences. Do not submit confidential models or personal information. No copyright assignment is requested.

Follow the [Code of Conduct](CODE_OF_CONDUCT.md). Report bugs through Issues and general usage questions through Discussions.
