"""Taxonomy parity gate: reads the real packages, and still catches drift.

The gate went red on main when the dojo modules moved into subpackages and
their class lists became computed values. These tests run it on the checkout
and on copies with one planted fault each.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "taxonomy_parity", ROOT / "scripts" / "taxonomy_parity.py"
)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)

DOJO_PACKAGE = "packages/llm-dojo-scoring/llm_dojo_scoring"
REGISTRY = f"{DOJO_PACKAGE}/schemas/doc_classes.py"
SINGLE_FILES = (
    gate.HF_CORPORA, gate.TAXONOMY_YAML, gate.MAILROOM_SORTER, gate.MAILROOM_GRAPH,
    gate.V7_TAXONOMY_DOC, gate.SANDBOX_FIXTURE, gate.MAILROOM_DOC_INVENTORIES,
    gate.THE_MAILROOM_SCHEMA,
)


class TaxonomyParityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for rel in SINGLE_FILES:
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, target)
        shutil.copytree(
            ROOT / DOJO_PACKAGE, self.root / DOJO_PACKAGE,
            ignore=shutil.ignore_patterns("__pycache__"),
        )

    def edit(self, rel, old, new):
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_checkout_is_in_parity(self):
        self.assertEqual(gate.run_checks(ROOT), [])

    def test_dojo_values_are_the_live_five(self):
        corpus = gate.load_dojo_values(ROOT)[gate.DOJO_CORPUS]
        self.assertEqual(
            sorted(corpus["CORPUS_DOC_TYPES"]),
            ["contract", "corporate_record", "correspondence", "insurance_claim",
             "merger_agreement"],
        )

    def test_unknown_subclass_in_dojo_catalog_is_drift(self):
        self.edit(gate.DOJO_CORPUS, '        "inpatient",', '        "inpatient",\n        "dental",')
        problems = gate.run_checks(self.root)
        self.assertTrue(problems)
        self.assertTrue(all("dental" in p and gate.DOJO_CORPUS in p for p in problems), problems)

    def test_class_missing_from_visualizer_contract_is_drift(self):
        path = self.root / gate.THE_MAILROOM_SCHEMA
        contract = json.loads(path.read_text(encoding="utf-8"))
        contract["doc_classes"] = [
            c for c in contract["doc_classes"] if c["key"] != "merger_agreement"
        ]
        path.write_text(json.dumps(contract), encoding="utf-8")
        (problem,) = gate.run_checks(self.root)
        self.assertIn("missing=['merger_agreement']", problem)

    def test_unimportable_registry_is_an_error_not_a_pass(self):
        (self.root / REGISTRY).write_text("raise RuntimeError('boom')\n", encoding="utf-8")
        with self.assertRaisesRegex(gate.Drift, "do not import: RuntimeError: boom"):
            gate.run_checks(self.root)

    def test_removed_or_renamed_constant_is_an_error_not_a_pass(self):
        with (self.root / gate.DOJO_MAILROOM).open("a", encoding="utf-8") as fh:
            fh.write("\nRENAMED = HUB_SUBCLASS_INVENTORIES\ndel HUB_SUBCLASS_INVENTORIES\n")
        with self.assertRaisesRegex(gate.Drift, "HUB_SUBCLASS_INVENTORIES not found"):
            gate.run_checks(self.root)


if __name__ == "__main__":
    unittest.main()
