"""Changelog footer links written by `release_chain.py cut`.

Each version must link to the changes that arrived IN it: `[0.3.0]` compares
v0.2.0 with v0.3.0. The old code linked `[0.2.0]` to v0.2.0...v0.3.0, so every
link showed the next release's changes.
"""

import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://github.com/LLM-Mailroom-Services/Digital-Mailroom"

_spec = importlib.util.spec_from_file_location(
    "release_chain_links_under_test", ROOT / "scripts" / "release_chain.py"
)
release_chain = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_chain)


def footer(text):
    return [line for line in text.splitlines() if line.startswith("[")]


class RelinkFooterTest(unittest.TestCase):
    def relink(self, text, version, previous):
        with tempfile.TemporaryDirectory() as tmp:
            changelog = Path(tmp) / "CHANGELOG.md"
            changelog.write_text(text, encoding="utf-8")
            original = release_chain.CHANGELOG
            release_chain.CHANGELOG = changelog
            try:
                release_chain._relink_footer(version, previous)
            finally:
                release_chain.CHANGELOG = original
            return changelog.read_text(encoding="utf-8")

    def test_new_version_links_to_its_own_changes(self):
        before = (
            "# Changelog\n\n"
            f"[Unreleased]: {BASE}/compare/v0.2.0...HEAD\n"
            f"[0.2.0]: {BASE}/compare/v0.1.0...v0.2.0\n"
            f"[0.1.0]: {BASE}/releases/tag/v0.1.0\n"
        )
        self.assertEqual(
            footer(self.relink(before, "0.3.0", "0.2.0")),
            [
                f"[Unreleased]: {BASE}/compare/v0.3.0...HEAD",
                f"[0.3.0]: {BASE}/compare/v0.2.0...v0.3.0",
                f"[0.2.0]: {BASE}/compare/v0.1.0...v0.2.0",
                f"[0.1.0]: {BASE}/releases/tag/v0.1.0",
            ],
        )

    def test_unexpected_unreleased_link_is_rebuilt(self):
        before = f"# Changelog\n\n[Unreleased]: {BASE}/compare/v0.0.9...HEAD\n"
        self.assertEqual(
            footer(self.relink(before, "0.3.0", "0.2.0")),
            [
                f"[Unreleased]: {BASE}/compare/v0.3.0...HEAD",
                f"[0.3.0]: {BASE}/compare/v0.2.0...v0.3.0",
            ],
        )

    def test_first_release_links_to_its_tag(self):
        before = f"# Changelog\n\n[Unreleased]: {BASE}/commits/main\n"
        self.assertEqual(
            footer(self.relink(before, "0.1.0", None)),
            [
                f"[Unreleased]: {BASE}/compare/v0.1.0...HEAD",
                f"[0.1.0]: {BASE}/releases/tag/v0.1.0",
            ],
        )

    def test_missing_footer_is_created(self):
        self.assertEqual(
            footer(self.relink("# Changelog\n", "0.3.0", "0.2.0")),
            [
                f"[Unreleased]: {BASE}/compare/v0.3.0...HEAD",
                f"[0.3.0]: {BASE}/compare/v0.2.0...v0.3.0",
            ],
        )

    def test_existing_link_for_the_new_version_is_replaced(self):
        before = (
            "# Changelog\n\n"
            f"[Unreleased]: {BASE}/compare/v0.2.0...HEAD\n"
            f"[0.3.0]: {BASE}/releases/tag/v0.3.0\n"
            f"[0.2.0]: {BASE}/compare/v0.1.0...v0.2.0\n"
        )
        self.assertEqual(
            footer(self.relink(before, "0.3.0", "0.2.0")),
            [
                f"[Unreleased]: {BASE}/compare/v0.3.0...HEAD",
                f"[0.3.0]: {BASE}/compare/v0.2.0...v0.3.0",
                f"[0.2.0]: {BASE}/compare/v0.1.0...v0.2.0",
            ],
        )


class CommittedFooterTest(unittest.TestCase):
    def test_every_release_has_one_link_ending_at_its_own_tag(self):
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        links = dict()
        for line in footer(text):
            label, url = line[1:].split("]: ", 1)
            self.assertNotIn(label, links, f"duplicate link for {label}")
            links[label] = url
        self.assertTrue(links.pop("Unreleased").endswith("...HEAD"))
        self.assertGreater(len(links), 5)
        for version, url in links.items():
            self.assertTrue(
                url.endswith(f"...v{version}") or url.endswith(f"/tag/v{version}"),
                f"[{version}] points at {url}",
            )


if __name__ == "__main__":
    unittest.main()
