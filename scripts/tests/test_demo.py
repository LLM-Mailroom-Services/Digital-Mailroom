"""scripts/demo.py: hermetic tests. The pipeline subprocess is replaced by a fake."""

import contextlib
import importlib.util
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SPEC = importlib.util.spec_from_file_location("hub_demo", Path(__file__).resolve().parents[1] / "demo.py")
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)

ROWS = [  # entry_id, doc_id, event, actor, seq, timestamp: interleaved on purpose
    ("a1", "docA", "ingested", "pipeline", 1, "2026-01-01 00:00:01"),
    ("b1", "docB", "ingested", "pipeline", 1, "2026-01-01 00:00:02"),
    ("a2", "docA", "classified", "sorter", 2, "2026-01-01 00:00:03"),
    ("b2", "docB", "classified", "sorter", 2, "2026-01-01 00:00:04"),
    ("b3", "docB", "routed_to_review", "pipeline", 3, "2026-01-01 00:00:05"),
    ("a3", "docA", "archived", "archivist", 3, "2026-01-01 00:00:06"),
    ("a4", "docA", "relations_linked", "relations", 4, "2026-01-01 00:00:07"),
]
SAMPLES = [
    {"doc_type": "contract", "classification_confidence": 0.98, "stage": "archived"},
    {"doc_type": None, "classification_confidence": None, "stage": "review"},
]


class FakePipeline:
    """Stands in for the two pipeline scripts, including the ways they can fail."""

    def __init__(self, *, pilot_rc=0, samples=SAMPLES, report=True, detects=True, verifier_runs=True,
                 pilot_err="no network"):
        self.pilot_rc, self.samples, self.report = pilot_rc, samples, report
        self.detects, self.verifier_runs, self.pilot_err = detects, verifier_runs, pilot_err

    def __call__(self, name, args, work):
        if name == "run_pilot.py":
            with contextlib.closing(sqlite3.connect(work / "mailroom.db")) as con:
                con.execute("CREATE TABLE audit_log (entry_id, doc_id, event, actor, seq, timestamp)")
                con.executemany("INSERT INTO audit_log VALUES (?,?,?,?,?,?)", ROWS)
                con.commit()
            if self.report:
                (work / "pilot_report_1.json").write_text(json.dumps({"samples": self.samples}))
            return subprocess.CompletedProcess([], self.pilot_rc, "", self.pilot_err)
        if not self.verifier_runs:
            return subprocess.CompletedProcess([], 1, "", "ImportError: storage")
        with contextlib.closing(sqlite3.connect(work / "mailroom.db")) as con:
            edited = con.execute("SELECT count(*) FROM audit_log WHERE actor='someone_else'").fetchone()[0]
        return subprocess.CompletedProcess([], int(bool(edited) and self.detects), "[..] legacy checked=2", "")


class DemoTest(unittest.TestCase):
    def run_main(self, fake, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(demo, "run_script", fake), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = demo.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_success_prints_each_documents_own_path_and_exits_zero(self):
        rc, out, _ = self.run_main(FakePipeline())
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertIn("contract           0.98        archived   ingested > classified > archived", lines)
        self.assertIn("unknown            -           review     ingested > classified > routed_to_review", lines)
        self.assertIn("1 archived, 1 review. No model was called.", lines)
        self.assertIn("the edit is caught", out)

    def test_an_edit_the_verifier_misses_fails_the_demo(self):
        rc, out, _ = self.run_main(FakePipeline(detects=False))
        self.assertEqual(rc, 1)
        self.assertIn("NOT CAUGHT", out)

    def test_a_verifier_crash_is_not_reported_as_a_caught_edit(self):
        rc, out, err = self.run_main(FakePipeline(verifier_runs=False))
        self.assertEqual(rc, 1)
        self.assertIn("audit verifier did not run", err)
        self.assertNotIn("caught", out)

    def test_pipeline_failures_explain_themselves(self):
        for fake, message in [
            (FakePipeline(pilot_rc=2), "exit code 2:\nno network"),
            (FakePipeline(report=False), "wrote no report"),
            (FakePipeline(samples=[]), "lists no documents"),
        ]:
            with self.subTest(message):
                rc, _, err = self.run_main(fake)
                self.assertEqual(rc, 1)
                self.assertIn(message, err)

    def test_a_failed_download_says_what_to_do(self):
        # The pipeline's own message when Hugging Face is unreachable or rate-limits the request.
        for refusal in (
            "RuntimeError: cannot resolve revision 'v9.3' of x/y (HfHubHTTPError: 429) - refusing to load",
            "Traceback (most recent call last):\n  ...\nhttpx.HTTPStatusError: Client error '429 Too Many Requests' "
            "for url 'https://huggingface.co/datasets/x/y/resolve/v9.3/train.parquet'\nFor more information check: "
            "https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/429\n",
            "Traceback (most recent call last):\n  ...\nhttpx.ConnectError: [Errno -2] Name or service not known\n",
        ):
            with self.subTest(refusal[-60:]):
                rc, _, err = self.run_main(FakePipeline(pilot_rc=1, pilot_err=refusal))
                self.assertEqual(rc, 1)
                self.assertIn("wait a minute and try again", err)
                self.assertNotIn("Error", err)

    def test_a_document_that_errored_fails_the_demo_and_says_why(self):
        # run_pilot.py exits 0 and writes a row without a stage when one document raises.
        broken = {"filename": "b.txt", "status": "error", "error": "ValueError: bad page"}
        rc, out, err = self.run_main(FakePipeline(samples=[SAMPLES[0], broken]))
        self.assertEqual(rc, 1)
        self.assertIn("b.txt: ValueError: bad page", err)
        self.assertNotIn("Recorded steps", out)

    def test_the_work_folder_is_removed_unless_kept(self):
        made = []
        real = tempfile.mkdtemp

        def record(**kw):
            made.append(Path(real(**kw)))
            return str(made[-1])

        with mock.patch.object(demo.tempfile, "mkdtemp", record):
            self.run_main(FakePipeline())
            _, out, _ = self.run_main(FakePipeline(), "--keep")
        self.assertFalse(made[0].exists())
        self.assertTrue(made[1].exists())
        self.assertIn(str(made[1]), out)
        demo.shutil.rmtree(made[1])

    def test_the_pipeline_never_uses_a_configured_database(self):
        with mock.patch.dict(demo.os.environ, {"DATABASE_URL": "postgresql://prod/db"}):
            env = demo.pipeline_env(Path("/work"))
        self.assertEqual(env["DATABASE_URL"], "")
        self.assertEqual(env["MAILROOM_BASE_DIR"], "/work")


if __name__ == "__main__":
    unittest.main()
