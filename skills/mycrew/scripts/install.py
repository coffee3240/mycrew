#!/usr/bin/env python3
"""Write the mycrew harness into a repository.

usage: install.py <repo_path> --answers answers.json [--force] [--dry-run]

answers.json (every key optional; missing values fall back to defaults):
{
  "base_branch": "main",
  "tracker": {"type": "github", "github": {"repo": "owner/name"},
              "jira": {"base_url": "https://x.atlassian.net", "project": "ABC"},
              "linear": {"team": "ENG"}},
  "commands": {"build": "...", "test": "...", "lint": "..."},
  "budget": {"plan": "subscription" | "api", "tier": "pro" | "max"},
  "protected_paths": ["migrations/**", ...],
  "interview": {
    "plan_stop_when": [...], "verify_must_pass": [...], "human_checks": [...],
    "review_perspectives": [...], "pr_must_include": [...]
  },
  "pr_template_path": ".github/pull_request_template.md"
}

Generated files: AGENTS.md, CLAUDE.md (marked block, merged into existing files), .harness/**,
.gitignore entries. status/ and runs/ are never touched. Prints the list of written files.
"""
import argparse
import json
import os
import shutil
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = os.path.join(os.path.dirname(HERE), "templates")
BEGIN = "<!-- mycrew:begin -->"
END = "<!-- mycrew:end -->"

DEFAULT_PROTECTED = [
    "**/migrations/**", "db/migrate/**", "infra/**", "terraform/**", "**/*.tf",
    ".github/workflows/**", "**/.env", "**/.env.*", "**/secrets/**", ".harness/**",
]
DEFAULT_STOP_WHEN = ["You cannot write acceptance criteria that a test or command can check."]
DEFAULT_PERSPECTIVES = ["correctness", "security", "tests", "simplicity"]
DEFAULT_PR = ["Summary of the plan and acceptance criteria",
              "Test results (which config commands ran and passed)",
              "Review summary (rounds, what was fixed)",
              "Link to the issue"]
BUDGETS = {
    # Provisional numbers. Tune them after the pilot (see the design doc).
    "pro": {"max_turns_per_issue": 120, "max_turns_per_stage": 40, "max_concurrent_workers": 1},
    "max": {"max_turns_per_issue": 300, "max_turns_per_stage": 60, "max_concurrent_workers": 3},
    "api": {"max_turns_per_issue": 300, "max_turns_per_stage": 60, "max_concurrent_workers": 3,
            "max_usd_per_issue": 10, "max_usd_per_day": 40},
}


def q(v):
    """YAML scalar."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return json.dumps(str(v), ensure_ascii=False)


def ylist(items, indent):
    pad = " " * indent
    if not items:
        return " []"
    return "\n" + "\n".join(f"{pad}- {q(x)}" for x in items)


def bullets(items, empty="- (none)"):
    return "\n".join(f"- {x}" for x in items) if items else empty


def render_config(a):
    t = a.get("tracker", {}) or {}
    ttype = t.get("type", "github")
    b = a.get("budget", {}) or {}
    plan = b.get("plan", "subscription")
    tier = b.get("tier", "max") if plan != "api" else None
    bud = dict(BUDGETS["api" if plan == "api" else (tier or "max")])
    bud.update({k: v for k, v in b.items() if k not in ("plan", "tier")})
    c = a.get("commands", {}) or {}
    iv = a.get("interview", {}) or {}
    gh = (t.get("github") or {})
    jr = (t.get("jira") or {})
    ln = (t.get("linear") or {})
    lines = [
        "# mycrew harness config. Commit this file.",
        "# Agents read it as context/config.json; humans tune limits here.",
        "version: 1",
        "",
        "project:",
        f"  base_branch: {q(a.get('base_branch', 'main'))}",
        f"  branch_prefix: {q('harness/')}",
        "",
        "# The verify stage runs these in order: build, lint, test, then verify.must_pass.",
        "commands:",
        f"  build: {q(c.get('build'))}",
        f"  lint: {q(c.get('lint'))}",
        f"  test: {q(c.get('test'))}",
        "",
        "verify:",
        f"  must_pass:{ylist(iv.get('verify_must_pass', []), 4)}",
        "  # Things only a human can check. They go into the PR checklist and the dashboard.",
        f"  human_checks:{ylist(iv.get('human_checks', []), 4)}",
        "  timeout_seconds: 1800",
        "",
        "# Editing these stops the run with needs_human=protected_path.",
        f"protected_paths:{ylist(a.get('protected_paths') or DEFAULT_PROTECTED, 2)}",
        "",
        "# Budget is per user. Numbers are provisional until the pilot.",
        "budget:",
        f"  plan: {q(plan)}            # subscription | api",
        f"  tier: {q(tier)}            # pro | max (subscription only)",
        f"  max_turns_per_issue: {q(bud.get('max_turns_per_issue'))}",
        f"  max_turns_per_stage: {q(bud.get('max_turns_per_stage'))}",
        f"  max_concurrent_workers: {q(bud.get('max_concurrent_workers'))}",
        f"  max_usd_per_issue: {q(bud.get('max_usd_per_issue'))}   # api only",
        f"  max_usd_per_day: {q(bud.get('max_usd_per_day'))}     # api only",
        "",
        "limits:",
        "  same_failure: 2       # same error signature this many times -> repeated_failure",
        "  review_rounds: 3      # review -> implement round trips before repeated_failure",
        "  ci_attempts: 3",
        "",
        "review:",
        f"  perspectives:{ylist(iv.get('review_perspectives') or DEFAULT_PERSPECTIVES, 4)}",
        "",
        "tracker:",
        f"  type: {q(ttype)}        # github | jira | linear",
        "  comment_on_stop: true",
        "  github:",
        f"    repo: {q(gh.get('repo'))}",
        "  jira:",
        f"    base_url: {q(jr.get('base_url'))}",
        f"    project: {q(jr.get('project'))}",
        "  linear:",
        f"    team: {q(ln.get('team'))}",
        "",
        "# Agent adapters live in .harness/adapters/agents/<name>.sh",
        "agents:",
        "  writer: \"claude-code\"",
        "  reviewer: \"claude-code\"",
        "  options:",
        "    claude-code:",
        "      model: null",
        "",
        "launcher:",
        "  type: \"orca\"",
        "  orca:",
        "    repo: null          # Orca repo selector; null = path:<repo root>",
        "",
        "ci:",
        "  enabled: true",
        "  timeout_seconds: 3600",
        "",
        "retro:",
        "  enabled: true",
        "",
        "# Extra tool permissions for the worker (Claude Code permission rules).",
        "permissions:",
        "  allow: []",
        "  deny: []",
        "",
        "dashboard:",
        "  port: 7420",
        "  stale_minutes: 20",
        "",
    ]
    return "\n".join(lines)


def render_rules(a, repo):
    iv = a.get("interview", {}) or {}
    c = a.get("commands", {}) or {}
    cmds = [f"{i + 1}. `{c[k]}` ({k})" for i, k in enumerate(k for k in ("build", "lint", "test") if c.get(k))]
    tpl_path = a.get("pr_template_path")
    note = (f"This repository has a PR template at `{tpl_path}`. Fill in every section of it; "
            "put anything above that it does not cover at the end.") if tpl_path else ""
    return {
        "PLAN_STOP_WHEN": bullets(DEFAULT_STOP_WHEN + list(iv.get("plan_stop_when", []))),
        "BRANCH_PREFIX": "harness/",
        "PROTECTED_PATHS": "\n".join(f"  - `{p}`" for p in (a.get("protected_paths") or DEFAULT_PROTECTED)),
        "VERIFY_COMMANDS": "\n".join(cmds) if cmds else "(no build/lint/test commands configured yet; set them in config.yml)",
        "VERIFY_MUST_PASS": bullets([f"`{x}`" for x in iv.get("verify_must_pass", [])]),
        "HUMAN_CHECKS": bullets(iv.get("human_checks", [])),
        "REVIEW_PERSPECTIVES": bullets(iv.get("review_perspectives") or DEFAULT_PERSPECTIVES),
        "PR_MUST_INCLUDE": "\n".join(f"  - {x}" for x in (iv.get("pr_must_include") or DEFAULT_PR)),
        "PR_TEMPLATE_NOTE": note,
        "BASE_BRANCH": a.get("base_branch", "main"),
    }


def fill(text, vals):
    for k, v in vals.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


def merge_block(path, body, written, dry):
    block = f"{BEGIN}\n{body.strip()}\n{END}\n"
    old = ""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            old = f.read()
    if BEGIN in old and END in old:
        new = old[:old.index(BEGIN)] + block + old[old.index(END) + len(END):].lstrip("\n")
    elif old.strip():
        new = old.rstrip("\n") + "\n\n" + block
    else:
        new = block
    if new != old:
        write(path, new, written, dry)


def write(path, text, written, dry, mode=None):
    written.append(path)
    if dry:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("--answers", required=True)
    ap.add_argument("--force", action="store_true", help="overwrite existing config.yml and rules")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    repo = os.path.abspath(args.repo)
    with open(args.answers, encoding="utf-8") as f:
        a = json.load(f)
    h = os.path.join(repo, ".harness")
    if os.path.exists(os.path.join(h, "config.yml")) and not args.force:
        sys.exit("mycrew is already installed here (.harness/config.yml exists). Re-run with --force to "
                 "regenerate config and rules from new answers; status/ and runs/ are kept.")
    ttype = (a.get("tracker") or {}).get("type", "github")
    if ttype not in ("github", "jira", "linear"):
        sys.exit(f"unknown tracker type: {ttype}")

    written = []
    exe = stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
    vals = render_rules(a, repo)
    th = os.path.join(TPL, "harness")
    for root, _dirs, files in os.walk(th):
        rel_root = os.path.relpath(root, th)
        for fn in files:
            rel = os.path.normpath(os.path.join(rel_root, fn))
            if rel.startswith(os.path.join("adapters", "trackers")) and fn != f"{ttype}.sh":
                continue  # only the chosen tracker adapter
            with open(os.path.join(root, fn), encoding="utf-8") as f:
                text = f.read()
            if rel.startswith("rules"):
                text = fill(text, vals)
            mode = exe if fn.endswith((".sh", ".py")) else None
            write(os.path.join(h, rel), text, written, args.dry_run, mode)
    write(os.path.join(h, "config.yml"), render_config(a), written, args.dry_run)

    with open(os.path.join(TPL, "AGENTS.md"), encoding="utf-8") as f:
        agents = f.read()
    with open(os.path.join(TPL, "CLAUDE.md"), encoding="utf-8") as f:
        claude = f.read()
    agents_path = os.path.join(repo, "AGENTS.md")
    if os.path.exists(agents_path) and BEGIN not in open(agents_path, encoding="utf-8").read():
        agents = agents.replace("# AGENTS.md\n", "## AI team harness (mycrew)\n", 1)
    merge_block(agents_path, agents, written, args.dry_run)
    merge_block(os.path.join(repo, "CLAUDE.md"), claude, written, args.dry_run)

    gi = os.path.join(repo, ".gitignore")
    old = open(gi, encoding="utf-8").read() if os.path.exists(gi) else ""
    need = [x for x in (".harness/status/", ".harness/runs/") if x not in old.split("\n")]
    if need:
        text = old.rstrip("\n") + ("\n\n" if old.strip() else "") + "# mycrew run state\n" + "\n".join(need) + "\n"
        write(gi, text, written, args.dry_run)

    for p in written:
        print(os.path.relpath(p, repo))


if __name__ == "__main__":
    main()
