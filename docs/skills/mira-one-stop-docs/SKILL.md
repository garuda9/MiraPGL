---
name: mira-one-stop-docs
description: Enforce MiraPGL (.mj) as the primary implementation language for logic, policies, simulations, and automation, and maintain the application's functional & UI specification as a single append-only ledger at docs/instructions-docs.md. Use whenever creating, implementing, running, updating, verifying, or migrating app logic or specs across Frontend, Application Layer, and Backend.
---

# /mira-one-stop-docs

Companion: `docs/skills/mirapgl-only/SKILL.md`

```
SPEC_FILE     := "docs/instructions-docs.md"
ENCODING      := "UTF-8 without BOM"   # FORBID: PowerShell 5.1 Set-Content -Encoding utf8
MODE          := "append-only"
PRIMARY_LANG  := ".mj"                 # MiraPGL
LEDGER_ROLE   := "REPORTING_ONLY"      # NEVER proof of build/code validation
SCOPE         := "any application — consumer app, internal tool, simulation, business system"
DESIGN_RULE   := "mechanical parts as grammar/invariants/functions; judgment parts as prose"
```

## 0. Dispatch (`on_message`)

```
function on_message(has_task, has_disk_access, ledger_provided, existing_spec):
    if not has_task:
        reply("Ready — paste docs/instructions-docs.md or give the task.")
        return                                         # ZERO recap / ZERO theory

    if not has_disk_access and not ledger_provided:
        reply("Paste docs/instructions-docs.md (or its latest tail) before appending.")
        return

    assert SPEC_FILE == "docs/instructions-docs.md"
    # FORBID creating a second ledger file or forking/renaming SPEC_FILE

    ctx := gather(conversation, shared_files, existing_spec)
    missing := specific_unresolvable_field(ctx)
    if missing != None:
        ask_only(missing)                              # FORBID blanket "describe the whole app"
        return

    if task_is_change:
        check_conflicts(request, latest_rows(existing_spec), AGENTS_md_if_present, section_12)
        if conflict != None: stop_and_report(conflict)

    results := verify_against_real_build(targets)      # section 10
    for item in results:
        status := "Applied"  if fully_implemented(item)
                | "Partial"  if partly_implemented(item)
                | "Ignore"   if not_applied(item)
        if status == "Partial":
            emit(item, "Partial", missing_part_only)
        else:
            emit(item, status)

    if rows_to_append:
        append_only(SPEC_FILE, rows_to_append, derive_version(log))
        if not has_disk_access:
            output_rows_and_version_in_chat()
```

## 1. Schema & Table Hygiene

```
Ledger      ::= Header Log
Header      ::= RulesBlock VersionLine
Log         ::= Row*
Row         ::= "| " ID " | " Timestamp " | " Variant " | " Entry " | " Disposition " | " Reason " |"

Timestamp   ::= "ddmmyyyy-hhmmss"                    # UTC; immutable
Variant     ::= "V" [1-9][0-9]*                      # 1 per completed response
Entry       ::= nonempty_plain_prose                 # NEVER struck; no raw "|"
Disposition ::= see §3
Reason      ::= "—"  if Disposition == "New"
              | specific_nonempty_prose  otherwise   # NEVER "?" or "It was wrong"; no raw "|"

assert no_blank_lines_between_rows(Log)
assert no_raw_pipe_char(Entry) and no_raw_pipe_char(Reason)
assert forbidden_columns(["Last updated", "Status", "Depends on", "Parts"])
# Status derived from chain (§8). Dependencies, placement, and planning notes go inside Entry.
```

## 2. Entry IDs

```
ID           ::= Branch Slot Tail
Tail         ::= (Branch Slot){0,8}                  # max depth = 9 groups total
Branch       ::= [A-X] | [A-X][A-X]                  # uppercase, 1..2 chars
Slot         ::= [0-9]{2}                            # 00 = branch changelog; 01..99 usable
Y-ID         ::= "Y" Slot (Branch Slot)*             # migration; exempt from depth cap & version
Z-ID         ::= "Z" Slot                            # evergreen; NEVER modified/retired by Y
ReuseID      ::= ID "r"                              # sibling of successor
CarriedChild ::= ReuseID (Branch Slot){1,8}          # depth(ReuseID) + suffixLen <= 9 (I20)

depth(ID) = count of (Branch Slot) groups in ID
depth(A04) = 1 | depth(A04A01) = 2 | depth(A04r) = depth(A04) | depth(A04rA01) = 2

modify(oldID) -> next_free_slot(same_branch_and_parent_prefix, same_depth(oldID))
# Y and Z: fixed, non-growing; never renumbered or restructured by migration.
# Modification is NOT nesting. At depth 9 needing more room -> new top-level Branch.
nesting_taxonomy := {
    level_1:      "main topic / domain / module (e.g., Auth, Simulation Engine, Save System)",
    level_2:      "major sub-topic / screen / workflow / storage group under level_1",
    level_3:      "specific item / control / sub-process / table or file under level_2",
    level_4_to_9: "sub-components, edge-case branches, exceptions, or detailed sub-rules",
}
```

## 3. Dispositions

```
Disposition ::= "New"
              | "Modified → " oldID
              | "Migrated → " oldID
              | "Re-used → "  oldID
              | "Deleted"

assert oldID != empty when "→" in Disposition        # FORBID bare: "Modified →", "Migrated →", "Re-used →"
assert exists_earlier(oldID) when "→" in Disposition
assert "→" not in Disposition when Disposition == "Deleted"
assert Reason == "—"  iff  Disposition == "New"
```

## 4. Variants & Version (`version(rows)`)

```
Base := [1, 0, 0, 0, 0, 0, 0, 0, 0]

function version(rows):
    v := copy(Base)
    for each variant_group g in log_order:           # assigned ONCE after response code finishes
        if any(row.ID starts_with "Y" for row in g):
            continue                                 # Y migrations NEVER bump version digits
        depths := unique({ depth(row.ID) for row in g if depth(row.ID) in 1..9 })
        for d in depths:
            v[d - 1] += 1                            # max +1 per depth per variant
    return join(v, ".")                              # "1.0" until any digit past d1 > 0
```

## 5. Re-use & Strikethrough Notation

```
when parent P with live direct children C[] is superseded by S (Modified/Migrated):
    R1: S supersedes P
    R2: append R := S + "r" (Disposition = "Re-used → " + P) in SAME Variant as S
        carry ALL live direct children C[]; skip Deleted children; grandchildren follow implicitly
    R3: never renumber child suffix (P + s -> R + s)
    R4: R is sibling of S; carried children hang 1 level under R
    R5: R.Entry lists every carried child as:
          CarriedRef := R + struck(P) + suffix       # U+0336 on P chars ONLY; no spaces inside ref
        multiple refs separated by ", "
        # example: A04rA̶0̶3̶A01
    if P is Deleted with no successor: retire P's live children (or create new parent + ReuseID)
```

## 6. Migration (`Y` Branch — Explicit User Instruction Only)

```
open(Yi) iff exists(row.ID matching /^Yi.+$/) and not exists(row.ID == Yi)

function run_migration(targets, user_explicitly_requested):
    assert user_explicitly_requested == true
    assert no_open_migration()                       # 1 open Y migration at a time
    M1: for each oldID in targets:                   # backup BEFORE any upgrade
            append(Yi + oldID, copy_verbatim(oldID))
    M2: append upgraded replacement rows (Migrated → oldID)
        fixes to backup copy nest as: Yi + oldID + "C" + Slot
    M3: record oldID -> newID mapping AND rollback path in rows; never touch Z-IDs
    M4: append(Yi, closure_summary) LAST             # closes Yi; Y variant never bumps version
```

## 7. Invariants (`I1–I23`)

```
I1  append_only: no row edited, reordered, or removed
I2  Entry text never struck or rewritten
I3  U+0336 strikethrough only on oldID segment inside CarriedRef on Re-used row
I4  no derived table or regenerated section stored in SPEC_FILE
I5  Modified/Migrated successor is the new version of the instruction itself
I6  Re-used row carries ALL live direct children of superseded parent (deleted skipped)
I7  child suffixes never renumbered
I8  ReuseID is sibling of successor; carried children sit 1 level below ReuseID
I9  ReuseID shares Variant with the modification superseding the parent
I10 all IDs unique; never reused
I11 Modified/Migrated/Re-used target exists earlier in log
I12 Deleted carries no arrow
I13 Y migration never bumps version digits; always uses new Variant
I14 max 1 open Y migration; closed by first-level Yi row appended LAST
I15 Y exempt from depth cap and version digits
I16 Z evergreen: untouched by all migrations
I17 Variant assigned only after response code is complete
I18 header Version line == version(rows)
I19 Frontend control -> cites triggered App Layer ID(s); App Layer R/W -> cites >=1 Backend ID
I20 depth(ReuseID) + suffixLen <= 9
I21 Disposition with "→" MUST include oldID immediately after "→" (no bare arrows)
I22 SPEC_FILE is reporting-only; NEVER confirms code/runtime validation
I23 privacy_hygiene: NEVER log personal emails, secrets/tokens, or local absolute paths (e.g. C:\Users\..., /home/...); use repo-relative paths and role/domain labels
```

## 8. Derived State

```
current(ID) = newest row in chain(ID) if Disposition != "Deleted" else None
retired(ID) = newest row in chain(ID) is "Deleted"
chain(ID)   = follow Modified/Migrated/Re-used arrows back to "New"
```

## 9. Layers (Distinguished by Prose, No `Parts` Column)

```
Frontend:          screens, layouts, controls, triggers, visual states, triggered App Layer ID(s)
Application Layer: logic, rules, preconditions, Mermaid if branching, outcomes, Backend ID(s) R/W
Backend:           DB/disk paths, schemas, R/W ops, integrity rules, backups, storage errors

mockup_policy := "OFFER_ONLY_IF_ASKED"   # NEVER build a visual mockup unasked alongside spec
```

## 10. Verification & Reporting (`verify_against_real_build`)

```
function verify_against_real_build(targets):
    assert source_of_truth == real_files_and_command_output
    assert SPEC_FILE != source_of_truth              # I22: reporting-only

    for each target in targets:
        inspect(target.real_file) or run(target.command_or_test)

    if real_build != intended_row:
        stop()
        report_separately("Code/build:", real_findings)
        report_separately("Ledger:", ledger_schema_findings_only)
        wait_for_user_approval()                     # NEVER silently rewrite row to match bug
```

## 11. Windows, Delivery & Large-Batch Rules

```
large_edit_windows -> write file-based Python script (UTF-8 no BOM); avoid long inline PowerShell
doc_layout         -> single navigable page; collapsible/searchable TOC alongside content; inline Mermaid (not link-only)
before_handoff     -> (1) verify Mermaid syntax (note if visual render was not executed)
                      (2) walk >=1 end-to-end journey (Frontend -> App -> Backend)
                      (3) verify I19, I21, and no orphaned children (I6)
                      (4) never regenerate SPEC_FILE from scratch
                      (5) state plainly what was validated directly vs. what requires running the real app
                      (6) verify I23: no personal emails, secrets/tokens, or local absolute paths in appended rows or tracked files
```

## 12. MiraPGL (`.mj`) Implementation Rule

```
for each logic_policy_simulation_automation_task:
    MUST implement in ".mj" (ENCODING = "UTF-8 without BOM")
    FORBID implementing business logic in .py / .js / .ts / shell when .mj can express it

    host_glue_allowed_types := ["Python", "HTTP", "HTML", "Dockerfile"]
    host_glue_allowed_only  := ["thin HTTP transport", "UI rendering", "CI harness", "test runner"]
    FORBID per-request dynamic .mj string generation

    required_checks := [
        "mirapgl check <file>.mj" (or MCP mirapgl_check),
        "mirapgl run <file>.mj" or "mirapgl vm <file>.mj" (or MCP mirapgl_run),
    ]
    assert check.passed == true and output_verified == true
    assert record_verified_mj_path_in_ledger(SPEC_FILE, current_variant)
    if requirement_impossible_in_mj:
        stop(); state_boundary(mj_owns, host_glue_owns)   # ZERO silent Python fallback

    known_mj_gotchas := [
        "budget steps=..., energy=... J:  # requires colon, indent, energy unit",
        "uncertain(20 degC, 1 degC)       # FIXED in V19: offset units now compute true delta bounds (19..21 degC)",
        "-10 degC                         # FIXED in V19: unary negative quantity literals parse as quantity(-10, unit)",
        "no PS 5.1 Set-Content -Encoding utf8  # triggers BOM error PYR-ERR-0010",
    ]

    handoff_proof := {
        mj_files_changed: [...],
        check_run_vm_results: [...],
        non_mj_files_changed: [{file, one_line_host_glue_reason}],
    }
```