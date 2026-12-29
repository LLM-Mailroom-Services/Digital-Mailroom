## Board card

<!-- The DMR-0NN card this lands work for. One pull request is one card's scope. -->

## Summary

<!-- What changes and why. Cite the evidence: drift reports, suite results, decisions. -->

## Related issues

<!-- For example: closes #14 -->

## Board discipline

- [ ] The card was claimed before the code, and its status and Evidence are current in `governance/TASKS.md`
- [ ] Commits follow `DMR-0NN: <summary>`
- [ ] Anything found but not delivered has its own card
- [ ] `git status` is clean for the card's scope

## Test gates

Run one package per pytest invocation. See `docs/TESTING.md`.

- [ ] The relevant suite passes for every package touched
- [ ] The full suite passes for significant changes (packaging, imports, cross-cutting refactors, scoring)
- [ ] `python scripts/board_state.py check` passes
- [ ] `python scripts/github_labels.py audit` passes (if labels changed)

Counts (passed / failed / skipped):

## Docs

- [ ] `README.md`, `AGENTS.md`, `governance/TASKS.md` and package docs match the new behavior

## Reviewer notes

<!-- Edge cases, follow-ups, risk. -->
