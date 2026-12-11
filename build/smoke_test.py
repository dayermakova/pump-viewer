from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


REQUIRED_HELP_FLAGS = (
    "--pmwin", "--modflow", "--baseline", "--export-map", "--export-3d",
    "--export-budget", "--export-budget-csv", "--export-particles",
    "--layer", "--mode", "--totim", "--contour-step", "--scale",
    "--vmin", "--vmax", "--robust-pctl", "--export-timeout",
)


def _configure_output_encoding() -> None:
    """Use UTF-8 for decoded CLI diagnostics, including on Windows cp1252 runners."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="backslashreplace")


def _print_diagnostic(text: str) -> None:
    """Never let a legacy/non-reconfigurable console encoding fail the smoke test."""
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        escaped = text.encode(encoding, errors="backslashreplace").decode(encoding)
        print(escaped, flush=True)


def run(executable: Path, args: list[str], *, expect_ok: bool) -> subprocess.CompletedProcess:
    result = subprocess.run(
        [str(executable), *args],
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    _print_diagnostic(combined)
    if expect_ok and result.returncode != 0:
        raise SystemExit(f"Command failed ({result.returncode}): {args}")
    if not expect_ok and result.returncode == 0:
        raise SystemExit(f"Command unexpectedly succeeded: {args}")
    return result


def validate_fixture_selection(info: dict, *, layer: int, totim: float) -> None:
    """Reject invalid CI export settings before invoking the frozen binary."""
    if info.get("kind") != "pump-viewer-ci-pmwin":
        raise ValueError("Invalid CI fixture metadata kind")
    nlay = int(info["nlay"])
    if not (1 <= layer <= nlay):
        raise ValueError(f"Layer {layer} outside 1..{nlay} in CI fixture")
    expected_time = float(info["totim"])
    if abs(totim - expected_time) > 1e-7 * max(1., abs(expected_time)):
        raise ValueError(f"TOTIM {totim:g} does not match CI fixture TOTIM {expected_time:g}")


def main() -> int:
    _configure_output_encoding()
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", required=True, type=Path)
    parser.add_argument("--pmwin", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--output", type=Path, default=Path("dist/smoke-map.png"))
    parser.add_argument("--output-3d", type=Path, help="Export and check a 3D PNG as well")
    parser.add_argument("--layer", type=int, default=3, help="MODFLOW layer number (1-based)")
    parser.add_argument("--totim", type=float, default=180, help="Exact saved model time")
    parser.add_argument("--fixture-info", type=Path, help="Optional CI fixture metadata for preflight checks")
    args = parser.parse_args()

    executable = args.executable.resolve()
    if not executable.is_file():
        raise SystemExit(f"Executable not found: {executable}")

    help_result = run(executable, ["--help"], expect_ok=True)
    help_text = help_result.stdout + help_result.stderr
    missing = [flag for flag in REQUIRED_HELP_FLAGS if flag not in help_text]
    if missing:
        raise SystemExit(f"--help is missing required CLI flags: {', '.join(missing)}")

    # Real CLI uses argparse.error() and returns exit code 2 when no model is given.
    rejected = run(
        executable,
        ["--export-map", str(args.output)],
        expect_ok=False,
    )
    diagnostic = rejected.stdout + rejected.stderr
    if rejected.returncode != 2 or "PNG exports require --pmwin or --modflow" not in diagnostic:
        raise SystemExit("Missing expected readable no-model export diagnostic.")

    if bool(args.pmwin) != bool(args.baseline):
        raise SystemExit("Supply both --pmwin and --baseline for the external-project smoke export.")

    if args.pmwin:
        if args.fixture_info is not None:
            info = json.loads(args.fixture_info.read_text(encoding="utf-8"))
            validate_fixture_selection(info, layer=args.layer, totim=args.totim)

        outputs = [(args.output, "--export-map")]
        if args.output_3d is not None:
            outputs.append((args.output_3d, "--export-3d"))
        for output, flag in outputs:
            output.parent.mkdir(parents=True, exist_ok=True)
            # Do not count a PNG remaining from a previous CI attempt as success.
            output.unlink(missing_ok=True)
            Path(str(output) + ".json").unlink(missing_ok=True)

        command = [
            "--pmwin", str(args.pmwin),
            "--baseline", str(args.baseline),
            "--layer", str(args.layer),
            "--mode", "drawdown",
            "--totim", str(args.totim),
            "--scale", "layer",
        ]
        failures = []
        # Try each view independently: an optional render failure must not
        # prevent the other view from being exported and uploaded by CI.
        for output, flag in outputs:
            try:
                run(executable, command + [flag, str(output)], expect_ok=True)
                if not output.is_file() or output.stat().st_size <= 0:
                    raise ValueError(f"PNG missing or empty: {output}")
                metadata_path = Path(str(output) + ".json")
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                expected_view = "block" if flag == "--export-3d" else "map"
                if metadata.get("view") != expected_view:
                    raise ValueError(f"Unexpected PNG view metadata: {metadata_path}")
                print(f"PNG OK: {output} ({output.stat().st_size} bytes)")
                print(f"Metadata OK: {metadata_path}")
            except (SystemExit, OSError, ValueError) as exc:
                failures.append(f"{flag}: {exc}")
        if failures:
            raise SystemExit("; ".join(failures))

    print("Frozen CLI smoke checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
