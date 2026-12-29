#!/usr/bin/env python3
"""The committed lockfile stays off dependency versions with fixable advisories.

Reads the real ``uv.lock``; nothing is installed and nothing is fetched. The
floors are the first releases that carry the fix, taken from the PyPI advisory
data and the projects' own advisories on 2026-12-29. Raise them when a newer
advisory lands; never lower one to make a lock pass. ``KNOWN_OPEN`` lists the
advisories that the lock still carries.
"""

import re
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

# No fixed release exists, so the package must not be locked at all.
UNFIXED = {
    "orjson": "CVE-2026-111182, CVE-2026-111186, CVE-2026-111189, CVE-2026-120506",
}

# Still locked although an advisory is open. Each entry says why it cannot move
# yet. The version is pinned so that an upgrade sends the reader back here.
KNOWN_OPEN = {
    "anyio": ("4.14.2", "GHSA-g36m-r6gw-cj73: no fixed release; run_process and open_process are not called here"),
    "braintrust": ("0.42.0", "GHSA-5w58-f6w5-phvc: fixed in 0.57.0, the sandbox caps it below 0.49; its eval server is not used"),
    "pillow": ("13.0.0", "CVE-2026-137940: no fixed release; ImageMath is not used"),
    "transformers": ("5.24.1", "CVE-2026-145808: 5.25.0 needs huggingface-hub 2; its serve command is not used"),
}

# Package -> first release with every published fix.
FLOORS = {
    "fastapi": "0.163.2",
    "filelock": "4.4.2",
    "httpx2": "2.18.2",
    "jupyter-server": "2.21.3",
    "jupyterlab": "4.6.4",
    "langgraph-checkpoint": "4.4.1",
    "langgraph-sdk": "0.4.6",
    "lxml": "6.2.0",
    "multidict": "6.9.1",
    "notebook": "7.6.3",
    "opentelemetry-api": "1.45.2",
    "pyjwt": "2.15.0",
    "pypdf": "7.4.2",
    "python-dotenv": "1.2.5",
    "python-multipart": "0.0.36",
    "setuptools": "84.1.0",
    "soupsieve": "4.1.6",
    "sqlalchemy": "2.1.10",
    "starlette": "1.11.2",
    "tornado": "6.6.1",
    "urllib3": "2.8.1",
}


def release(version):
    """Numeric release segment as a tuple; refuses anything it cannot compare."""
    if not re.fullmatch(r"\d+(\.\d+)*", version):
        raise ValueError(f"not a plain release version: {version!r}")
    parts = [int(part) for part in version.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def problems(lock):
    """Every advisory violation in a parsed lockfile, as readable strings."""
    found = []
    for package in lock["package"]:
        name, version = package["name"], package.get("version")
        if name in UNFIXED:
            found.append(f"{name} {version} is locked and has no fixed release ({UNFIXED[name]})")
        elif name in FLOORS and release(version) < release(FLOORS[name]):
            found.append(f"{name} {version} is below the fixed release {FLOORS[name]}")
    return found


class TestLockedDependencyAdvisories(unittest.TestCase):
    def test_committed_lock_has_no_fixable_advisory(self):
        lock = tomllib.loads((ROOT / "uv.lock").read_text())
        self.assertEqual(problems(lock), [])

    def test_open_advisories_match_the_lock(self):
        # An upgrade means the entry needs another look: fixed, or still open?
        lock = tomllib.loads((ROOT / "uv.lock").read_text())
        locked = {package["name"]: package.get("version") for package in lock["package"]}
        for name, (version, reason) in KNOWN_OPEN.items():
            with self.subTest(package=name, reason=reason):
                self.assertEqual(locked.get(name), version)

    def test_floors_still_name_locked_packages(self):
        # A floor for a package that left the lock guards nothing: remove it.
        lock = tomllib.loads((ROOT / "uv.lock").read_text())
        locked = {package["name"] for package in lock["package"]}
        self.assertEqual(set(FLOORS) - locked, set())

    def test_checker_reports_each_kind_of_violation(self):
        lock = {"package": [
            {"name": "orjson", "version": "3.13.0"},
            {"name": "pypdf", "version": "7.4.1"},
            {"name": "tornado", "version": "6.6"},
            {"name": "filelock", "version": "4.10.0"},
            {"name": "setuptools", "version": "84.1"},
        ]}
        self.assertEqual([item.split()[0] for item in problems(lock)],
                         ["orjson", "pypdf", "tornado"])

    def test_prerelease_versions_are_refused_not_guessed(self):
        with self.assertRaisesRegex(ValueError, "7.2.0rc1"):
            release("7.2.0rc1")


if __name__ == "__main__":
    unittest.main()
