#!/usr/bin/env python3
"""Inspect a repository and print what mycrew init can pre-fill, as JSON.

usage: detect.py [repo_path]

Reads only. Output keys:
  repo, base_branch, github_repo, languages, commands{build,test,lint}, ci_files, ci_run_commands,
  contributing{path,excerpt}, pr_template{path,text}, lint_configs, existing{agents_md,claude_md,harness},
  plan_guess, tracker_guess, suggested{...interview defaults}
"""
import json
import os
import re
import subprocess
import sys


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def read(path, limit=None):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit) if limit else f.read()
    except OSError:
        return ""


def exists(repo, *parts):
    return os.path.exists(os.path.join(repo, *parts))


def detect_node(repo, out):
    pkg = os.path.join(repo, "package.json")
    if not os.path.isfile(pkg):
        return
    out["languages"].append("javascript/typescript")
    try:
        scripts = json.loads(read(pkg)).get("scripts", {}) or {}
    except json.JSONDecodeError:
        scripts = {}
    pm = "npm"
    if exists(repo, "pnpm-lock.yaml"):
        pm = "pnpm"
    elif exists(repo, "yarn.lock"):
        pm = "yarn"
    elif exists(repo, "bun.lockb") or exists(repo, "bun.lock"):
        pm = "bun"
    run = (lambda s: f"{pm} run {s}") if pm in ("npm", "bun") else (lambda s: f"{pm} {s}")
    if "build" in scripts:
        out["commands"].setdefault("build", run("build"))
    if "test" in scripts and "no test specified" not in scripts["test"]:
        out["commands"].setdefault("test", "npm test" if pm == "npm" else run("test"))
    for k in ("lint", "typecheck", "check"):
        if k in scripts:
            out["commands"].setdefault("lint", run(k))
            break


def detect_python(repo, out):
    py = read(os.path.join(repo, "pyproject.toml")) + read(os.path.join(repo, "setup.cfg"))
    if not (py or exists(repo, "requirements.txt") or exists(repo, "setup.py")):
        return
    out["languages"].append("python")
    if "pytest" in py or exists(repo, "pytest.ini") or exists(repo, "tests") or exists(repo, "conftest.py"):
        out["commands"].setdefault("test", "python -m pytest -q")
    if "ruff" in py or exists(repo, "ruff.toml") or exists(repo, ".ruff.toml"):
        out["commands"].setdefault("lint", "ruff check .")
    elif "flake8" in py or exists(repo, ".flake8"):
        out["commands"].setdefault("lint", "flake8")


def detect_go(repo, out):
    if exists(repo, "go.mod"):
        out["languages"].append("go")
        out["commands"].setdefault("build", "go build ./...")
        out["commands"].setdefault("test", "go test ./...")
        out["commands"].setdefault("lint", "golangci-lint run" if exists(repo, ".golangci.yml") else "go vet ./...")


def detect_rust(repo, out):
    if exists(repo, "Cargo.toml"):
        out["languages"].append("rust")
        out["commands"].setdefault("build", "cargo build")
        out["commands"].setdefault("test", "cargo test")
        out["commands"].setdefault("lint", "cargo clippy -- -D warnings")


def detect_jvm(repo, out):
    if exists(repo, "gradlew"):
        out["languages"].append("jvm (gradle)")
        out["commands"].setdefault("build", "./gradlew assemble")
        out["commands"].setdefault("test", "./gradlew test")
    elif exists(repo, "pom.xml"):
        out["languages"].append("jvm (maven)")
        out["commands"].setdefault("build", "mvn -q -DskipTests package")
        out["commands"].setdefault("test", "mvn -q test")


def detect_make(repo, out):
    mk = read(os.path.join(repo, "Makefile"))
    if not mk:
        return
    targets = set(re.findall(r"^([A-Za-z0-9_-]+):", mk, re.M))
    for k in ("build", "test", "lint"):
        if k in targets:
            out["commands"].setdefault(k, f"make {k}")


def detect_ci(repo, out):
    wf = os.path.join(repo, ".github", "workflows")
    if os.path.isdir(wf):
        for fn in sorted(os.listdir(wf)):
            if fn.endswith((".yml", ".yaml")):
                p = os.path.join(".github", "workflows", fn)
                out["ci_files"].append(p)
                for m in re.finditer(r"^\s*(?:-\s*)?run:\s*(?!\|)(.+)$", read(os.path.join(repo, p)), re.M):
                    cmd = m.group(1).strip().strip('"').strip("'")
                    if cmd and cmd not in out["ci_run_commands"] and len(out["ci_run_commands"]) < 25:
                        out["ci_run_commands"].append(cmd)
    for p in (".gitlab-ci.yml", ".circleci/config.yml", "Jenkinsfile", "bitbucket-pipelines.yml"):
        if exists(repo, p):
            out["ci_files"].append(p)


def detect_docs(repo, out):
    for p in ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md"):
        if exists(repo, p):
            out["contributing"] = {"path": p, "excerpt": read(os.path.join(repo, p), 6000)}
            break
    for p in (".github/pull_request_template.md", ".github/PULL_REQUEST_TEMPLATE.md",
              "pull_request_template.md", "docs/pull_request_template.md", "PULL_REQUEST_TEMPLATE.md"):
        if exists(repo, p):
            out["pr_template"] = {"path": p, "text": read(os.path.join(repo, p), 6000)}
            break
    for p in (".eslintrc", ".eslintrc.js", ".eslintrc.json", "eslint.config.js", "eslint.config.mjs",
              ".prettierrc", "biome.json", "ruff.toml", ".golangci.yml", ".editorconfig", ".rubocop.yml"):
        if exists(repo, p):
            out["lint_configs"].append(p)


def suggest(out):
    """Interview pre-fills derived from what the repo already says."""
    s = {
        "plan_stop_when": [],
        "verify_must_pass": [],
        "human_checks": [],
        "review_perspectives": ["correctness", "security", "tests", "simplicity"],
        "pr_must_include": [],
    }
    tpl = (out.get("pr_template") or {}).get("text", "")
    for h in re.findall(r"^#{1,3}\s+(.+)$", tpl, re.M):
        s["pr_must_include"].append(h.strip())
    for item in re.findall(r"^\s*[-*]\s*\[ \]\s*(.+)$", tpl, re.M):
        low = item.lower()
        if any(w in low for w in ("screenshot", "스크린샷", "manual", "수동", "qa", "design", "디자인")):
            s["human_checks"].append(item.strip())
    known = set(out["commands"].values())
    for cmd in out["ci_run_commands"]:
        if any(w in cmd for w in ("test", "lint", "check", "vet", "typecheck", "build")) and cmd not in known:
            s["verify_must_pass"].append(cmd)
    contrib = (out.get("contributing") or {}).get("excerpt", "").lower()
    if "migration" in contrib or "마이그레이션" in contrib:
        s["plan_stop_when"].append("The change needs a database migration")
    if "breaking" in contrib or "semver" in contrib:
        s["plan_stop_when"].append("The change breaks a public API or needs a major version bump")
    return s


def main():
    repo = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    top = git(repo, "rev-parse", "--show-toplevel")
    if not top:
        print(json.dumps({"error": "not a git repository", "repo": repo}))
        sys.exit(1)
    repo = top
    out = {
        "repo": repo, "languages": [], "commands": {}, "ci_files": [], "ci_run_commands": [],
        "contributing": None, "pr_template": None, "lint_configs": [],
    }
    head = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    out["base_branch"] = head.split("/", 1)[1] if "/" in head else (git(repo, "branch", "--show-current") or "main")
    remote = git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", remote)
    out["github_repo"] = m.group(1) if m else None
    for f in (detect_node, detect_python, detect_go, detect_rust, detect_jvm, detect_make, detect_ci, detect_docs):
        f(repo, out)
    out["existing"] = {
        "agents_md": exists(repo, "AGENTS.md"),
        "claude_md": exists(repo, "CLAUDE.md"),
        "harness": exists(repo, ".harness", "config.yml"),
    }
    out["plan_guess"] = "api" if os.environ.get("ANTHROPIC_API_KEY") else "subscription"
    out["tracker_guess"] = "github" if out["github_repo"] else None
    out["suggested"] = suggest(out)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
