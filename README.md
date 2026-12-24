<img src="docs/assets/readme/hero.svg" alt="Animated banner: envelopes ride a conveyor belt through six gates named Intake, Classify, Extract, Report, Catalog and Archive" width="100%"/>

# Digital Mailroom

**Reads incoming business documents, decides what each one is, pulls out its key facts, and sends the uncertain ones to a person.**

[Case study](https://exios66.github.io/resume/projects/digital-mailroom.html) · [Results](docs/RESULTS.md) · [Architecture](docs/wiki/Architecture.md) · [Dataset](https://huggingface.co/datasets/Lucius-Morningstar/mailroom-dataset) · [Dataset report](https://exios66.github.io/Mailroom-Corpus-EDA/)

Companies receive contracts, claims, letters and corporate filings in one pile. Someone has to work out what each document is, copy out the facts that matter and file it. A large language model (LLM) can do much of that work, but a costly model on every page adds up, and a confident mistake can go unnoticed.

This project sends each document to the cheapest step that can handle it, keeps extra model calls for the documents that need them, and hands the rest to a person. It then measures how often each choice was right.

This was a master's capstone at the University of Wisconsin–Madison (February to December 2026) by [Jack J. Burleson](https://exios66.github.io/resume/) and [Grant Mooslin](https://github.com/grantmooslin). American Family Insurance scoped the problem. None of their documents or data are in this repository; the dataset was built from public sources.

## Results so far

Four models sorted the same 1,000 labeled documents (public filings, public email and synthetic insurance claims) into five types.

| Sorting model | Right type | Right subtype (55 options) | Cost for 1,000 documents |
| :--- | ---: | ---: | ---: |
| **qwen3.7-flash** (the pipeline's default) | **99.8%** | **89.0%** | **$0.83** |
| Luna | 99.8% | 86.1% | $1.25 |
| jev-1.14 | 98.7% | 85.5% | $0.52 (list price) |
| Haiku 5.5 | 98.3% | 84.5% | $5.02 |

The default model matched the best accuracy at a sixth of the cost of the most expensive one. These are development results, not a final exam: 483 of the 1,000 documents had been used in earlier tuning.

Sorting is the part that works well. **The full pipeline is not ready to run unattended.** In end-to-end tests on 180 documents, 38% to 52% went to a person, depending on the set of fields it was asked for. Of the documents it filed on its own, about 16% fell below the project's quality bar on the fields both setups share. With the full set, counting every field, it was 36% (34 of 94). [Results](docs/RESULTS.md) has the details, the sources and what has not worked.

## How it works

```mermaid
flowchart TD
    I[Intake: read and clean the file] ==> C{{Classify: pick one of 5 types}}
    C ==> E{{Extract: fill in the fields for that type}}
    E ==> R[Report, Catalog, Archive: save and log the record]

    C -. unsure .-> S{{Second opinion}}
    S -. now sure .-> E
    E -. unsure of the fields .-> J{{Judge and arbiter}}
    J -. filled or accepted .-> R
    E -. contradicts an earlier record .-> B{{Conflict escalation}}
    B -. settled .-> R

    S -. still unsure .-> H[/A person checks it/]
    J -. still unsure .-> H
    B -. still unsure .-> H
    H -. approved .-> E

    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#1e1b4b
    classDef code fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    classDef person fill:#fef3c7,stroke:#b45309,color:#451a03
    class C,E,S,J,B llm
    class I,R code
    class H person
```

Thick arrows are the path a clear document takes. Dotted arrows are used only when a step is unsure. Purple steps call a language model, blue steps are plain code, and yellow is a person. The one exception is Intake, which also calls a model when the text is messy or very long.

1. **Intake** reads the file and cleans up the text.
2. **Classify** picks one of five types (contract, merger agreement, corporate record, correspondence, insurance claim) and says how confident it is.
3. **Extract** hands the document to a specialist for that type, which fills in a fixed set of fields.
4. **Report, Catalog and Archive** assemble the record, save it and file the document. No model is involved.

Four design choices shape the rest:

- **Models read; code decides where a document goes next.** A model gives an answer and says how sure it is. Plain code in [one file](packages/llm-mailroom/src/graph/routing.py) picks the next step, so each path can be tested.
- **Doubt costs extra, certainty does not.** The second opinion, the judge and the escalation step run only on documents that need them.
- **Conflicts are never settled by "newest wins".** If a document contradicts an earlier record in the same file, the disagreement is escalated and recorded.
- **The log shows tampering.** Each step adds an entry linked to the one before it by a hash, so a later edit to an old record breaks the chain.

It is built on [LangGraph](https://www.langchain.com/langgraph) in Python. The [architecture page](docs/wiki/Architecture.md) covers all 14 nodes and the routes between them.

## Try it

You need Python 3.12 or later and [uv](https://docs.astral.sh/uv/). You do not need an API key.

```bash
git clone --depth 1 https://github.com/LLM-Mailroom-Services/Digital-Mailroom.git
cd Digital-Mailroom
uv sync
uv run sandbox pilot --mock            # runs 11 sample documents through the real pipeline code
uv run sandbox web --demo --pipeline   # shows the live run view in your browser, with made-up data
```

The first command uses a stand-in for the language model, so it shows the parts working together, not accuracy. Two contracts are filed; the other nine documents go to a person, because the stand-in's answers do not pass the pipeline's checks. The second runs until you press Ctrl+C. To use a real model, see the [sandbox guide](packages/local-mailroom-sandbox/README.md).

## What is in this repository

| Package | What it does | Source |
| :--- | :--- | :--- |
| [`llm-mailroom`](packages/llm-mailroom) | The pipeline: sorts, extracts, routes and files documents | [repo](https://github.com/Exios66/llm-mailroom) |
| [`llm-dojo-scoring`](packages/llm-dojo-scoring) | Scores every answer against known labels with fixed rules, not another model | [repo](https://github.com/Exios66/llm-dojo-scoring) |
| [`local-mailroom-sandbox`](packages/local-mailroom-sandbox) | Runs experiments on models, prompts and cost, using local models, rented GPUs or an API | [repo](https://github.com/Exios66/local-mailroom-sandbox) |
| [`The-Mailroom`](packages/The-Mailroom) | Shows each run on screen, as pixel art or a plain dashboard ([site](https://exios66.github.io/The-Mailroom/)) | [repo](https://github.com/Exios66/The-Mailroom) |
| [`mailroom-corpus-eda`](packages/mailroom-corpus-eda) | Checks, describes and publishes the dataset ([report](https://exios66.github.io/Mailroom-Corpus-EDA/)) | [repo](https://github.com/Exios66/Mailroom-Corpus-EDA) |

Each package is developed in its own repository. This one holds a copy of the code that is known to work together, so it can be installed as one set; the source repositories may be ahead of it. They also hold the full records: [experiment reports and run logs](https://github.com/Exios66/local-mailroom-sandbox/tree/main/reports), [dataset analysis](https://github.com/Exios66/Mailroom-Corpus-EDA) and each package's history.

**The dataset** has 3,302 documents: 1,100 insurance claims, 1,000 letters and emails, 600 contracts, 450 corporate records and 152 merger agreements. Of these, 323 are set aside for testing. The claims are synthetic or anonymized. The correspondence comes from the public Enron email archive, so it contains real names.

## Who built it

This was a joint master's capstone, and the repository belongs to the [LLM-Mailroom-Services](https://github.com/LLM-Mailroom-Services) organization they share. Who did what:

- **[Jack J. Burleson](https://exios66.github.io/resume/)** ([@Exios66](https://github.com/Exios66)): system design and primary engineering and development: the architecture, pipeline, scoring, dataset, sandbox, GPU serving and experiments, and Docker deployment.
- **Grant Mooslin** ([@grantmooslin](https://github.com/grantmooslin)): project consultation, scripts for comparing GPU costs, the first version of the sandbox's live floor view, and refinements to the operator desk's Docker setup.

## For contributors

Start with [CONTRIBUTING.md](CONTRIBUTING.md). Package changes are made in the package's own repository first, then imported here.

| Looking for | Go to |
| :--- | :--- |
| Which tests to run | [docs/TESTING.md](docs/TESTING.md) |
| Work in progress | [governance/TASKS.md](governance/TASKS.md) or the [live task board](https://digital-mailroom-theta.vercel.app) |
| Guides, glossary and troubleshooting | [docs/wiki](docs/wiki/Home.md) |
| Release history | [CHANGELOG.md](CHANGELOG.md) |
| Rules for AI coding agents | [AGENTS.md](AGENTS.md) |
| Reporting a security problem | [SECURITY.md](SECURITY.md) |

Released under the [MIT License](LICENSE).
