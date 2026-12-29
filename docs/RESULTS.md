# Results

What has been measured, how far each number can be trusted, and what has not worked. Every figure links to the report it came from, fixed to the commit that holds it.

"Development" means the documents, or some of them, were also used while prompts and cutoffs were being tuned. A held-out result would use documents nobody had tuned on. **There is no held-out result for the full pipeline yet.**

The tests ran on newer versions of the packages than the copies in this repository, so running this copy may give different numbers. The code, run logs and full reports are in the linked source repositories.

## Sorting: four models, same 1,000 documents

Measured 2026-12-02 on development documents.

| Model | Right type | Right subtype | Cost | Median time per document |
| :--- | ---: | ---: | ---: | ---: |
| qwen3.7-flash | 99.8% | 89.0% | $0.83 | 2.0 s |
| Luna | 99.8% | 86.1% | $1.25 | 0.5 s |
| jev-1.14 | 98.7% | 85.5% | $0.52 | 0.4 s |
| Haiku 5.5 | 98.3% | 84.5% | $5.02 | 1.5 s |

[Full report](https://github.com/Exios66/local-mailroom-sandbox/blob/b878486f58d1b3581505b7a9f73b969e9736ffde/reports/campaigns/rb1/rb1-cmp1000-sorter-vs-decision/analysis/rb1-cmp1000-full-all-arms.comparison.md)

How to read it:

- 483 of the documents had been read during earlier prompt work, so expect lower accuracy on new documents.
- The gap between qwen3.7-flash and Haiku 5.5 is 1.5 points, with a 95% confidence interval of 0.7 to 2.3.
- The subtype column depends on label quality. qwen3.7-flash scored 80.3% before 119 labels were reviewed and corrected.
- The report's folder also has a summary with lower scores for jev-1.14 and Luna. It appears to count documents sent to a person as wrong, which this table does not.
- jev-1.14's cost is its list price; the others are what the provider billed. It also refused one document as too long, which counts as wrong.
- The report also counts how many documents each model would send to a person. Those counts are left out here because the confidence cutoffs were set for qwen3.7-flash, which makes the other models look worse than they are.

## The whole pipeline: 180 documents

Measured 2026-12-09 on development documents, with provisional labels that had not all been reviewed. Two sets of fields were tested on the same documents: the full set, and an experimental shorter one that is not in this repository.

| Measure | Full field set | Shorter field set | Target |
| :--- | ---: | ---: | ---: |
| Sent to a person | 47.8% (52.2% when run again) | 38.3% | 5% or less |
| Filed on its own, but scored below the 90% quality bar on the fields both sets share | 16.5% (15 of 91) | 15.9% (17 of 107) | 2% or less |

Judged on all of its own fields, the full set did worse: 34 of the 94 documents it filed fell below the bar. It read contracts better than the shorter set. The shorter set cost $0.96 for all 180 documents.

[Full report](https://github.com/Exios66/local-mailroom-sandbox/blob/b777213dd5e4c55c6f16b8d37cb07bd3bd696036/reports/core-only/core-vs-legacy-eval180-dev.md) · [where the targets are set](https://github.com/Exios66/local-mailroom-sandbox/blob/ecfbe50993ff7e81b25102e9311b04f245b2be67/docs/audits/2026-11-28-rc11-live-smokes.md)

Both main measures miss the project's own release targets by a wide margin. Someone should check what the pipeline files until that changes.

## Running the models on rented GPUs

- **Two GPUs with more requests at once doubled the speed at about the same cost per document.** On the same 250 documents, going from one GPU to two and from 8 requests at a time to 32 raised throughput from 10.4 to 20.7 documents a minute. The GPU cost stayed at about $0.0013 each. Each document waited 1.4 to 1.8 times longer for its answer. The second GPU alone does not double the speed; the larger number of requests matters too. [Report](https://github.com/Exios66/local-mailroom-sandbox/blob/ecfbe50993ff7e81b25102e9311b04f245b2be67/reports/SAND-37/READER-REPORT.md)

## What has not worked

- **Merger agreements.** They are far longer than the self-hosted model can read at once. Its best run answered 14% of the deal-term questions correctly, up from 3.5%. Several settings changed together between the two runs, including splitting each agreement into overlapping sections, so the report cannot say which one helped. [Report](https://github.com/Exios66/local-mailroom-sandbox/blob/ecfbe50993ff7e81b25102e9311b04f245b2be67/reports/SAND-37/READER-REPORT.md)
- **Letting a second model approve extractions.** One experiment asked a separate model to accept or reject each set of extracted fields. Over 910 documents, 5.7% of the sets it accepted were good, against 11.3% of all of them. Accepting at random would have done better. [Report](https://github.com/Exios66/local-mailroom-sandbox/blob/ecfbe50993ff7e81b25102e9311b04f245b2be67/reports/decisions/04-extraction-gate.md)

## How answers are scored

[`llm-dojo-scoring`](../packages/llm-dojo-scoring) compares each answer with a known label using fixed rules, so the same answer always gets the same score and two prompts can be compared fairly. The scorer calls no language model. The pipeline has a model-based judge of its own, which was switched on for the 180-document tests: it helps decide whether a document can be filed, and it does not set these scores. Each run records the dataset version and code version it used.

The labels come from the [dataset](https://huggingface.co/datasets/Lucius-Morningstar/mailroom-dataset): 3,302 documents, of which 323 are set aside for testing. That test set has been looked at before, so it is not an untouched final exam.
