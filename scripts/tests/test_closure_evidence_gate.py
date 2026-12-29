"""DMR-125: a card may only close with evidence (commit or PR + test result)."""

import sys
import unittest
from pathlib import Path

# By path: llm-mailroom installs its own `scripts` package, which hides this one.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import board_state  # noqa: E402

REAL_COMMIT = board_state.run(["git", "rev-parse", "--short=8", "HEAD"]).stdout.strip()


def state_with(*cards):
    open_cards = [c for c in cards if c.section == "open"]
    archived = [c for c in cards if c.section == "archive"]
    return board_state.BoardState(board_path="TASKS.md", read_at="", head=None, head_dirty=False,
                                  open_cards=open_cards, archived_cards=archived)


def archived(card_id, date, evidence):
    return board_state.Card(id=card_id, section="archive", lane="done", task=evidence,
                            evidence=evidence, archived_date=date)


def codes(findings):
    return [(f.code, f.severity, f.card) for f in findings]


class TestClosureEvidenceGate(unittest.TestCase):
    gate = board_state.EVIDENCE_GATE_FROM

    def test_gated_card_without_evidence_is_an_error(self):
        card = archived("DMR-901", self.gate, "DELIVERED: the docs page.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-901")])
        self.assertIn("commit", found[0].message)
        self.assertIn("test result", found[0].message)

    def test_gated_card_with_commit_but_no_test_result_is_an_error(self):
        card = archived("DMR-902", self.gate, f"DELIVERED (commit `{REAL_COMMIT}`).")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-902")])
        self.assertNotIn("no commit", found[0].message)

    def test_unknown_commit_does_not_count(self):
        card = archived("DMR-903", self.gate, "DELIVERED (commit `deadbee1`); 12 passed.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-903")])

    def test_commit_plus_test_result_passes(self):
        card = archived("DMR-904", self.gate, f"DELIVERED (commit `{REAL_COMMIT}`); scripts/tests 40 passed.")
        self.assertEqual(board_state.closure_evidence_findings(state_with(card)), [])

    def test_pr_link_plus_tests_na_passes(self):
        card = archived("DMR-905", self.gate,
                        "DELIVERED in https://github.com/LLM-Mailroom-Services/Digital-Mailroom/pull/241; "
                        "tests: n/a (docs only).")
        self.assertEqual(board_state.closure_evidence_findings(state_with(card)), [])

    def test_explicit_no_code_closure_passes(self):
        card = archived("DMR-906", self.gate, "no-code: merged into another card's scope.")
        self.assertEqual(board_state.closure_evidence_findings(state_with(card)), [])

    def test_open_done_row_is_gated_regardless_of_date(self):
        card = board_state.Card(id="DMR-907", section="open", lane="done", evidence="finished")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-907")])

    def test_rows_before_the_gate_are_info_only(self):
        card = archived("DMR-908", "2026-09-10", "DELIVERED: the docs page.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("legacy-done-without-evidence", "info", "DMR-908")])

    def test_pr_that_never_merged_does_not_count(self):
        card = archived("DMR-909", self.gate, "DELIVERED in PR #999999; 12 passed.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-909")])

    def test_pr_link_to_another_repository_does_not_count(self):
        card = archived("DMR-910", self.gate, "DELIVERED in https://github.com/example/other/pull/241; 12 passed.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-910")])

    def test_tests_na_needs_a_reason(self):
        card = archived("DMR-911", self.gate, f"DELIVERED (commit `{REAL_COMMIT}`); tests: n/a.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-911")])

    def test_not_green_is_not_a_test_result(self):
        card = archived("DMR-912", self.gate, f"DELIVERED (commit `{REAL_COMMIT}`); CI not green yet.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-912")])

    def test_no_code_needs_a_reason(self):
        card = archived("DMR-913", self.gate, "no-code:")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-913")])

    def test_a_stray_exemption_word_does_not_exempt(self):
        card = archived("DMR-914", self.gate, "DELIVERED: the old page is not superseded.")
        found = board_state.closure_evidence_findings(state_with(card))
        self.assertEqual(codes(found), [("done-without-evidence", "error", "DMR-914")])

    def test_superseded_by_a_named_card_exempts(self):
        card = archived("DMR-915", self.gate, "Superseded by DMR-0123.")
        self.assertEqual(board_state.closure_evidence_findings(state_with(card)), [])

    def test_live_board_has_no_gated_gaps(self):
        state = board_state.parse_board()
        errors = [f for f in board_state.closure_evidence_findings(state) if f.severity == "error"]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
