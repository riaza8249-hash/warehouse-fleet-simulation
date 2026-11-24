# Warehouse Fleet Simulation implementation instructions

## Scope and source of truth

- Follow the original assignment, then `IMPLEMENTATION_BASELINE.md` for the frozen provisional design and its implementation clarifications. Preserve the requirement IDs, design decisions and UML unless evidence requires a correction.
- Work on the active milestone in `IMPLEMENTATION_PLAN.md`. Make each milestone runnable or testable and review its changes and evidence before expanding scope. Apply `OPEN_QUESTIONS.md` defaults where delegated. Escalate only an actual blocker, a material scope change or a conflict with the assignment.
- Keep the picker, heavy forklift and drone working together before introducing the personalised variant. Preserve and test a pre-variant checkpoint and record the actual extension diff.

## Engineering constraints

- Use Python 3.11+ and standard-library production code. Use `unittest`. A coverage tool is permitted for test evidence only.
- Use meaningful type hints and frozen dataclasses for suitable values. Encapsulate mutable state, use immutable snapshots for callers and validate transitions. Keep the Robot ABC narrow and introduce a Protocol only when independent interchangeable implementations justify it.
- Keep JSON and CLI concerns at the package boundary. Validate input before constructing run state. Report actionable errors. Keep code straightforward and avoid frameworks, plugin systems, speculative abstractions and unrelated refactoring.
- Make the simulation deterministic from the first engine slice. Use stable tie keys and fixed neighbour order, a run-local seeded RNG, explicit integer ticks and canonical output. Avoid wall clock, unordered iteration in decisions and global RNG state.
- The coordinator is the authority for moves. Preserve layered occupancy, reject conflicting reservations and account for energy only after commit. Keep dock claims separate. The queue is the authority for order identity, ownership and custody. Never duplicate a completed or requeued order, including after repeated or stale events.
- Keep production routing iterative. Provide a comparable recursive planner for Task 4 and verify both on equivalent inputs. Keep the comparison out of the normal run path.

## Verification and evidence

- Add focused regression checks for each milestone. Cover normal behaviour, boundaries and invalid inputs. Run the relevant tests and report exact commands and actual outcomes. Record failures with causes and fixes. Never invent results, branch coverage, performance measurements or logs.
- Record evidence as it is produced. The final system test table needs ID, scenario and purpose, input, expected result, actual result, pass/fail and evidence. Compare raw log bytes from separate processes. Measure branch coverage and capture the runtime for the planner evaluation.
- Record material design changes with the requirement ID, reason, alternative, trade-off and verification. Reconcile code, UML, tests and report when changing behaviour. Maintain at least 15 meaningful commits across development without fabricating history.
- Keep course deliverables aligned with the brief. Document exact CLI and test commands, Python version and example scenarios. Use UCB Harvard references, actual code evidence and professionally labelled UML in the final report. Keep the report separate from the source ZIP.
