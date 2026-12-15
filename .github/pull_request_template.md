## What changes

<!-- One or two sentences: what this PR does and why. If it closes an issue, write "Closes #123". -->

## How I tested it

<!-- The commands you ran and what you saw. For panel changes, a screenshot helps a lot. -->

- [ ] `ruff check .` and `mypy src` with no errors
- [ ] `pytest -q` passing, with a new test for what changed
- [ ] Panel change: I opened `/ui` and checked it in the dark and light themes

## Security

ReproMend runs code written by a model and reads production errors. Check what applies:

- [ ] Doesn't weaken the guardrails, the sandbox isolation (internal network, no privileges) or `auto_merge` being off by default
- [ ] Nothing external (error payload, diff, model response) becomes an instruction or a command without going through the external-data markers
- [ ] No key, token or personal data in code, tests or logs
