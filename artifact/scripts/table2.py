"""Run one Procurator single-switch check or inspect the Table 2 inputs."""

import argparse
import os
from pathlib import Path
import shlex
import sys


ROOT = Path(__file__).resolve().parents[2]
TABLE2 = Path("benchmarks/specs/table2")
BENCH = Path("benchmarks/specs/bench")
# Paper order. The identifiers are the original experiment's case names.
CASES = {
    "N2": ("P4NIS.p4", "Tunnel egress", TABLE2 / "p4nis_safe_tunnel_egress_and_count.prop"),
    "N1": ("P4NIS.p4", "No drop", TABLE2 / "p4nis_safe_no_implicit_drop.prop"),
    "N3": ("P4NIS.p4", "Tunnel leak", BENCH / "p4nis_bug2_tunnel_state_leakage.prop"),
    "X1": ("acceptor.p4", "Round number", TABLE2 / "p4xos_acceptor_safe_vround_le_round.prop"),
    "X2": ("acceptor.p4", "Round equality mutation", TABLE2 / "p4xos_acceptor_unsafe_vround_eq_round.prop"),
    "X3": ("learner.p4", "Quorum mutation", TABLE2 / "p4xos_learner_unsafe_vote_counter_zero.prop"),
    "R1": ("spec_ops.p4", "Recirculation", TABLE2 / "recirc_next_srcaddr.prop"),
    "W1": ("partition.p4", "Wraparound", TABLE2 / "distcache_leafload_wraparound_table2.prop"),
}


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Run from the repository root after the usual Docker build or native setup.
  artifact/docker/run.sh table2 --list
  artifact/docker/run.sh table2 --spec p4nis_safe_tunnel_egress_and_count.prop
  .venv-wsl/bin/python3 artifact/scripts/table2.py --spec benchmarks/specs/table2/p4nis_safe_tunnel_egress_and_count.prop

Each run prints its verification command and the solver's verdict and evidence paths.""",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("case", nargs="?", choices=CASES, help="verify one Table 2 case by ID")
    group.add_argument("--list", action="store_true", help="list the eight Table 2 specs (default)")
    group.add_argument("--spec", type=Path, metavar="FILE",
                       help="verify a bundled .prop by filename or path")
    options = parser.parse_args()
    case = options.case
    if options.spec is not None:
        path = options.spec
        for case_id, (_, _, spec) in CASES.items():
            if path == Path(spec.name) or path.resolve() == ROOT / spec:
                case = case_id
                break
        else:
            parser.error(f"unknown Table 2 spec {path}. Use --list to see the filenames.")
    if case is None:
        print("ID\tPaper program\tProperty\tSpec")
        for case_id, (program, prop, spec) in CASES.items():
            print(f"{case_id}\t{program}\t{prop}\t{spec.as_posix()}")
        return

    # Use the same native tool discovery as src/bin/procurator. The image
    # supplies ULTIMATE and the native setup installs the solver in the checkout.
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src/p4b/python")]
    from dslc.cli.common import find_default_ultimate

    ultimate = os.environ.get("ULTIMATE") or find_default_ultimate()
    if not ultimate or not os.access(ultimate, os.X_OK) or not Path(ultimate).is_file():
        parser.error("Ultimate executable required. Run artifact/scripts/setup_gemcutter.sh "
                     "or set ULTIMATE to the installed executable.")
    spec = CASES[case][2]
    settings = "ReachSafety-32bit-GemCutter-ALL.epf"
    args = [sys.executable, "src/bin/procurator", "verify", "--spec", str(spec),
            "--ultimate", str(Path(ultimate).resolve()), "--toolchain", "ReachSafety.xml",
            "--boogie-harness", "sequential", "--no-two-stage", "--use-spec-max-steps", "--por",
            "--wraparound", "auto" if case == "W1" else "off", "--focused-direct", "off",
            "--ultimate-timeout-seconds", "600"]
    if case == "N3":
        settings = "ReachSafety-32bit-GemCutter-ALL-noz3timeout.epf"
    elif case == "W1":
        settings = "ReachSafety-32bit-GemCutter-ALL-8g-noz3timeout.epf"
    elif case == "R1":
        # Preserve the egress action that schedules the next pass. Inlining
        # lets Ultimate check the source-address assignment across both passes.
        args += ["--no-slicing", "--no-env-prune"]
        settings = "ReachSafety-32bit-GemCutter-ALL-8g-noz3timeout-no-por-allinline.epf"
    args += ["--settings", settings]
    os.chdir(ROOT)
    print(shlex.join(args), flush=True)
    os.execv(sys.executable, args)


if __name__ == "__main__":
    main()
