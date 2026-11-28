#!/usr/bin/env python3
"""Print certified solver-stage times for the wraparound_4 benchmark runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from dslc.bench.collect_compile_runtime_report import (  # noqa: E402
    _wraparound_stage_times,
    _wraparound_table,
)

MODES = ("slicing", "noslicing")


def collect_stage_times(results: object) -> dict[str, Any]:
    if not isinstance(results, dict) or len(results) != 4:
        raise ValueError(f"expected four wraparound results, found {len(results) if isinstance(results, dict) else 0}")

    stage_times: dict[str, dict[str, Any]] = {}
    for spec, case in sorted(results.items()):
        if not isinstance(case, dict):
            raise ValueError(f"{spec}: result record must be an object")

        stage_times[spec] = {}
        for mode in MODES:
            mode_record = case.get(mode)
            result = mode_record.get("result") if isinstance(mode_record, dict) else None
            out_dir = result.get("out_dir") if isinstance(result, dict) else None
            if not isinstance(out_dir, str) or not out_dir:
                raise ValueError(f"{spec}/{mode}: missing verifier output directory")

            times = _wraparound_stage_times(Path(out_dir))
            if times is None:
                raise ValueError(f"{spec}/{mode}: missing certified stage timings")
            stage_times[spec][mode] = times

    return {"wraparound_stage_times": stage_times}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results-json",
        type=Path,
        required=True,
        help="merged results from the wraparound_4 profile",
    )
    args = parser.parse_args(argv)

    data = json.loads(args.results_json.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("profile") != "wraparound_4":
        raise SystemExit(f"expected a wraparound_4 results file: {args.results_json}")
    metrics = collect_stage_times(data.get("results"))
    print(_wraparound_table(metrics))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
