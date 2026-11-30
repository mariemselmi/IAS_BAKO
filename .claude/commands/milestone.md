---
description: Build the next (or a named) ML milestone from docs/ml/MILESTONES.md
argument-hint: "[M0..M9]"
---

Milestone: $ARGUMENTS (if empty, take the first one whose Status is not `done`).

1. Read its section in `docs/ml/MILESTONES.md` and the parts of `docs/ml/ARCHITECTURE.md` and `docs/ml/PROPOSAL.md` it points to. Set its Status to `in progress`.
2. Give a short plan (files, tests) and wait for my OK.
3. Build it inside `ml/` only. Write the tests named in "Done when" first or alongside.
4. Run `.venv/bin/python -m pytest ml/tests` and `.venv/bin/python -m pytest tests`. Fix until both pass.
5. Check every "Done when" item and report each as met or not, with the numbers and data counts.
6. Set Status to `done`, then commit: `M<n>: <what was built>`. Do not push.
