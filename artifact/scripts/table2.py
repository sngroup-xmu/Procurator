"""Print the archived single-switch comparison or run one bundled specification."""

import argparse
import csv
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
# Paper order. The identifiers are the original experiment's case names.
CASES = {
    "N2": ("P4NIS.p4", "Tunnel egress", "p4nis_safe_tunnel_egress_and_count"),
    "N1": ("P4NIS.p4", "No drop", "p4nis_safe_no_implicit_drop"),
    "N3": ("P4NIS.p4", "Tunnel leak", None),
    "X1": ("acceptor.p4", "Round number", "p4xos_acceptor_safe_vround_le_round"),
    "X2": ("acceptor.p4", "Round equality mutation", "p4xos_acceptor_unsafe_vround_eq_round"),
    "X3": ("learner.p4", "Quorum mutation", "p4xos_learner_unsafe_vote_counter_zero"),
    "R1": ("v1model-special-ops-bmv2.p4", "Recirculation", "recirc_next_srcaddr"),
    "W1": ("partitionswitch.p4", "Wraparound", None),
}


def print_archive(selected_case):
    path = ROOT / "artifact/evidence/table2_runs.csv"
    with path.open(encoding="utf-8", newline="") as stream:
        runs = {(r["case"], r["tool"], r["variant"]): r for r in csv.DictReader(stream)}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["case", "program", "property", "run_id", "archived_procurator",
                     "procurator_s", "archived_p4tv", "p4tv_s"])
    for case, (program, prop, _) in CASES.items():
        if selected_case and case != selected_case:
            continue
        mode = {"R1": "all", "W1": "prune_on_wrap_auto"}.get(case, "prune_on")
        procurator = runs[case, "procurator", mode]
        p4tv = runs[case, "p4tv", "all" if case == "W1" else "up4ltl"]
        status = "TIMEOUT" if p4tv["timed_out"] == "True" else p4tv["result"]
        writer.writerow([case, program, prop, procurator["run_id"], procurator["result"],
                         procurator["elapsed_s"], status, p4tv["elapsed_s"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("case", nargs="?", choices=[c for c, (_, _, spec) in CASES.items() if spec],
                       help="run the selected Procurator check (default: print the February archive)")
    group.add_argument("--archive", choices=CASES, help="print the archived row for this case")
    options = parser.parse_args()
    case = options.case
    if case is None:
        print_archive(options.archive)
        return
    spec = ROOT / "benchmarks/specs/table2" / (CASES[case][2] + ".prop")
    entrypoint = str(ROOT / "artifact/docker/entrypoint.sh")
    args = ["verify", "--spec", str(spec), "--boogie-harness", "sequential", "--no-two-stage",
            "--use-spec-max-steps", "--por", "--wraparound", "off", "--focused-direct", "off",
            "--ultimate-timeout-seconds", "600"]
    if case == "R1":
        # Preserve the egress action that schedules the next pass. Inlining
        # lets Ultimate check the source-address assignment across both passes.
        args += ["--no-slicing", "--no-env-prune", "--settings",
                 "ReachSafety-32bit-GemCutter-ALL-8g-noz3timeout-no-por-allinline.epf"]
    os.execv(entrypoint, [entrypoint, *args])


if __name__ == "__main__":
    main()
