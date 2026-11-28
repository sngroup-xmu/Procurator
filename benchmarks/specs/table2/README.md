# Table 2 single-switch programs

`docker run --rm procurator table2` prints the February 5–6, 2026
comparison in paper order. The `run_id` column identifies the original
run. Use `docker run --rm procurator table2 --archive W1` to print one
archived row. The fields for time contain historical elapsed seconds. A
blank time means the run recorded no duration.

| Case | Paper label | Program in the experiment | Property and inputs |
| --- | --- | --- | --- |
| N2 | Safe: Tun. Egress | `P4NIS.p4` | Encapsulation selects port 2 and leaves `count[0]` at 2. `p4nis_safe_tunnel_egress_and_count.prop` |
| N1 | Safe: No Drop | `P4NIS.p4` | A labeled user packet exits on port 1, 2 or 3. `p4nis_safe_no_implicit_drop.prop` |
| N3 | Bug: Tun. Leak | `P4NIS.p4` | Tunnel isolation. The original run used the P4NIS input from the benchmark suite. |
| X1 | Safe: Round Num | `acceptor.p4` | The stored vote round is at most the promised round. `p4xos_acceptor_safe_vround_le_round.prop` |
| X2 | Bug: Round Num | `acceptor.p4` | An assertion mutation requires equality of the two rounds. `p4xos_acceptor_unsafe_vround_eq_round.prop` |
| X3 | Bug: Quorum | `learner.p4` | An assertion mutation requires the vote-history bitmask to remain zero. `p4xos_learner_unsafe_vote_counter_zero.prop` |
| R1 | Safe: Recirc. | `v1model-special-ops-bmv2.p4` (paper `spec_ops.p4`) | The recirculated pass writes IPv4 source `10.199.86.99`. Archived p4tv input and reconstructed Procurator check below. |
| W1 | Bug: Wraparound | `partitionswitch.p4` (paper `partition.p4`) | The original run used the DistCache leaf-load benchmark. |

The five N1/N2/X1/X2/X3 `.prop` files and their register and table entries
come from the comparison archive. Their P4 imports use the paths in this
release. The corresponding p4tv properties and initialization files are in
`p4tv_p4ltl/`. For X2 the archived p4tv driver changed the comparison
`hdr.paxos.vrnd <= meta.paxos_metadata.round` to equality. For X3 it changed
`meta.paxos_metadata.ack_acceptors <= 7` to `meta.paxos_metadata.ack_acceptors == 0`.
The unmodified P4NIS and P4xos sources are under `benchmarks/datasets/`.

## Run one program

```bash
artifact/docker/run.sh table2 N2
```

Use `N1`, `X1`, `X2`, `X3` or `R1` to select another bundled check. The
command sets the sequential scheduler, a pass-atomic pipeline and a
600-second solver timeout. `SAFE` is relative to the input assumptions and
the scheduler bound in the spec. The archive used two scheduler steps for N2,
X2 and X3, and six for N1 and X1.

## Recirculation

The original p4tv run used the P4 program in `benchmarks/datasets/table2/`
and `p4tv_p4ltl/recirc_special_ops_next_srcaddr.p4ltl`. The experiment
driver applied `p4tv_p4ltl/patch_v1model_special_ops_bpl.py` to the
translated Boogie before running UP4LTL. That
run reported `UNSAFE` in 29.19 seconds. Its Procurator entry is `SKIPPED`.

`recirc_next_srcaddr.prop` pairs the archived P4 with a reconstructed
control-plane configuration. The initial egress requests recirculation.
At the next ingress, the harness supplies the v1model recirculation
instance type and the P4 program writes the source address. Four scheduler
steps cover the two passes. The `R1` command keeps the egress action during
translation and inlines procedure calls for the solver. Changing the last
octet written in the recirculated pass from 99 to 98 makes the check fail.

## Archived verdicts

The CSV summary selects the Procurator `prune_on` result (accelerated for
W1) and the p4tv `up4ltl` result where each was run. For N3 the p4tv driver
recorded a timeout. For X1 its result was `UNKNOWN` after a solver error.
The archive also contains separate fallback safety checks for those two
cases. For W1 the p4tv entry is `SKIPPED`. The full variant records appear
in the [archived run data](../../../artifact/evidence/table2_runs.csv).
