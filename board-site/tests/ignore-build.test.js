// scripts/ignore-build.sh: exit 0 skips a deploy, exit 1 builds.
// Vercel clones shallowly, so the previous deployment's commit can be missing.
"use strict";
const { execFileSync, spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const assert = require("node:assert");

const SCRIPT = path.join(__dirname, "..", "scripts", "ignore-build.sh");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ignore-build-"));
const env = {
  PATH: process.env.PATH, HOME: tmp, GIT_CONFIG_NOSYSTEM: "1",
  GIT_AUTHOR_NAME: "t", GIT_AUTHOR_EMAIL: "t@t", GIT_COMMITTER_NAME: "t", GIT_COMMITTER_EMAIL: "t@t",
};
const git = (cwd, ...args) => execFileSync("git", args, { cwd, env, encoding: "utf8" }).trim();
const src = path.join(tmp, "src");
fs.mkdirSync(path.join(src, "board-site"), { recursive: true });
git(src, "init", "-q", "-b", "main");
const commit = (file, text) => {
  fs.writeFileSync(path.join(src, file), text);
  git(src, "add", file);
  git(src, "commit", "-q", "-m", file);
  return git(src, "rev-parse", "HEAD");
};
const base = commit("board-site/index.html", "v1");
const docs = commit("README.md", "docs only");
const site = commit("board-site/index.html", "v2");
const run = (cwd, prev, curr) =>
  spawnSync("bash", [SCRIPT], { cwd, env: { ...env, VERCEL_GIT_PREVIOUS_SHA: prev, VERCEL_GIT_COMMIT_SHA: curr } }).status;
const check = (name, got, want) => { assert.strictEqual(got, want, name); console.log(`ok - ${name}`); };

try {
  check("a docs-only change skips the deploy", run(src, base, docs), 0);
  check("a board-site change builds", run(src, docs, site), 1);
  const shallow = path.join(tmp, "shallow");
  git(tmp, "clone", "-q", "--depth=1", `file://${src}`, shallow);
  check("a shallow clone whose site changed builds", run(shallow, base, site), 1);
  const old = path.join(tmp, "old");
  git(src, "branch", "docs-tip", docs);
  git(tmp, "clone", "-q", "--depth=1", "--branch", "docs-tip", `file://${src}`, old);
  check("a shallow clone fetches the missing base and skips a docs-only change", run(old, base, docs), 0);
  check("redeploying the live commit builds, so a changed secret takes effect", run(src, site, site), 1);
  const gone = "1".repeat(40);
  check("a base that cannot be found builds instead of skipping", run(src, gone, site), 1);
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
