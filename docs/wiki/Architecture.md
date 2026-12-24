# Architecture

## The map

```
Corpus feeds ────────────────> llm-mailroom (14-node pipeline)
                                     ▲             │
local-mailroom-sandbox ── executes ────┘             │ uses
  offline/local + Modal/vLLM GPU harness            ▼
  │                                         llm-dojo-scoring
  └────────────── uses scoring ─────────────> ALL engine + metrics

llm-mailroom ────────────────┐
local-mailroom-sandbox ──────┴── Langfuse / API ──> The-Mailroom
                                                  shared visualizer

Committed standalone sources ── import ──> Digital-Mailroom packages/
Imported workspace packages ── generate ─> sandbox vendor snapshots
Digital-Mailroom owns hub wiring, governance, board, and integration tooling.
```

Standalone **llm-dojo-scoring owns ALL scoring engine logic and metrics**;
standalone **llm-mailroom owns the 14-node pipeline**. Standalone
**local-mailroom-sandbox is the core offline/local and Modal/vLLM GPU testing
interface that executes that pipeline**. Standalone **The-Mailroom is the
shared visualizer used by BOTH llm-mailroom and sandbox through Langfuse/API**.

Digital-Mailroom imports committed authoritative package sources and generates
vendors. Implement package changes in the owning standalone source first;
never duplicate the pipeline or scorer in the hub, edit imported package or
vendor copies as implementation sources, or push hub implementations back.
Hub-owned wiring, governance, board, and integration tooling remain here.
See [[Sub-Package-Sync]] and [[Releases]] for import and release gates.

## Every repository, with links

Five core packages are imported into this hub (`packages/`) as git subtrees
from authoritative standalone `Exios66/*` repositories (four built, one
virtual). Two core packages and the two external corpus feeds have GitHub
Pages sites.

> **Pruned in DMR-079:** `llm-entity-extraction` and `llm-mailroom-graph`
> are standalone `Exios66/*` repos only (no longer synced); `agent-mailroom`
> is preserved on branch `feature/agent-mailroom`. Hub `v0.8.0` is the last
> release containing them.

| Layer | Repository | GitHub Pages |
| --- | --- | --- |
| Hub (integration, this repo) | [LLM-Mailroom-Services/Digital-Mailroom](https://github.com/LLM-Mailroom-Services/Digital-Mailroom) | — |
| Hub — served board (`board-site/`, Vercel) | [digital-mailroom-theta.vercel.app](https://digital-mailroom-theta.vercel.app) | — |
| Corpus EDA + HF upload helpers | [Exios66/Mailroom-Corpus-EDA](https://github.com/Exios66/Mailroom-Corpus-EDA) | [exios66.github.io/Mailroom-Corpus-EDA](https://exios66.github.io/Mailroom-Corpus-EDA/) |
| Shared scoring engine | [Exios66/llm-dojo-scoring](https://github.com/Exios66/llm-dojo-scoring) | — |
| LangGraph pipeline | [Exios66/llm-mailroom](https://github.com/Exios66/llm-mailroom) | — |
| Pixel-art visualizer console | [Exios66/The-Mailroom](https://github.com/Exios66/The-Mailroom) | [exios66.github.io/The-Mailroom](https://exios66.github.io/The-Mailroom/) (opens the terminal view at `/terminal/`; pixel console at `/pixel/`) |
| Local-first LLM sandbox | [Exios66/local-mailroom-sandbox](https://github.com/Exios66/local-mailroom-sandbox) | — |

## External corpus feeds and preserved checkouts

Enron and claims remain usable standalone feeds; their datasets, taxonomy and
published sites retain their identities. DMR-093 removed their local copies
from the active workspace (#167, merged 2026-10-23). Both preservation
branches point to `59c879d9fb4480084e53137e2e9fb25650933944`, the last commit
that carried the complete package trees.

| Layer | Repository | GitHub Pages |
| --- | --- | --- |
| Corpus feed | [Exios66/Enron-Evaluation-Environment](https://github.com/Exios66/Enron-Evaluation-Environment) | [exios66.github.io/Enron-Evaluation-Environment](https://exios66.github.io/Enron-Evaluation-Environment/) |
| Corpus feed | [Exios66/claims-data-eda](https://github.com/Exios66/claims-data-eda) | [exios66.github.io/claims-data-eda](https://exios66.github.io/claims-data-eda/) |

Browse [Enron's preserved package](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/tree/feature/enron-evaluation-environment/packages/Enron-Evaluation-Environment) or
[claims' preserved package](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/tree/feature/claims-data-eda/packages/claims-data-eda). Use a separate checkout of the
preservation branch for its original complete workspace (including the old
hub chart generator). To selectively restore a package, reconcile membership,
sync entries, dependencies and tests explicitly; keep current root metadata.
The earlier `feature/agent-mailroom` preservation branch remains unchanged.

## The 14-node pipeline (llm-mailroom)

This describes the pipeline version in this repository. The nodes and edges are in
[`graph/build_graph.py`](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/blob/main/packages/llm-mailroom/src/graph/build_graph.py)
and the decisions between them in
[`graph/routing.py`](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/blob/main/packages/llm-mailroom/src/graph/routing.py).

```mermaid
flowchart TD
    start([Document arrives]) ==> intake[intake<br/>read, clean, register]
    intake ==> classify{{classify<br/>pick 1 of 5 types}}
    classify ==>|confident| extract{{extract<br/>specialist for that type}}
    extract ==>|confident and valid| compile_report[compile_report<br/>assemble the record]
    compile_report ==> catalog_write[catalog_write]
    catalog_write ==> archive[(archive<br/>and hash-chained log)]

    classify -->|not confident| retry_classify{{retry_classify<br/>once}}
    retry_classify -->|confident| extract
    retry_classify -->|still unsure| review_classify{{review_classify<br/>second opinion}}
    review_classify -->|confident| extract
    review_classify -->|unsure| human_review[/human_review/]
    review_classify -.->|optional mode| classification_arbiter{{classification_arbiter}}
    classification_arbiter -.-> extract
    classification_arbiter -.-> human_review

    extract -->|low confidence, invalid or empty| retry_extract{{retry_extract<br/>up to twice}}
    extract -->|borderline confidence| judge_verify{{judge_verify<br/>looks for gaps}}
    extract -->|contradicts the matter file| boss_escalation{{boss_escalation<br/>rules on the conflict}}
    retry_extract -->|confident and valid| compile_report
    retry_extract -->|borderline, or still unsure| judge_verify
    retry_extract -->|contradicts the matter file| boss_escalation
    judge_verify -->|complete| compile_report
    judge_verify -->|gaps found| arbiter{{arbiter<br/>accept, retry or hand over}}
    arbiter -->|retry with a fix list| retry_extract
    arbiter -->|accept| compile_report
    arbiter -->|hand over| human_review
    boss_escalation -->|settled| compile_report
    boss_escalation -->|unsure| human_review

    human_review -->|approved, with the type corrected if needed| extract
    human_review -->|rejected| failed([Failed bin])

    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#1e1b4b
    classDef code fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    classDef person fill:#fef3c7,stroke:#b45309,color:#451a03
    class classify,retry_classify,review_classify,classification_arbiter,extract,retry_extract,judge_verify,arbiter,boss_escalation llm
    class intake,compile_report,catalog_write,archive code
    class human_review person
```

Thick lines are the path a clear document takes. Purple nodes call a language
model, blue nodes are plain code, and yellow is a person. `intake` calls a model
only for messy or long text.

Left out of the diagram to keep it readable:

- `classify` and `retry_classify` go straight to `human_review` for an unknown type
  or very low confidence after the retry.
- `extract` and `retry_extract` go straight to `human_review` for an unsupported
  type, or when the result is still invalid or empty after its retries.
- An approved document is extracted again from scratch. The rejected fields are not reused.
- In scored test runs, a known wrong type is sent to `review_classify` or a person.
- The judge or the arbiter can clear a document only if the extraction is no
  longer unsure and no conflict is open. Otherwise it goes to a person.
- `compile_report` goes to `human_review` if the record could not be assembled.
- Model steps retry themselves on a provider error, within a fixed budget.
- A run that crashes or exceeds its time or token budget goes to the failed bin.

Confidence cutoffs differ by document type and live in
[`config/taxonomy.yaml`](https://github.com/LLM-Mailroom-Services/Digital-Mailroom/blob/main/packages/llm-mailroom/src/config/taxonomy.yaml).

Three design points worth knowing:

- **Review survives a restart.** The parked file, its manifest and its catalog row
  are saved before the run pauses, so a decision can be replayed from the manifest.
- **The audit log is tamper-evident, not tamper-proof.** Each entry stores a
  SHA-256 hash over its own content and the previous entry's hash.
  `verify_audit_chains.py` finds any edited entry. The hash has no secret key, so
  someone with full database access could rebuild a whole chain.
- **Scoring measures; it does not decide.** The dojo scores a finished run. No
  score changes where a document goes.

Two flows run outside the graph: the **Gmail triage lane** (a free model for
single-document email uploads) and the **relations clerk** (links related
documents after archiving, by fixed rules, with an optional model step).

## Repository layout

```
Digital-Mailroom/
├── AGENTS.md                    # workspace conventions (read before editing)
├── governance/TASKS.md          # the task board (single source of truth)
├── board-site/                  # served Kanban dispatch board (Vercel deploy root)
├── scripts/                     # sync_packages.py, board_state.py, github_labels.py, release_chain.py
├── .github/                     # YAML issue/PR templates, labels.json, CI workflow
├── .opencode/agents/            # specialist subagent roster (see [[Subagents]])
├── docs/wiki/                   # THIS wiki (version-controlled; sync-wiki.sh)
└── packages/                    # five imported core directories (git subtrees)
```

The specialist subagent roster (Task tool) and its rules are documented in
[[Subagents]].

Heavy assets (docs demos/screenshots, example PDFs, report archives) are
pruned from the monorepo; the exceptions are the corpus-eda EDA
deliverables, tracked in full per human directive (HUB-008).
