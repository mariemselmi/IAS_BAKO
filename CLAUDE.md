# CLAUDE.md

We are adding an ML layer (`ml/`) on top of the team's working hybrid build record for BAKO Motors (IEEE TSYP14 IAS Challenge). Deadline: 12 Dec 2026.

Read before working: `docs/ml/MILESTONES.md` (what to build next), `docs/ml/PROPOSAL.md` (what and why), `docs/ml/ARCHITECTURE.md` (how), `docs/ml/PROJECT_CONTEXT.md` (the existing system).

## Hard rules

- **Build on top, never change the existing project.** Do not edit `backend/`, `src/`, `firmware/`, `ui/`, `tools/`, `tests/`, `config/`, `data/`, `requirements.txt`, `README.md`, `.gitignore`. All new code goes in `ml/`, docs in `docs/ml/`. If the existing code needs a change, add it to the requests table in `docs/ml/PROPOSAL.md` and work around it.
- Import the team's code (for example `src.can_decoder`), never copy it.
- The team database `var/bako.db` is read-only (`file:...?mode=ro`). Write back only through `POST /api/events`. `publish` stays `false` by default.
- Every model has a rule baseline and ships only if it beats it (bootstrap interval above 0). Otherwise the rule ships.
- Label every row and result `real`, `augmented` or `synthetic`. Never post or report synthetic or augmented results as BAKO results.
- Privacy: `user` is never a feature; no group under 3 operators.
- No BAKO data to external APIs or LLMs.

## Workflow

- One milestone at a time from `docs/ml/MILESTONES.md`. Plan briefly, build, test, update its Status.
- Before finishing a milestone: `pytest ml/tests` and the team's `python -m pytest tests` both pass.
- Ask before adding a dependency not listed in `ml/requirements.txt`.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r ml/requirements.txt
.venv/bin/python -m backend                              # team backend :8000, gateway TCP :5000
.venv/bin/python tools/gateway_sim.py --fault-at 30      # replays the real capture
.venv/bin/python -m ml --team-db var/bako.db --port 8001 # ML service, /ml page
.venv/bin/python -m pytest ml/tests && .venv/bin/python -m pytest tests
```

## Git

- Work on branch `ml-layer` (or a short branch off it). Never commit to or push `main`.
- Commit at the end of each milestone, message `M<n>: <what was built>`.
- Commits are made as the user with the git identity already configured. Never change `user.name` or `user.email`. Add no `Co-Authored-By`, "Generated with Claude" or session-link lines to commits or PRs.

## Style

Plain, simple language in code comments and docs. No em dashes. Targets are never written as results.
