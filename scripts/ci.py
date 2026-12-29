#!/usr/bin/env python3
"""Local CI runner for the Digital-Mailroom monorepo (DMR-090).

No GitHub workflow runs the package suites, ``scripts/tests`` or the board-site
tests, and ``board-governance.yml`` is switched off in the repository settings.
This script runs all of those checks with one command and records what passed.

Gates (name -> command), grouped:

    governance   board-check, audit-references, taxonomy-parity, release-chain,
                 labels-audit (needs GitHub credentials; classified ``skip``
                 with a reason when none are available -- never a pass)
    lock         uv lock --check
    vendor       python scripts/sync_vendor.py --check
    scripts      python3 -m unittest discover scripts/tests
    board-site   board-site (tests/api.test.js), board-site-page
                 (tests/page.test.js), board-site-deploy
                 (tests/ignore-build.test.js); skipped with a reason
                 without node
    pytest       one gate per package: uv run --frozen pytest <tests>, from the
                 package's directory and without the model API keys, so a run
                 can't cost money (passed/failed/skipped parsed from the
                 summary line)

Subcommands:

    run [--all | --changed [--base origin/main]] [--only GATE...] [--json]
        [--report-status]
                                 run gates (default: --changed), print a table,
                                 write .ci/last-run.json + .ci/last-run.md
                                 (pasteable into a PR body); exit 1 if any
                                 gate failed
    status [--json]              print the last run

``--changed`` maps changed paths (``git diff --name-only <merge-base>...HEAD``
plus uncommitted/untracked changes) to gates:

    packages/<pkg>/**            that package's suite
    packages/llm-dojo-scoring/** also vendor, llm-mailroom, The-Mailroom and
                                 the sandbox (they import it or vendor it)
    packages/llm-mailroom/**     also vendor + the sandbox suite
    packages/local-mailroom-sandbox/vendor/**
                                 also the vendor gate
    board-site/**                the board-site tests
    pyproject.toml | uv.lock     lock, scripts and every package suite
    anything else (or no diff)   governance + scripts (scripts/tests also
                                 checks the docs)

A run describes one commit: HEAD and the state of the working tree are read
before the first gate. If HEAD moves while the gates run, the run says so and
exits 2, because its results belong to no single commit.

``--report-status`` posts a ``ci`` commit status for the commit the run started
on. It refuses when the working tree was dirty at the start or is dirty at the
end, when HEAD moved, when HEAD is not on a remote branch, when nothing passed,
or when a partial run (anything but ``--all``) would post ``success`` -- a
partial run may only ever post ``failure``. Token: GITHUB_TOKEN,
MAILROOM_GH_TOKEN, then ``gh auth token``; repo override: MAILROOM_GITHUB_REPO.
``main`` does not require this status.

A gate that runs longer than MAILROOM_CI_GATE_TIMEOUT seconds (default 3600) is
stopped, with every process it started, and counts as failed.

Stdlib only. Exit codes: 0 all gates pass/skip, 1 a gate failed (or the status
POST failed), 2 usage error, HEAD moved, or ``--report-status`` refused.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as _dt
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "LLM-Mailroom-Services/Digital-Mailroom"
STATUS_CONTEXT = "ci"
CI_DIR_NAME = ".ci"
UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"

# package directory -> test folder. Each suite runs from its package directory:
# the sandbox's tests open files relative to it.
PACKAGE_TESTS: dict[str, str] = {
    "llm-dojo-scoring": "tests",
    "llm-mailroom": "src/tests",
    "The-Mailroom": "tests",
    "local-mailroom-sandbox": "tests",
    "mailroom-corpus-eda": "tests",
}
SANDBOX = "local-mailroom-sandbox"
# package -> extra gates its changes need: the suites of the packages that
# import or vendor it (docs/TESTING.md, "Shared-package change").
DEPENDENT_GATES: dict[str, tuple[str, ...]] = {
    "llm-dojo-scoring": ("vendor", "llm-mailroom", "The-Mailroom", SANDBOX),
    "llm-mailroom": ("vendor", SANDBOX),
}
# gate name -> board-site test file; every *.test.js there belongs here.
BOARD_SITE_TESTS: dict[str, str] = {
    "board-site": "tests/api.test.js",
    "board-site-page": "tests/page.test.js",
    "board-site-deploy": "tests/ignore-build.test.js",
}
GOVERNANCE_GATES = ("board-check", "audit-references", "taxonomy-parity", "release-chain", "labels-audit")

STATUS_PASS, STATUS_FAIL, STATUS_SKIP = "pass", "fail", "skip"

# Some suites reach OpenRouter when a real key is set (llm-mailroom's conftest
# only supplies a fake one if none is there), so a test run could cost money.
PAID_API_KEYS = ("OPENROUTER_API_KEY", "OPENAI_API_KEY")

GATE_TIMEOUT_ENV = "MAILROOM_CI_GATE_TIMEOUT"
DEFAULT_GATE_TIMEOUT_S = 3600.0  # the slowest suite takes about 4 minutes
GIT_TIMEOUT_S = 120
KILL_GRACE_S = 10
RC_TIMEOUT = 124  # what coreutils `timeout` returns


# --------------------------------------------------------------------------
# Gates
# --------------------------------------------------------------------------

@dataclass
class Gate:
    name: str
    group: str
    argv: list[str]
    cwd: Optional[Path] = None
    parse: str = ""  # "pytest" -> parse the summary line into counts
    precheck: Optional[Callable[[], Optional[str]]] = field(default=None, repr=False)
    env: dict = field(default_factory=dict)
    drop_env: Sequence[str] = ()  # inherited variables the gate must not see


def find_token(environ: Optional[dict] = None, gh_runner: Optional[Callable[[], str]] = None) -> Optional[str]:
    """GITHUB_TOKEN, then MAILROOM_GH_TOKEN, then ``gh auth token``; None if none.

    ``environ`` supplies the token environment variables; ``gh_runner``
    replaces the CLI lookup. OSError and SubprocessError during that lookup
    return None; other runner errors propagate.
    """
    env = os.environ if environ is None else environ
    for key in ("GITHUB_TOKEN", "MAILROOM_GH_TOKEN"):
        val = (env.get(key) or "").strip()
        if val:
            return val
    if gh_runner is None:
        if not shutil.which("gh"):
            return None

        def gh_runner() -> str:
            """Return token CLI output, or an empty string on a nonzero exit."""
            proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=20)
            return proc.stdout if proc.returncode == 0 else ""
    try:
        out = (gh_runner() or "").strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def target_repo(environ: Optional[dict] = None) -> str:
    """Return the trimmed MAILROOM_GITHUB_REPO override, or DEFAULT_REPO."""
    env = os.environ if environ is None else environ
    return (env.get("MAILROOM_GITHUB_REPO") or "").strip() or DEFAULT_REPO


def build_gates(root: Path = REPO_ROOT) -> list[Gate]:
    """Build gate definitions in execution order without running them.

    ``root`` locates the board-site working directory. Credential and Node
    prechecks return skip reasons when those prerequisites are missing.
    """
    py = sys.executable or "python3"

    def need_creds() -> Optional[str]:
        """Return a skip reason when GitHub credentials are unavailable."""
        if find_token() is None:
            return "no GitHub credentials (GITHUB_TOKEN / MAILROOM_GH_TOKEN / gh auth token)"
        return None

    def need_node() -> Optional[str]:
        """Return a skip reason when Node is unavailable, otherwise None."""
        return None if shutil.which("node") else "node not installed"

    gates = [
        Gate("board-check", "governance", [py, "scripts/board_state.py", "check", "--log-limit", "500"]),
        Gate("audit-references", "governance", [py, "scripts/audit_references.py"]),
        Gate("taxonomy-parity", "governance", [py, "scripts/taxonomy_parity.py"]),
        Gate("release-chain", "governance", [py, "scripts/release_chain.py", "check"]),
        Gate("labels-audit", "governance",
             [py, "scripts/github_labels.py", "audit", "--repo", target_repo()],
             precheck=need_creds),
        Gate("lock", "lock", ["uv", "lock", "--check"]),
        Gate("vendor", "vendor", [py, "scripts/sync_vendor.py", "--check"]),
        Gate("scripts", "scripts", [py, "-m", "unittest", "discover", "scripts/tests"]),
    ]
    for name, path in BOARD_SITE_TESTS.items():
        gates.append(Gate(name, "board-site", ["node", path], cwd=root / "board-site", precheck=need_node))
    for pkg, path in PACKAGE_TESTS.items():
        gates.append(Gate(pkg, "pytest",
                          ["uv", "run", "--frozen", "pytest", path, "-p", "no:cacheprovider"],
                          cwd=root / "packages" / pkg, parse="pytest", drop_env=PAID_API_KEYS))
    return gates


# --------------------------------------------------------------------------
# Path -> gate mapping
# --------------------------------------------------------------------------

def map_paths_to_gates(paths: Sequence[str]) -> list[str]:
    """Map changed repo-relative paths to gate names (canonical gate order)."""
    sel: set[str] = set()
    for raw in paths:
        p = raw.strip().replace("\\", "/")
        while p.startswith("./"):
            p = p[2:]
        if not p:
            continue
        parts = p.split("/")
        if parts[-1] in ("pyproject.toml", "uv.lock"):
            sel.update(("lock", "scripts"))
            sel.update(PACKAGE_TESTS)
        elif parts[0] == "packages" and len(parts) > 2 and parts[1] in PACKAGE_TESTS:
            pkg = parts[1]
            sel.add(pkg)
            sel.update(DEPENDENT_GATES.get(pkg, ()))
            if pkg == SANDBOX and parts[2] == "vendor":
                sel.add("vendor")
        elif parts[0] == "board-site":
            sel.update(BOARD_SITE_TESTS)
        else:
            sel.update(GOVERNANCE_GATES)
            sel.add("scripts")  # scripts/tests also checks AGENTS.md and docs/
    if not sel:
        sel.update(GOVERNANCE_GATES)  # empty diff
        sel.add("scripts")
    order = [g.name for g in build_gates()]
    return [n for n in order if n in sel]


# --------------------------------------------------------------------------
# pytest summary parsing
# --------------------------------------------------------------------------

_ITEM = r"\d+ [A-Za-z]+"
_SUMMARY_RE = re.compile(rf"^({_ITEM}(?:, {_ITEM})*)(?: in [\d.]+s.*)?$")
_NO_TESTS_RE = re.compile(r"^no tests ran(?: in [\d.]+s.*)?$")
_COUNT_KEYS = {
    "passed": "passed", "failed": "failed", "skipped": "skipped",
    "error": "errors", "errors": "errors", "xfailed": "xfailed", "xpassed": "xpassed",
}


def parse_pytest_summary(output: str) -> dict:
    """Parse the final pytest summary line, falling back to progress lines.

    Returns passed/failed/skipped/errors/xfailed/xpassed (ints, 0 when absent)
    plus ``found`` (True when a summary or progress line is recognized).
    A ``no tests ran`` summary is recognized with all counts zero.
    """
    counts = {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "xfailed": 0, "xpassed": 0, "found": False}
    lines = output.splitlines()
    for line in reversed(lines):
        text = line.strip().strip("=").strip()
        if not text:
            continue
        if _NO_TESTS_RE.match(text):
            counts["found"] = True
            return counts
        if _SUMMARY_RE.match(text):
            for num, word in re.findall(r"(\d+) ([A-Za-z]+)", text.split(" in ")[0]):
                key = _COUNT_KEYS.get(word)
                if key:
                    counts[key] += int(num)
            counts["found"] = True
            return counts
    return _count_progress_chars(lines, counts)


_PROGRESS_RE = re.compile(r"^([.sFExX]+)\s*(?:\[\s*\d+%\])?$")
_PROGRESS_KEYS = {".": "passed", "s": "skipped", "F": "failed", "E": "errors", "x": "xfailed", "X": "xpassed"}


def _count_progress_chars(lines: list[str], counts: dict) -> dict:
    """Fallback when pytest printed no summary line (e.g. a suite's addopts
    carry ``-q -q``): tally the progress characters (``.`` ``s`` ``F`` ``E``
    ``x`` ``X``) from the dotted progress lines.

    Update and return ``counts``, setting ``found`` if any progress line matches.
    """
    seen = False
    for line in lines:
        m = _PROGRESS_RE.match(line.strip())
        if m:
            seen = True
            for ch in m.group(1):
                counts[_PROGRESS_KEYS[ch]] += 1
    counts["found"] = seen
    return counts


# --------------------------------------------------------------------------
# Git helpers
# --------------------------------------------------------------------------

def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    """Capture Git output in ``root`` without raising for nonzero exits.

    A command that outlasts GIT_TIMEOUT_S comes back as exit RC_TIMEOUT, which
    every caller treats as a failure. OSError from starting the process propagates.
    """
    argv = ["git", "-c", "core.quotePath=false", *args]  # plain non-ASCII paths
    try:
        return subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=GIT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, RC_TIMEOUT, "", f"git timed out after {GIT_TIMEOUT_S}s\n")


def head_sha(root: Path) -> str:
    """Return HEAD's commit SHA, or an empty string on a nonzero Git exit.

    OSError from starting Git propagates.
    """
    proc = _git(root, "rev-parse", "HEAD")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def current_branch(root: Path) -> str:
    """Return the branch name, or ``HEAD`` for a detached checkout.

    A nonzero Git exit returns an empty string; OSError from starting Git propagates.
    """
    proc = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def changed_paths(root: Path, base: str) -> Optional[list[str]]:
    """Paths changed vs the merge-base of ``base`` plus uncommitted/untracked.

    None when the merge-base or any of the three listings cannot be computed
    (caller falls back to every gate, the safe direction). Otherwise, return
    sorted, unique paths. OSError from starting Git propagates.
    """
    mb = _git(root, "merge-base", base, "HEAD")
    if mb.returncode != 0 or not mb.stdout.strip():
        return None
    out: list[str] = []
    # --no-renames: a moved file also changes the place it left.
    for args in (("diff", "--name-only", "--no-renames", f"{mb.stdout.strip()}...HEAD"),
                 ("diff", "--name-only", "--no-renames", "HEAD"),
                 ("ls-files", "--others", "--exclude-standard")):
        proc = _git(root, *args)
        if proc.returncode != 0:
            return None
        out.extend(line for line in proc.stdout.splitlines() if line.strip())
    return sorted(set(out))


def is_dirty(root: Path) -> bool:
    """Return True for tracked/untracked changes or a nonzero Git exit.

    OSError from starting Git propagates.
    """
    proc = _git(root, "status", "--porcelain")
    return proc.returncode != 0 or bool(proc.stdout.strip())


def head_on_remote(root: Path) -> bool:
    """Check whether a locally known remote branch contains HEAD, without fetching.

    A nonzero Git exit returns False; OSError from starting Git propagates.
    """
    proc = _git(root, "branch", "-r", "--contains", "HEAD")
    return proc.returncode == 0 and bool(proc.stdout.strip())


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------

def gate_timeout(environ: Optional[dict] = None) -> float:
    """Seconds a gate may run: MAILROOM_CI_GATE_TIMEOUT, or one hour.

    Raise ValueError for a value that is not a positive, finite number.
    """
    env = os.environ if environ is None else environ
    raw = (env.get(GATE_TIMEOUT_ENV) or "").strip()
    if not raw:
        return DEFAULT_GATE_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if not 0 < value < float("inf"):
        raise ValueError(f"{GATE_TIMEOUT_ENV} must be a positive number of seconds, got {raw!r}")
    return value


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the gate and everything it started (its own process group on POSIX)."""
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        proc.kill()


@contextlib.contextmanager
def _stop_on_signals():
    """Turn a kill or a closed terminal into an exit, so the running gate stops too.

    Gates have their own process group, so without this they outlive the runner.
    """
    def stop(signum, _frame):
        """Exit with the shell's code for this signal."""
        raise SystemExit(128 + signum)

    names = [n for n in ("SIGTERM", "SIGHUP") if hasattr(signal, n)]
    if threading.current_thread() is not threading.main_thread():
        names = []  # Python only sets handlers in the main thread
    old = {getattr(signal, n): signal.signal(getattr(signal, n), stop) for n in names}
    try:
        yield
    finally:
        for signum, handler in old.items():
            signal.signal(signum, handler)


def _execute(argv: list[str], cwd: str, env: dict, timeout: float) -> tuple[int, str, bool]:
    """Run a gate command; return its exit code, combined output, and if it timed out.

    The command gets its own process group, so a timeout or Ctrl-C also stops
    what it spawned (``uv run`` starts pytest as a child that would otherwise
    keep running and hold the output pipe open). A timeout returns RC_TIMEOUT.
    OSError from starting the process propagates.
    """
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, errors="replace",
                            start_new_session=(os.name == "posix"))
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, (out or "") + (err or ""), False
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=KILL_GRACE_S)
        except subprocess.TimeoutExpired:  # a detached grandchild still holds the pipe
            out, err = "", "output lost: a detached process still holds the pipe\n"
        return RC_TIMEOUT, (out or "") + (err or "") + f"\ntimed out after {timeout:g}s; gate stopped\n", True
    except BaseException:  # Ctrl-C or a stop signal: leave no suite running behind us
        _kill_tree(proc)
        proc.wait()
        raise


def run_gate(gate: Gate, root: Path, ci_dir: Path, timeout: float = DEFAULT_GATE_TIMEOUT_S) -> dict:
    """Run a gate and return its status, exit code, duration in seconds, and log path.

    A precheck reason skips execution and log creation, with exit code None.
    Otherwise, run in ``gate.cwd`` or ``root`` and write captured output to
    ``ci_dir/<gate.name>.log``. Nonzero exits fail; OSError starting the process
    becomes a failed record with exit code 127, and a gate that outlasts
    ``timeout`` seconds is killed and recorded as failed with exit code
    RC_TIMEOUT. Pytest counts are included when requested and do not determine
    the status.

    Precheck exceptions and errors creating or writing the log propagate.
    """
    rec = {"name": gate.name, "group": gate.group, "command": " ".join(gate.argv),
           "status": STATUS_PASS, "rc": 0, "duration_s": 0.0, "reason": "", "counts": None, "log": ""}
    if gate.precheck:
        reason = gate.precheck()
        if reason:
            rec.update(status=STATUS_SKIP, rc=None, reason=reason)
            return rec
    env = {k: v for k, v in os.environ.items() if k not in gate.drop_env}
    env.update(gate.env)
    if gate.name == "labels-audit":
        tok = find_token()
        if tok:
            env["GH_TOKEN"] = tok
    start = time.monotonic()
    try:
        rc, output, timed_out = _execute(gate.argv, str(gate.cwd or root), env, timeout)
    except OSError as exc:
        rc, output, timed_out = 127, f"could not execute {gate.argv[0]!r}: {exc}\n", False
    rec["duration_s"] = round(time.monotonic() - start, 1)
    rec["rc"] = rc
    ci_dir.mkdir(parents=True, exist_ok=True)
    log = ci_dir / f"{gate.name}.log"
    log.write_text(output, encoding="utf-8")
    rec["log"] = f"{CI_DIR_NAME}/{log.name}"
    if gate.parse == "pytest":
        rec["counts"] = parse_pytest_summary(output)
    if rc != 0:
        rec["status"] = STATUS_FAIL
        rec["reason"] = f"timed out after {timeout:g}s" if timed_out else f"exit {rc}"
        rec["tail"] = "\n".join(output.splitlines()[-25:])
    return rec


def describe(n: int, p: int, f: int, s: int, partial: bool = False) -> str:
    """Status description, e.g. ``12 gates: 11 pass, 1 skip`` (zero fail/skip omitted).

    Prefix partial runs and truncate the result to 140 characters.
    """
    parts = [f"{p} pass"]
    if f:
        parts.append(f"{f} fail")
    if s:
        parts.append(f"{s} skip")
    text = f"{n} gates: " + ", ".join(parts)
    if partial:
        text = "partial run, " + text
    return text[:140]


def summarize(records: list[dict], *, mode: str, sha: str, branch: str, started: str,
              dirty: bool = False, sha_end: Optional[str] = None) -> dict:
    """Combine gate records, totals, and run metadata into a report.

    ``sha``, ``branch`` and ``dirty`` describe the checkout before the first
    gate; ``sha_end`` is HEAD after the last one (default: unchanged).

    Any failed gate makes the state ``failure``; skipped or empty runs can
    be ``success``. Modes other than ``all`` get a description marked partial.
    """
    n = len(records)
    p = sum(r["status"] == STATUS_PASS for r in records)
    f = sum(r["status"] == STATUS_FAIL for r in records)
    s = sum(r["status"] == STATUS_SKIP for r in records)
    return {"schema": 1, "sha": sha, "sha_end": sha if sha_end is None else sha_end,
            "branch": branch, "dirty": dirty, "mode": mode, "started": started,
            "gates": records,
            "totals": {"gates": n, "pass": p, "fail": f, "skip": s},
            "state": "failure" if f else "success",
            "description": describe(n, p, f, s, partial=(mode != "all"))}


def _detail(r: dict) -> str:
    """Format test counts, a notice of a missing summary, or the gate's reason."""
    c = r.get("counts")
    if c and c.get("found"):
        bits = [f"{c['passed']} passed"]
        for key in ("failed", "skipped", "errors", "xfailed", "xpassed"):
            if c[key]:
                bits.append(f"{c[key]} {key}")
        return ", ".join(bits)
    if c is not None and r["status"] != STATUS_SKIP:
        return "no pytest summary line" + (f" ({r['reason']})" if r["reason"] else "")
    return r["reason"]


def head_moved(summary: dict) -> bool:
    """True when HEAD was not the same commit before and after the gates."""
    return summary.get("sha_end", summary["sha"]) != summary["sha"]


def _notes(summary: dict) -> list[str]:
    """What a reader must know before treating the result as a commit's result."""
    notes = []
    if head_moved(summary):
        notes.append(f"HEAD moved during the run ({summary['sha'][:8] or '?'} -> "
                     f"{summary['sha_end'][:8] or '?'}): the results belong to no single commit")
    if summary.get("dirty"):
        notes.append("the working tree had uncommitted changes, so the results include them")
    return notes


def render_table(summary: dict) -> str:
    """Return an aligned text table of gates followed by the overall result."""
    rows = [("GATE", "STATUS", "TIME", "DETAIL")]
    for r in summary["gates"]:
        rows.append((r["name"], r["status"].upper(), f"{r['duration_s']:.1f}s", _detail(r)))
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    lines = ["  ".join(c.ljust(widths[i]) for i, c in enumerate(row[:3])) + "  " + row[3] for row in rows]
    lines.append("")
    lines.append(f"ci: {summary['state']} -- {summary['description']} "
                 f"(mode={summary['mode']}, sha={summary['sha'][:8] or '?'})")
    lines.extend(f"note: {n}" for n in _notes(summary))
    return "\n".join(lines)


def render_markdown(summary: dict) -> str:
    """Return a Markdown run report with gate details and a warning for partial runs."""
    out = [f"### Local CI (`scripts/ci.py`): {summary['state']}", "",
           f"- commit: `{summary['sha']}` on `{summary['branch']}`",
           f"- mode: `{summary['mode']}`" + ("" if summary["mode"] == "all" else
                                           " (partial run: cannot mark the `ci` status green)"),
           f"- started: {summary['started']}",
           f"- result: {summary['description']}",
           *(f"- note: {n}" for n in _notes(summary)), "",
           "| Gate | Status | Time | Detail |", "| --- | --- | --- | --- |"]
    for r in summary["gates"]:
        out.append(f"| `{r['name']}` | {r['status']} | {r['duration_s']:.1f}s | {_detail(r) or '-'} |")
    return "\n".join(out) + "\n"


def write_summary(root: Path, summary: dict) -> None:
    """Create or overwrite .ci/last-run.json and .ci/last-run.md under ``root``.

    Filesystem and serialization errors propagate.
    """
    d = root / CI_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    (d / "last-run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (d / "last-run.md").write_text(render_markdown(summary), encoding="utf-8")


# --------------------------------------------------------------------------
# Status reporting
# --------------------------------------------------------------------------

def build_status_payload(summary: dict) -> dict:
    """Return the ``ci`` status payload with its description capped at 140 characters."""
    return {"state": summary["state"], "context": STATUS_CONTEXT,
            "description": summary["description"][:140]}


def post_status(url: str, token: str, payload: dict) -> tuple[int, str]:
    """POST a commit status and return the HTTP code and decoded response body.

    HTTP errors return their code and body. Network errors, including a
    timeout or a dropped connection while the response is read, return code 0
    and their reason, so the run's report is still written. Other errors propagate.
    """
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "mailroom-local-ci"})
    try:
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        return 0, str(exc.reason)
    except (OSError, http.client.HTTPException) as exc:  # e.g. TimeoutError from read()
        return 0, f"{type(exc).__name__}: {exc}"


class Refused(Exception):
    """--report-status refused (exit 2)."""


def report_status(summary: dict, root: Path, *, poster: Callable = post_status,
                  token: Optional[str] = None, repo: Optional[str] = None) -> dict:
    """Post the ``ci`` status for the tested commit; return URL, payload, HTTP code.

    ``summary["sha"]`` is the commit the gates started on. Raise Refused when
    it or HEAD is unknown, when HEAD is another commit now, when the tree was
    dirty before the gates or is dirty now, when no locally known remote branch
    contains HEAD, for missing credentials, or for a success that is partial
    or has no passed gate. Only mode ``all`` may post success. Missing ``token`` and ``repo`` values use credential discovery
    and the configured repository, respectively.

    ``poster`` receives the URL, token, and payload and returns an HTTP code
    and body. A non-2xx code raises RuntimeError; errors starting Git
    and exceptions from ``poster`` propagate.
    """
    sha, now = summary.get("sha"), head_sha(root)
    if not sha or not now:
        raise Refused("cannot resolve HEAD")
    if now != sha or head_moved(summary):
        raise Refused(f"HEAD moved during the run (tested {sha[:8]}, now {now[:8]}); re-run")
    if summary.get("dirty"):
        raise Refused("the working tree was dirty when the gates started, so they did not test HEAD; re-run")
    if is_dirty(root):
        raise Refused("working tree is dirty; commit or clean it so the status describes HEAD")
    if not head_on_remote(root):
        raise Refused("HEAD is not on any remote branch (`git branch -r --contains HEAD` is empty); push first")
    if summary["state"] == "success" and summary["mode"] != "all":
        raise Refused(f"mode={summary['mode']} is a partial run; only `run --all` may post success "
                      "(a partial run may only post failure)")
    if summary["state"] == "success" and not summary["totals"]["pass"]:
        raise Refused("no gate passed (everything was skipped); there is no success to post")
    token = token or find_token()
    if not token:
        raise Refused("no GitHub token (GITHUB_TOKEN / MAILROOM_GH_TOKEN / gh auth token)")
    repo = repo or target_repo()
    url = f"https://api.github.com/repos/{repo}/statuses/{sha}"
    payload = build_status_payload(summary)
    code, body = poster(url, token, payload)
    if not 200 <= code < 300:
        raise RuntimeError(f"status POST failed: HTTP {code}: {body[:200]}")
    return {"url": url, "payload": payload, "http": code}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _now() -> str:
    """Return the current UTC time as YYYY-MM-DDTHH:MM:SSZ."""
    return _dt.datetime.now(_dt.timezone.utc).strftime(UTC_FMT)


def cmd_run(args, root: Path, gates: list[Gate], poster: Callable) -> int:
    """Execute selected gates, save and print a report, and optionally post status.

    ``args`` contains parsed CLI options. ``only`` replaces path selection
    with named gates or groups. A missing merge-base runs all gates but
    retains changed mode, so success still cannot be posted.

    Return 0 on success (skips allowed), 1 for gate or status posting failure,
    or 2 for a bad timeout setting, an unknown gate/group, a HEAD that moved
    during the run, or a status refusal, each with no failed gates.
    Errors from prechecks, log writes, and report writes propagate.
    """
    log = sys.stderr if args.json else sys.stdout
    try:
        timeout = gate_timeout()
    except ValueError as exc:
        print(f"ci: {exc}", file=sys.stderr)
        return 2
    # Read these before any gate runs: the results describe this checkout, not
    # whatever HEAD points at by the time the last gate ends.
    sha, branch, dirty = head_sha(root), current_branch(root), is_dirty(root)
    mode = "all" if args.all else "changed"
    if args.all:
        selected = [g.name for g in gates]
    else:
        paths = changed_paths(root, args.base)
        if paths is None:
            if not args.only:  # --only picks its own gates below
                print(f"ci: cannot compute merge-base with {args.base}; running ALL gates", file=log)
            selected = [g.name for g in gates]
        else:
            wanted = set(map_paths_to_gates(paths))
            selected = [g.name for g in gates if g.name in wanted]
    if args.only:
        wanted = set()
        for tok in args.only:
            hit = [g.name for g in gates if g.name == tok or g.group == tok]
            if not hit:
                known = sorted({g.name for g in gates} | {g.group for g in gates})
                print(f"ci: unknown gate/group {tok!r}; known: {', '.join(known)}", file=sys.stderr)
                return 2
            wanted.update(hit)
        selected = [g.name for g in gates if g.name in wanted]
        mode = "only"
    by_name = {g.name: g for g in gates}
    started = _now()
    records = []
    for i, name in enumerate(selected, 1):
        print(f"[{i}/{len(selected)}] {name} ...", file=log, flush=True)
        rec = run_gate(by_name[name], root, root / CI_DIR_NAME, timeout)
        records.append(rec)
        print(f"[{i}/{len(selected)}] {name}: {rec['status'].upper()} {_detail(rec)}", file=log, flush=True)
        if rec["status"] == STATUS_FAIL and rec.get("tail"):
            print(rec["tail"], file=log)
    summary = summarize(records, mode=mode, sha=sha, branch=branch, started=started,
                        dirty=dirty, sha_end=head_sha(root))
    rc = 1 if summary["totals"]["fail"] else 2 if head_moved(summary) else 0
    if args.report_status:
        try:
            posted = report_status(summary, root, poster=poster)
        except Refused as exc:
            print(f"ci: --report-status REFUSED: {exc}", file=sys.stderr)
            summary["report"] = {"refused": str(exc)}
            rc = rc or 2
        except RuntimeError as exc:
            print(f"ci: --report-status FAILED: {exc}", file=sys.stderr)
            summary["report"] = {"error": str(exc)}
            rc = 1
        else:
            print(f"ci: posted {posted['payload']['state']} status to {posted['url']}", file=log)
            summary["report"] = {"posted": posted["payload"]["state"], "url": posted["url"]}
    write_summary(root, summary)
    print(json.dumps(summary, indent=2) if args.json else render_table(summary))
    return rc


def cmd_status(args, root: Path) -> int:
    """Print the saved run as JSON or a table according to ``args.json``.

    Return 1 if no report exists, otherwise 0. File read errors and
    JSONDecodeError propagate.
    """
    path = root / CI_DIR_NAME / "last-run.json"
    if not path.exists():
        print("ci: no previous run (.ci/last-run.json missing)", file=sys.stderr)
        return 1
    summary = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps(summary, indent=2) if args.json else render_table(summary))
    return 0


def main(argv: Optional[list[str]] = None, *, gates: Optional[list[Gate]] = None,
         poster: Callable = post_status, root: Optional[Path] = None) -> int:
    """Parse CLI options and return the dispatched command's exit code.

    ``argv=None`` uses process arguments. ``gates``, ``poster``, and ``root``
    override gate definitions, status delivery, and the repository root.
    Argument errors and help raise SystemExit; unhandled command errors
    propagate.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="run gates (default: --changed)")
    mode = p_run.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="run every gate")
    mode.add_argument("--changed", action="store_true", help="run gates for changed paths (default)")
    p_run.add_argument("--base", default="origin/main", help="base ref for --changed (default origin/main)")
    p_run.add_argument("--only", nargs="+", metavar="GATE", help="restrict to these gates/groups (partial run)")
    p_run.add_argument("--json", action="store_true", help="machine-readable output")
    p_run.add_argument("--report-status", action="store_true", help="post a `ci` commit status for the tested commit")

    p_status = sub.add_parser("status", help="print the last run")
    p_status.add_argument("--json", action="store_true", help="machine-readable output")

    args = parser.parse_args(argv)
    root = root or REPO_ROOT
    if args.command == "status":
        return cmd_status(args, root)
    with _stop_on_signals():
        return cmd_run(args, root, gates if gates is not None else build_gates(root), poster)


if __name__ == "__main__":
    sys.exit(main())
