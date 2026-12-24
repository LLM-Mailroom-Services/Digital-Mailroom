#!/usr/bin/env python3
"""Run five sample documents through the real pipeline and show what happened.

    uv run python scripts/demo.py

No API key and no model cost: a stand-in replaces the language model and returns
canned answers. Everything else is the real code: the LangGraph pipeline, the
routing, the catalog database, the archive and the audit log. The documents, one
per type, come from the public dataset on Hugging Face, so the first run needs
internet access. Output goes to a temporary folder that is removed afterwards
(``--keep`` leaves it in place).

The run proves the wiring, not the accuracy: the stand-in is told the answers.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT / "packages" / "llm-mailroom" / "src"
# Audit events that belong to a document's own path (relation links are added afterwards).
STEPS = ("ingested", "classified", "extracted", "archived", "routed_to_review")


class DemoError(RuntimeError):
    """The demo could not produce a result; the message says why."""


def pipeline_env(work: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        PYTHONPATH=str(PIPELINE),
        MAILROOM_BASE_DIR=str(work),
        DATABASE_URL="",  # never touch a configured database: use SQLite in the work folder
        MAILROOM_RELATIONS_EMBEDDINGS="0",  # skips a model download
        OTEL_SDK_DISABLED="true",
        HF_HUB_DISABLE_PROGRESS_BARS="1",
    )
    return env


def run_script(name: str, args: list[str], work: Path) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(PIPELINE / "scripts" / name), *args]
    return subprocess.run(cmd, cwd=work, env=pipeline_env(work), capture_output=True, text=True)


def load_report(work: Path) -> list[dict]:
    reports = sorted(work.glob("pilot_report_*.json"))
    if not reports:
        raise DemoError("the pipeline wrote no report")
    samples = json.loads(reports[-1].read_text(encoding="utf-8")).get("samples") or []
    if not samples:
        raise DemoError("the pipeline report lists no documents")
    return samples


def audit_paths(db: Path) -> list[list[str]]:
    """The recorded steps of each document, in the order the documents arrived."""
    paths: dict[str, list[str]] = {}
    with closing(sqlite3.connect(db)) as con:
        for doc_id, event in con.execute("SELECT doc_id, event FROM audit_log ORDER BY timestamp, seq"):
            if event in STEPS:
                paths.setdefault(doc_id, []).append(event)
    return list(paths.values())


def chains_ok(work: Path) -> bool:
    """Run the pipeline's own verifier: exit 0 means every hash matched, 1 means a break."""
    done = run_script("verify_audit_chains.py", [], work)
    if done.returncode not in (0, 1) or "legacy" not in done.stdout:
        raise DemoError(f"the audit verifier did not run:\n{done.stderr[-800:]}")
    return done.returncode == 0


def tamper(db: Path) -> str:
    """Change who classified the first document, as someone covering their tracks might."""
    with closing(sqlite3.connect(db)) as con:
        row = con.execute(
            "SELECT entry_id FROM audit_log WHERE event = 'classified' ORDER BY timestamp LIMIT 1"
        ).fetchone()
        if row is None:
            raise DemoError("the audit log has no classification to alter")
        con.execute("UPDATE audit_log SET actor = 'someone_else' WHERE entry_id = ?", row)
        con.commit()
    return row[0]


def table(samples: list[dict], paths: list[list[str]]) -> str:
    lines = [f"{'Document type':<19}{'Confidence':<12}{'Outcome':<11}Recorded steps"]
    by_index = paths + [[]] * (len(samples) - len(paths))
    for sample, path in zip(samples, by_index):
        conf = sample.get("classification_confidence")
        lines.append(
            f"{sample.get('doc_type') or 'unknown':<19}"
            f"{'-' if conf is None else format(conf, '.2f'):<12}"
            f"{sample.get('stage') or 'unknown':<11}{' > '.join(path) or '-'}"
        )
    return "\n".join(lines)


def run(work: Path) -> int:
    print("Running five documents, one per type, through the pipeline (about 15 seconds)...\n")
    done = run_script("run_pilot.py", ["--mock", "--dataset", "hf", "--per-class", "1"], work)
    # The model is a stand-in, so the only thing the run fetches is the sample documents:
    # a failed revision lookup or any httpx error means that download failed.
    if done.returncode != 0 and re.search(r"cannot resolve revision|^httpx\.\w+:", done.stderr, re.M):
        raise DemoError(
            "the sample documents could not be downloaded from Hugging Face.\n"
            "Check your internet connection, or wait a minute and try again: the site limits frequent requests."
        )
    if done.returncode != 0:
        raise DemoError(f"the pipeline stopped with exit code {done.returncode}:\n{done.stderr[-800:]}")
    samples = load_report(work)
    errors = [f"{s.get('filename') or 'a document'}: {s.get('error')}" for s in samples if s.get("status") == "error"]
    if errors:  # the pipeline itself still exits 0, and the table below needs every document
        raise DemoError("the pipeline could not process every document:\n" + "\n".join(errors))
    print(table(samples, audit_paths(work / "mailroom.db")))
    outcomes = Counter(s.get("stage") or "unknown" for s in samples)
    print("\n" + ", ".join(f"{n} {name}" for name, n in outcomes.most_common()) + ". No model was called.")

    before = chains_ok(work)
    print(f"\nAudit log check: {'every record matches its hash' if before else 'BROKEN'}.")
    tamper(work / "mailroom.db")
    caught = not chains_ok(work)
    print(f"After editing one old record: {'the check fails, so the edit is caught' if caught else 'NOT CAUGHT'}.")
    return 0 if before and caught else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run five sample documents through the pipeline, without an API key.")
    parser.add_argument("--keep", action="store_true", help="keep the output folder and print where it is")
    args = parser.parse_args(argv)
    work = Path(tempfile.mkdtemp(prefix="mailroom-demo-"))
    try:
        return run(work)
    except DemoError as exc:
        print(f"Demo failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if args.keep:
            print(f"\nOutput kept in {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
