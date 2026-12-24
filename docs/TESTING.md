# Test-run requirements log

Canonical reference for **which tests to run, when**, across the
Digital-Mailroom monorepo. Read this before running any suite — the goal is
to never run a 5-minute full suite for a one-line docs change, and never
skip the cross-package suite for a change that touches two packages.

Source of truth for the package list: `AGENTS.md` ("Per-package test
suites"). Counts were measured on 2026-12-24 with four workers (`-n 4`) on a
four-core machine. Without `-n 4` the same tests take up to about four times as long.

## Four tiers

| Tier | What it covers | Typical wall time | When |
| --- | --- | --- | --- |
| **1 — surgical** | The single test file/module touched by a change | seconds | Every edit, before committing |
| **2 — package unit** | The full test suite of the one changed package | seconds–minutes | Every non-trivial change to a package |
| **3 — cross-package** | The suites of every package a change touches, plus any package that imports the changed surface | 1–15 min | Cross-package refactors, shared-catalog changes (taxonomy, vendor, dojo), version bumps |
| **4 — full + governance** | All 5 core package suites + `scripts/tests` + board-site JS + the governance gates | ~14 min + gates | Release cuts, CI gate verification, end-of-sprint sweeps |

## Per-package commands (measured)

Run from the repo root against the shared venv. Several packages ship a
top-level `tests` package and collide when batched — run **one package per
invocation**.

| Package | Command | Tests | Wall time |
| --- | --- | --- | --- |
| llm-dojo-scoring | `uv run pytest packages/llm-dojo-scoring/tests -q` | 4447 pass / 2 skip | ~25 s |
| llm-mailroom | `uv run pytest packages/llm-mailroom/src/tests -q` | 4417 pass / 38 skip | ~2:20 |
| local-mailroom-sandbox | `(cd packages/local-mailroom-sandbox && SANDBOX_ALLOW_FOREIGN_CHECKOUT=1 uv run pytest tests -q)` | 8029 pass / 32 skip / 2 known failures | ~9:30 |
| The-Mailroom | `uv run pytest packages/The-Mailroom/tests -q` | 643 pass / 3 skip | ~10 s |
| mailroom-corpus-eda | `uv run pytest packages/mailroom-corpus-eda/tests -q` | 1188 pass / 78 skip | ~1:30 |
| hub governance tooling | `python3 -m unittest discover scripts/tests` | 131 pass | ~30 s |
| board-site API | `(cd board-site && node tests/api.test.js)` | 36 checks | <1 s |
| board-site deploy filter | `(cd board-site && node tests/ignore-build.test.js)` | 4 checks | <1 s |

The sandbox suite must run from its own folder: its tests open files relative
to it, and its preflight expects the git root to be that folder unless
`SANDBOX_ALLOW_FOREIGN_CHECKOUT=1` is set.

**Known failures.** Two sandbox tests fail in this workspace,
`test_lazy_release_with_broken_required_export_falls_back` and
`test_lazy_release_missing_a_required_name_falls_back` in
`tests/test_dojo_source.py`. They fake an installed dojo, and the real one is
already installed here. The same two fail in a copy of the standalone source run
with this environment, so the fix belongs there (DMR-122). `tests/test_job_trace_pack.py`
also fails inside a Claude Code shell, because it reads the `CLAUDECODE` variable;
run it with `env -u CLAUDECODE`.

Skips: llm-mailroom's `docs/examples/samples/manifest.csv` skips and
corpus-eda's `data/parquet` skips mean the real-sample and real-corpus tests do
not run in a fresh checkout.

**No CI workflow runs any of these suites** — the local run is the gate.

## Historical seven-member measurements (2026-10-21, before DMR-093)

The two feeder rows below were measured in the seven-member checkout on
2026-10-21, before DMR-093 pruned the feeds (#167, merged 2026-10-23). The
seven-member four-tier sweep then took ~13.5 minutes plus gates under `--cov`.

| Preserved package | Historical command | Tests | Wall time |
| --- | --- | --- | --- |
| claims-data-eda | `uv run pytest packages/claims-data-eda/tests -q` | 40 pass | ~10 s |
| Enron-Evaluation-Environment | `uv run pytest packages/Enron-Evaluation-Environment/tests -q` | 87 pass | ~12 s |

Run these commands only in a separate checkout of the complete preserved
workspace: [Enron](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/tree/feature/enron-evaluation-environment/packages/Enron-Evaluation-Environment), [claims](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/tree/feature/claims-data-eda/packages/claims-data-eda), commit `59c879d9fb4480084e53137e2e9fb25650933944`.
#162 left both package trees byte-identical before #167 removed them. Keep the package-local ignores and tracked
sample PDFs when restoring. Do not overlay the old root pyproject, lock or
sync manifest onto current main; reconcile those contracts explicitly.



> The sandbox and llm-mailroom are the long poles. Add `-n 4` to run on four
> workers. llm-mailroom sub-suites can be targeted for
> faster surgical feedback: `src/tests/test_observability.py`,
> `src/tests/test_agents/`, `src/tests/test_doc_inventories.py`, etc.

## Change-type → required-suite matrix

| Change type | Tier | Which suites |
| --- | --- | --- |
| Docs/markdown/`.gitignore`/comment only | **1** | None required (surgical if the file has a test) |
| Single-function fix in one package | **2** | That package's full suite |
| New test file | **1** | The new file itself + the package it tests |
| Prompt/template text change (prompts.py, `*.docclass.md`, docclass_prompts.py) | **3** | llm-dojo-scoring + The-Mailroom (both carry prompt surfaces) + llm-mailroom if `doc_inventories`/guards are affected |
| Taxonomy/catalog change (corpus.py, sorter_agent.py, taxonomy.yaml, `taxonomy_parity.py`) | **3** | llm-dojo-scoring + llm-mailroom + The-Mailroom + **`python scripts/taxonomy_parity.py`** |
| Shared-package change (llm-dojo-scoring, vendor/ snapshots) | **3** | The changed package + every dependant (llm-mailroom, sandbox) + sandbox `test_vendor_drift.py` |
| Version bump / pin change | **3** | All packages referencing the pin + `docs/wiki/Releases.md` + `release_chain.py check` |
| Board/tooling change (scripts/, board-site/) | **2–3** | `scripts/board_state.py check`, `board-site/tests/*.test.js`, relevant script tests |
| Multi-package refactor | **3** | Every touched package's full suite |
| Release cut / sprint sweep | **4** | All 5 core package suites + `scripts/tests` + board-site JS + all governance gates below |

## Governance gates (always run on governance/tooling changes and at tier 4)

```bash
python scripts/board_state.py check          # board invariants; 0 errors expected
python scripts/github_labels.py audit        # label taxonomy
python scripts/audit_references.py           # no stale Exios66/mailroom-dev references
python scripts/taxonomy_parity.py            # doc-class + subclass taxonomy 
python scripts/release_chain.py check        # hub release-chain invariants 
```

## Notes

- **Network-free by default.** The suites use local fixtures and the local HF
  cache; only explicit `--live` / integration flags touch the network.
- **Pipeline wheel-smoke prerequisite.** Its isolated wheel build uses
  `uv build --offline`, so a fresh uv cache must first contain the build-backend
  requirements (`setuptools` and `wheel`). During environment setup, seed them
  with `uv build --no-sources --wheel --out-dir /tmp/mailroom-wheel-seed packages/llm-mailroom` before the offline suite. Keep the test's offline build
  and runtime socket guards enabled.
- **Vendor drift:** if you touch `packages/llm-mailroom` or
  `packages/llm-dojo-scoring`, the sandbox vendor tree MUST be refreshed in
  the same commit (`python
  scripts/sync_vendor.py` from the repo root) or `test_vendor_drift.py` fails.
- **Cross-repo:** the standalone `LLM-Mailroom-Services/eval-environment`
  repo (144 tests) has its own gate; run `uv run pytest` there after a dojo
  change that alters its wiring.
- **Timestamps in evidence:** board cards and commit messages use UTC
  (ISO-8601, `%Y-%m-%dT%H:%M:%SZ`).
