#!/usr/bin/env python3

import argparse
import datetime as dt
import pathlib
import re
import shutil
from dataclasses import dataclass


IPV4_ADDRESS_PLACEHOLDER_RE = re.compile(r"^(?P<indent>\s*)ipv4_address_0\s*:=\s*;\s*$")
BYTE_ASSIGN_RE = re.compile(r"^\s*byte(?P<idx>[0-3])_0\s*:=\s*(?P<val>\d+)\s*;\s*$")
DROP_CALL_RE = re.compile(
    r"^(?P<indent>\s*)call\s+my_drop(_0|_1)?\(\s*standard_metadata\s*\)\s*;\s*$"
)
LTL_PROPERTY_LINE_RE = re.compile(r"^(?P<prefix>//#LTLProperty:\s*)(?P<formula>.*)$")


@dataclass(frozen=True)
class PatchStats:
    ip_placeholders_patched: int
    drop_calls_rewritten: int
    missing_decls_inserted: int
    ltl_property_rewritten: int
    standard_metadata_type_inserted: int
    procedures_touched: int


def _compute_ipv4_from_recent_bytes(lines: list[str], placeholder_idx: int) -> int | None:
    """Best-effort recover ipv4_address_0 from recent byte0_0..byte3_0 assignments."""
    found: dict[int, int] = {}
    for j in range(max(0, placeholder_idx - 12), placeholder_idx):
        m = BYTE_ASSIGN_RE.match(lines[j])
        if not m:
            continue
        found[int(m.group("idx"))] = int(m.group("val"))
    if len(found) != 4:
        return None
    return (
        (found[0] << 24)
        | (found[1] << 16)
        | (found[2] << 8)
        | (found[3] << 0)
    )


def _insert_missing_decls(text: str) -> tuple[str, int]:
    decls: list[tuple[str, str]] = [
        ("hdr.ethernet.valid", "bool"),
        ("hdr.ethernet.etherType", "int"),
        ("hdr.ethernet.srcAddr", "int"),
        ("hdr.ethernet.dstAddr", "int"),
        ("hdr.ipv4.valid", "bool"),
        ("hdr.ipv4.srcAddr", "int"),
        ("hdr.ipv4.dstAddr", "int"),
        ("hdr.ipv4.ttl", "int"),
        ("hdr.switch_to_cpu.valid", "bool"),
        ("hdr.switch_to_cpu.word0", "int"),
        ("hdr.switch_to_cpu.word1", "int"),
        ("meta.fwd.l2ptr", "int"),
        ("meta.fwd.out_bd", "int"),
    ]

    missing = [(name, ty) for name, ty in decls if f"var {name}:" not in text]
    if not missing:
        return text, 0

    # Insert right after standard_metadata.priority (stable anchor in P4TV output).
    anchor = re.compile(r"^var standard_metadata\.priority:.*;\s*$", re.MULTILINE)
    m = anchor.search(text)
    if not m:
        raise SystemExit(
            "failed to locate insertion point (expected `var standard_metadata.priority:...;`)"
        )

    insert_lines = [
        "",
        "// P4TV missing decl patch for v1model-special-ops-bmv2 (ua2+bv2int)",
        *[f"var {name}:{ty};" for name, ty in missing],
        "",
    ]
    insert_block = "\n".join(insert_lines)
    patched = text[: m.end()] + insert_block + text[m.end() :]
    return patched, len(missing)


def _ensure_standard_metadata_t_decl(text: str) -> tuple[str, int]:
    if "standard_metadata_t" not in text:
        return text, 0
    if re.search(r"^type\s+standard_metadata_t\b", text, flags=re.MULTILINE):
        return text, 0

    # Boogie supports type synonyms. We only need a placeholder type because the
    # `standard_metadata_t`-typed vars in this program are never inspected.
    insert_after = re.search(r"^type\s+error\s*=.*;\s*$", text, flags=re.MULTILINE)
    if insert_after is None:
        insert_after = re.search(r"^type\s+Ref\s*;\s*$", text, flags=re.MULTILINE)
    if insert_after is None:
        raise SystemExit("failed to locate insertion point for `type standard_metadata_t = int;`")

    insert = "\n".join(
        [
            "",
            "type standard_metadata_t = int;",
            "",
        ]
    )
    patched = text[: insert_after.end()] + insert + text[insert_after.end() :]
    return patched, 1


def _patch_modifies_closure(text: str, extra_vars: list[str]) -> tuple[str, int]:
    """
    P4TV sometimes emits Boogie that references undeclared globals; once we insert them,
    we must also ensure procedure frame specs are closed under calls. We do a safe
    over-approximation: add `extra_vars` to the modifies clause of every procedure
    *definition* (procedures with a body).
    """
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    procedures_touched = 0

    def normalize_vars(mods: str) -> list[str]:
        parts = [p.strip() for p in mods.split(",")]
        return [p for p in parts if p]

    while i < len(lines):
        line = lines[i]
        if not line.lstrip().startswith("procedure "):
            out.append(line)
            i += 1
            continue

        # Skip declarations (those ending with ';' on the header line).
        if line.rstrip().endswith(";"):
            out.append(line)
            i += 1
            continue

        # We are at a procedure header; copy it and look ahead until we hit '{'.
        header_line = line
        out.append(header_line)
        i += 1

        # Collect spec lines until we hit '{' or EOF.
        modifies_idx_in_out: int | None = None
        spec_start_out_idx = len(out)
        while i < len(lines):
            cur = lines[i]
            if cur.lstrip().startswith("modifies "):
                modifies_idx_in_out = len(out)
                out.append(cur)
                i += 1
                continue
            if cur.strip().startswith("{"):
                break
            out.append(cur)
            i += 1

        if i >= len(lines):
            break

        # Now lines[i] should be the '{' line (or something that starts with '{').
        if modifies_idx_in_out is None:
            indent = "\t"
            out.insert(spec_start_out_idx, f"{indent}modifies {', '.join(extra_vars)};\n")
            procedures_touched += 1
        else:
            orig = out[modifies_idx_in_out]
            m = re.match(r"^(?P<indent>\s*)modifies\s+(?P<vars>[^;]*);(?P<rest>.*)$", orig)
            if m:
                indent = m.group("indent")
                current = normalize_vars(m.group("vars"))
                appended = False
                for v in extra_vars:
                    if v not in current:
                        current.append(v)
                        appended = True
                if appended:
                    out[modifies_idx_in_out] = (
                        f"{indent}modifies {', '.join(current)};{m.group('rest')}\n"
                    )
                    procedures_touched += 1

        out.append(lines[i])
        i += 1

    return "".join(out), procedures_touched


def patch_text(text: str) -> tuple[str, PatchStats]:
    lines = text.splitlines(keepends=False)

    # 0) Fix P4TV's own LTLProperty rewriting for Apply(...) predicates.
    ltl_property_rewritten = 0
    for i, line in enumerate(lines):
        m = LTL_PROPERTY_LINE_RE.match(line)
        if not m:
            continue
        formula = m.group("formula")
        fixed = formula.replace(
            "AP(send_frame.do_recirculate.isApplied)",
            "AP((send_frame_0.do_recirculate.isApplied == true))",
        )
        if fixed != formula:
            lines[i] = m.group("prefix") + fixed
            ltl_property_rewritten += 1
        break  # Only patch the first property line.

    # 1) Patch ipv4_address_0 := ; placeholders.
    patched_placeholders = 0
    out_lines: list[str] = []
    for idx, line in enumerate(lines):
        m = IPV4_ADDRESS_PLACEHOLDER_RE.match(line)
        if not m:
            out_lines.append(line)
            continue
        ip = _compute_ipv4_from_recent_bytes(lines, idx)
        if ip is None:
            raise SystemExit(
                "failed to infer ipv4_address_0 value from nearby byte*_0 assignments; "
                "please patch manually and record in PATCHLOG"
            )
        out_lines.append(f"{m.group('indent')}ipv4_address_0 := {ip};")
        patched_placeholders += 1

    # 2) Rewrite my_drop*(standard_metadata) calls (standard_metadata is not declared as a var).
    drop_calls_rewritten = 0
    for i, line in enumerate(out_lines):
        m = DROP_CALL_RE.match(line)
        if not m:
            continue
        out_lines[i] = f"{m.group('indent')}call mark_to_drop();"
        drop_calls_rewritten += 1

    patched = "\n".join(out_lines) + ("\n" if text.endswith("\n") else "")

    # 2.5) Ensure `standard_metadata_t` is declared (P4TV emits it without a type).
    patched, standard_metadata_type_inserted = _ensure_standard_metadata_t_decl(patched)

    # 3) Insert missing header/meta decls (for this specific program).
    patched, missing_decls_inserted = _insert_missing_decls(patched)

    # 4) Close procedure modifies clauses transitively by over-approximating.
    extra_vars = [
        "hdr.ethernet.valid",
        "hdr.ethernet.srcAddr",
        "hdr.ethernet.dstAddr",
        "hdr.ipv4.valid",
        "hdr.ipv4.srcAddr",
        "hdr.ipv4.dstAddr",
        "hdr.ipv4.ttl",
        "hdr.switch_to_cpu.valid",
        "hdr.switch_to_cpu.word0",
        "hdr.switch_to_cpu.word1",
        "meta.fwd.l2ptr",
        "meta.fwd.out_bd",
    ]
    patched, procedures_touched = _patch_modifies_closure(patched, extra_vars)

    return (
        patched,
        PatchStats(
            ip_placeholders_patched=patched_placeholders,
            drop_calls_rewritten=drop_calls_rewritten,
            missing_decls_inserted=missing_decls_inserted,
            ltl_property_rewritten=ltl_property_rewritten,
            standard_metadata_type_inserted=standard_metadata_type_inserted,
            procedures_touched=procedures_touched,
        ),
    )


def _write_patchlog(path: pathlib.Path, *, src: pathlib.Path, stats: PatchStats) -> None:
    ts = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")
    content = "\n".join(
        [
            f"# PATCHLOG for `{src.name}`",
            "",
            f"- Time: {ts}",
            "- Tool: `p4tv/bin/patch_v1model_special_ops_bpl.py`",
            "",
            "## Applied patches",
            f"- Rewrote `//#LTLProperty` for `Apply(...)` predicates: {stats.ltl_property_rewritten}",
            f"- Patched `ipv4_address_0 := ;` placeholders: {stats.ip_placeholders_patched}",
            f"- Rewrote `my_drop*(standard_metadata)` calls: {stats.drop_calls_rewritten}",
            f"- Inserted `type standard_metadata_t = int;`: {stats.standard_metadata_type_inserted}",
            f"- Inserted missing `var hdr.*`/`meta.*` decls: {stats.missing_decls_inserted}",
            f"- Updated procedure `modifies` clauses: {stats.procedures_touched}",
            "",
            "## Notes",
            "- This patch is intended for P4TV output on `v1model-special-ops-bmv2.p4` with `--ua2 --bv2int`.",
            "- The goal is to make the Boogie parse/type-check under UP4LTL; semantics of `recirculate` remain stubbed by P4TV.",
            "",
        ]
    )
    path.write_text(content, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Patch P4TV-generated Boogie for `v1model-special-ops-bmv2.p4` "
            "so it can be parsed and checked by UP4LTL. This is a best-effort "
            "mechanical patch (decls + frame specs), intended for the recirculate "
            "feature-gap experiment."
        )
    )
    ap.add_argument("bpl", type=pathlib.Path, help="Input .bpl path")
    ap.add_argument(
        "--in-place",
        action="store_true",
        help="Edit the input file in place (creates a .orig.bpl backup).",
    )
    ap.add_argument(
        "--out",
        type=pathlib.Path,
        default=None,
        help="Output .bpl path (required unless --in-place).",
    )
    ap.add_argument(
        "--patchlog",
        type=pathlib.Path,
        default=None,
        help="Write a PATCHLOG markdown file (default: <bpl>.PATCHLOG.md).",
    )
    args = ap.parse_args()

    if not args.in_place and args.out is None:
        ap.error("either --in-place or --out <PATH> is required")

    src = args.bpl
    if not src.is_file():
        raise SystemExit(f"not a file: {src}")

    data = src.read_text(encoding="utf-8", errors="replace")
    patched, stats = patch_text(data)

    if args.in_place:
        backup = src.with_suffix(src.suffix + ".orig.bpl")
        if not backup.exists():
            shutil.copyfile(src, backup)
        src.write_text(patched, encoding="utf-8")
        out_path = src
    else:
        assert args.out is not None
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(patched, encoding="utf-8")
        out_path = args.out

    patchlog = args.patchlog or out_path.with_suffix(out_path.suffix + ".PATCHLOG.md")
    _write_patchlog(patchlog, src=out_path, stats=stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
