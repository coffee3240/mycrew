#!/usr/bin/env python3
"""mycrew core (phase 1).

Stdlib only. Drives one issue through
intake -> plan -> implement -> verify -> review -> pr -> ci -> merge_wait (+ retro),
writing the status contract in .harness/status/<issue>.json.

Subcommands:
  run <issue> [--resume]        start (or resume) a worker through the launcher adapter
  worker <issue> --worktree P   the stage loop; runs inside the launcher's terminal
  review <issue> --worktree P   run only the review stage once (debugging)
  status [--json]               table of all issues
  retro                         collect retro.md files into runs/_retro/summary.md
  board [--port N]              read-only local dashboard on 127.0.0.1
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse

STAGES = ["intake", "plan", "implement", "verify", "review", "pr", "ci",
          "merge_wait", "post_merge", "retro", "done"]
STATES = ["running", "blocked", "failed", "done"]
NEEDS_HUMAN = [None, "ambiguous_requirements", "merge_approval", "repeated_failure",
               "budget_exceeded", "protected_path"]
RULE_FOR_STAGE = {
    "plan": "01-plan.md",
    "implement": "02-implement.md",
    "verify": "03-verify.md",
    "review": "04-review.md",
    "pr": "05-pr.md",
    "ci": "05-pr.md",
    "retro": "06-retro.md",
}


# --------------------------------------------------------------------------- utils

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today() -> str:
    return dt.date.today().isoformat()


def die(msg: str, code: int = 1):
    print(f"[harness] {msg}", file=sys.stderr)
    sys.exit(code)


def log(msg: str):
    print(f"[harness {dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def sh(cmd, cwd=None, env=None, timeout=None, check=False):
    """Run a command, return (code, combined output)."""
    try:
        p = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, shell=isinstance(cmd, str),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        return 124, out + f"\n[harness] timed out after {timeout}s"
    if check and p.returncode != 0:
        die(f"command failed ({p.returncode}): {cmd}\n{p.stdout}")
    return p.returncode, p.stdout


def write_atomic(path: str, text: str):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=os.path.basename(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read(path: str, default: str = "") -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return default


# ------------------------------------------------------------------ mini YAML

def _scalar(v: str):
    v = v.strip()
    if v == "" or v in ("null", "~", "Null", "NULL"):
        return None
    if v in ("true", "True", "yes"):
        return True
    if v in ("false", "False", "no"):
        return False
    if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
        s = v[1:-1]
        return s.replace('\\"', '"') if v[0] == '"' else s.replace("''", "'")
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        if not inner:
            return []
        return [_scalar(x) for x in _split_flow(inner)]
    if v == "{}":
        return {}
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    if re.fullmatch(r"-?\d+\.\d*", v):
        return float(v)
    return v


def _split_flow(s: str):
    out, cur, q = [], "", None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            cur += ch
        elif ch == ",":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return out


def _strip_comment(line: str) -> str:
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def parse_yaml(text: str):
    """Block-style YAML subset: nested maps, lists of scalars, flow lists, comments."""
    lines = []
    for raw in text.splitlines():
        s = _strip_comment(raw)
        if s.strip():
            lines.append((len(s) - len(s.lstrip(" ")), s.strip()))
    pos = 0

    def block(indent):
        nonlocal pos
        if pos >= len(lines):
            return None
        if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
            items = []
            while pos < len(lines) and lines[pos][0] == indent and (lines[pos][1].startswith("-")):
                items.append(_scalar(lines[pos][1][1:]))
                pos += 1
            return items
        m = {}
        while pos < len(lines) and lines[pos][0] == indent:
            key, _, rest = lines[pos][1].partition(":")
            key = key.strip().strip('"').strip("'")
            pos += 1
            if rest.strip():
                m[key] = _scalar(rest)
            elif pos < len(lines) and lines[pos][0] > indent:
                m[key] = block(lines[pos][0])
            elif pos < len(lines) and lines[pos][0] == indent and lines[pos][1].startswith("-"):
                m[key] = block(indent)
            else:
                m[key] = None
        return m

    return block(lines[0][0]) if lines else {}


def load_yaml(path: str):
    text = read(path)
    if os.environ.get("HARNESS_NO_PYYAML") != "1":
        try:
            import yaml  # type: ignore
            return yaml.safe_load(text) or {}
        except ImportError:
            pass
    return parse_yaml(text) or {}


# --------------------------------------------------------------------- context

class Ctx:
    def __init__(self):
        code, out = sh(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"])
        if code != 0:
            die("not inside a git repository")
        common = out.strip()
        self.root = os.path.dirname(common) if os.path.basename(common) == ".git" else common
        self.h = os.path.join(self.root, ".harness")
        if not os.path.isfile(os.path.join(self.h, "config.yml")):
            die(f"{self.h}/config.yml not found. Run the mycrew init first.")
        self.cfg = load_yaml(os.path.join(self.h, "config.yml"))
        self.status_dir = os.path.join(self.h, "status")
        self.runs_dir = os.path.join(self.h, "runs")
        os.makedirs(self.status_dir, exist_ok=True)
        os.makedirs(self.runs_dir, exist_ok=True)

    def c(self, dotted: str, default=None):
        cur = self.cfg
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur or cur[part] is None:
                return default
            cur = cur[part]
        return cur

    # paths
    def status_path(self, key):
        return os.path.join(self.status_dir, f"{key}.json")

    def run_dir(self, key):
        d = os.path.join(self.runs_dir, key)
        os.makedirs(d, exist_ok=True)
        return d

    def adapter(self, kind, name):
        p = os.path.join(self.h, "adapters", kind, f"{name}.sh")
        if not os.path.isfile(p):
            die(f"adapter not found: {p}")
        return p

    def adapter_env(self, key=None):
        env = dict(os.environ)
        env["HARNESS_ROOT"] = self.root
        env["HARNESS_DIR"] = self.h
        t = self.c("tracker.type", "github")
        env["HARNESS_TRACKER"] = t
        for sect in ("github", "jira", "linear"):
            vals = self.c(f"tracker.{sect}", {}) or {}
            for k, v in vals.items():
                if v is not None:
                    env[f"HARNESS_{sect.upper()}_{k.upper()}"] = str(v)
        if key:
            env["HARNESS_ISSUE"] = key
            env["HARNESS_RUN_DIR"] = self.run_dir(key)
        return env


def issue_key(ctx: Ctx, raw: str) -> str:
    raw = raw.strip().lstrip("#")
    if ctx.c("tracker.type", "github") == "github" and raw.isdigit():
        return f"GH-{raw}"
    return re.sub(r"[^A-Za-z0-9._-]", "-", raw)


def raw_issue(key: str) -> str:
    return key[3:] if key.startswith("GH-") else key


# ----------------------------------------------------------------- status I/O

def new_status(key, title=""):
    return {
        "issue": key,
        "title": title,
        "stage": "intake",
        "state": "running",
        "needs_human": None,
        "branch": None,
        "worktree": None,
        "pr": None,
        "attempts": {"verify": 0, "review": 0, "ci": 0},
        "last_failure": None,
        "summary": "",
        "metrics": {"turns": 0, "human_interventions": 0, "cost_usd": 0.0,
                    "cost_equiv_usd": 0.0, "started_at": now_iso()},
        "stops": [],
        "human_checks": [],
        "updated_at": now_iso(),
    }


def load_status(ctx, key):
    p = ctx.status_path(key)
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_status(ctx, st):
    st["updated_at"] = now_iso()
    write_atomic(ctx.status_path(st["issue"]), json.dumps(st, ensure_ascii=False, indent=2) + "\n")


def all_statuses(ctx):
    out = []
    for fn in sorted(os.listdir(ctx.status_dir)):
        if fn.endswith(".json") and not fn.startswith("_"):
            try:
                with open(os.path.join(ctx.status_dir, fn), encoding="utf-8") as f:
                    out.append(json.load(f))
            except (OSError, json.JSONDecodeError):
                continue
    return out


def ledger_add(ctx, usd: float):
    p = os.path.join(ctx.status_dir, "_ledger.json")
    data = json.loads(read(p, "{}") or "{}")
    data[today()] = round(data.get(today(), 0.0) + usd, 4)
    write_atomic(p, json.dumps(data, indent=2) + "\n")


def ledger_today(ctx) -> float:
    p = os.path.join(ctx.status_dir, "_ledger.json")
    return float(json.loads(read(p, "{}") or "{}").get(today(), 0.0))


# ------------------------------------------------------------------- run cmd

def cmd_run(args):
    ctx = Ctx()
    key = issue_key(ctx, args.issue)
    st = load_status(ctx, key)
    if st and st["state"] == "running" and not args.force:
        die(f"{key} is already running (stage {st['stage']}). Use --force if the worker died.")
    if st and not args.resume and st["state"] != "done" and not args.force:
        die(f"{key} already has a status ({st['state']}, {st['stage']}). Use --resume to continue it.")

    running = [s for s in all_statuses(ctx) if s["state"] == "running" and s["issue"] != key]
    cap = int(ctx.c("budget.max_concurrent_workers", 1))
    if len(running) >= cap:
        die(f"{len(running)} workers already running (max_concurrent_workers={cap}).")
    if ctx.c("budget.plan") == "api":
        day_cap = ctx.c("budget.max_usd_per_day")
        if day_cap is not None and ledger_today(ctx) >= float(day_cap):
            die(f"daily budget reached (${ledger_today(ctx):.2f} >= ${day_cap}).")

    if st and args.resume:
        if st.get("needs_human") == "merge_approval":
            die(f"{key} is waiting for a human merge. Nothing to resume.")
        st["metrics"]["human_interventions"] = st["metrics"].get("human_interventions", 0) + 1
        st["state"] = "running"
        st["needs_human"] = None
        if st.get("last_failure"):
            st["last_failure"]["count"] = 0
        st["summary"] = "resumed by human"
    else:
        st = new_status(key)
    st["branch"] = st.get("branch") or f"{ctx.c('project.branch_prefix', 'harness/')}{key}"
    save_status(ctx, st)

    launcher = ctx.c("launcher.type", "orca")
    env = ctx.adapter_env(key)
    env["HARNESS_BRANCH"] = st["branch"]
    env["HARNESS_BASE_BRANCH"] = str(ctx.c("project.base_branch", "main"))
    env["HARNESS_RAW_ISSUE"] = raw_issue(key)
    env["HARNESS_EXISTING_WORKTREE"] = st.get("worktree") or ""
    orca_repo = ctx.c("launcher.orca.repo")
    if orca_repo:
        env["HARNESS_ORCA_REPO"] = str(orca_repo)
    worker_cmd = f"python3 {shlex_quote(os.path.join(ctx.h, 'bin', 'harness.py'))} worker {key}"
    env["HARNESS_WORKER_CMD"] = worker_cmd
    code, out = sh([ctx.adapter("launchers", launcher), "launch", key], env=env)
    print(out, end="")
    if code != 0:
        st = load_status(ctx, key) or st
        st["state"] = "failed"
        st["summary"] = f"launcher '{launcher}' failed (exit {code})"
        save_status(ctx, st)
        die(f"launcher failed: {launcher}")


def shlex_quote(s):
    import shlex
    return shlex.quote(s)


# ---------------------------------------------------------------- worker loop

class Blocked(Exception):
    def __init__(self, needs, summary):
        super().__init__(summary)
        if needs not in NEEDS_HUMAN or needs is None:
            # Agents sometimes invent reasons; keep the contract's enum and the wording in the summary.
            summary = f"{needs}: {summary}" if needs else summary
            needs = "repeated_failure"
        self.needs = needs
        self.summary = summary


class Worker:
    def __init__(self, ctx: Ctx, key: str, worktree: str):
        self.ctx = ctx
        self.key = key
        self.wt = os.path.abspath(worktree)
        self.rd = ctx.run_dir(key)
        self.st = load_status(ctx, key) or new_status(key)
        self.st["worktree"] = self.wt
        self.st["state"] = "running"
        self.st["needs_human"] = None
        self.st.setdefault("attempts", {}).setdefault("ci", 0)
        self.st["human_checks"] = list(ctx.c("verify.human_checks", []) or [])
        os.makedirs(os.path.join(self.rd, "prompts"), exist_ok=True)
        os.makedirs(os.path.join(self.rd, "logs"), exist_ok=True)
        self.logf = open(os.path.join(self.rd, "worker.log"), "a", encoding="utf-8")

    # -- bookkeeping
    def note(self, msg):
        line = f"{now_iso()} [{self.st['stage']}] {msg}"
        self.logf.write(line + "\n")
        self.logf.flush()
        log(msg)

    def save(self, summary=None):
        if summary is not None:
            self.st["summary"] = summary
        save_status(self.ctx, self.st)

    def goto(self, stage, summary=None):
        self.st["stage"] = stage
        self.save(summary)
        self.note(f"-> {stage}")

    def snapshot_context(self):
        """Freeze AGENTS.md + rules into the run dir so the agent reads one consistent set."""
        cdir = os.path.join(self.rd, "context")
        os.makedirs(cdir, exist_ok=True)
        shutil.copy(os.path.join(self.ctx.root, "AGENTS.md"), os.path.join(cdir, "AGENTS.md"))
        rdst = os.path.join(cdir, "rules")
        if os.path.isdir(rdst):
            shutil.rmtree(rdst)
        shutil.copytree(os.path.join(self.ctx.h, "rules"), rdst)
        write_atomic(os.path.join(cdir, "config.json"),
                     json.dumps(self.ctx.cfg, ensure_ascii=False, indent=2) + "\n")

    # -- budget
    def check_budget(self):
        m = self.st["metrics"]
        cap_turns = self.ctx.c("budget.max_turns_per_issue")
        if cap_turns is not None and m["turns"] >= int(cap_turns):
            raise Blocked("budget_exceeded", f"turn cap reached ({m['turns']}/{cap_turns})")
        if self.ctx.c("budget.plan") == "api":
            cap = self.ctx.c("budget.max_usd_per_issue")
            if cap is not None and m["cost_usd"] >= float(cap):
                raise Blocked("budget_exceeded", f"issue dollar cap reached (${m['cost_usd']:.2f}/${cap})")
            day = self.ctx.c("budget.max_usd_per_day")
            if day is not None and ledger_today(self.ctx) >= float(day):
                raise Blocked("budget_exceeded", f"daily dollar cap reached (${day})")

    def stage_turns(self, stage):
        per_stage = int(self.ctx.c(f"budget.max_turns_by_stage.{stage}",
                                   self.ctx.c("budget.max_turns_per_stage", 60)))
        cap = self.ctx.c("budget.max_turns_per_issue")
        if cap is None:
            return per_stage
        return max(1, min(per_stage, int(cap) - self.st["metrics"]["turns"]))

    def add_metrics(self, res):
        m = self.st["metrics"]
        turns = int(res.get("turns") or 0)
        cost = float(res.get("cost_usd") or 0.0)
        m["turns"] += turns
        if self.ctx.c("budget.plan") == "api":
            m["cost_usd"] = round(m.get("cost_usd", 0.0) + cost, 4)
            ledger_add(self.ctx, cost)
        else:
            m["cost_equiv_usd"] = round(m.get("cost_equiv_usd", 0.0) + cost, 4)
        self.save()

    # -- failures
    @staticmethod
    def signature(text: str) -> str:
        tail = "\n".join(text.strip().splitlines()[-60:])
        norm = re.sub(r"0x[0-9a-fA-F]+", "<hex>", tail)
        norm = re.sub(r"\b[0-9a-f]{7,40}\b", "<sha>", norm)
        norm = re.sub(r"\d+(\.\d+)?(ms|s|m)?\b", "<n>", norm)
        norm = re.sub(r"/(tmp|var|private)[^\s:]*", "<tmp>", norm)
        norm = re.sub(r"[ \t]+", " ", norm)
        return hashlib.sha1(norm.encode()).hexdigest()[:16]

    def record_failure(self, stage, text):
        sig = self.signature(text)
        lf = self.st.get("last_failure")
        if lf and lf.get("signature") == sig and lf.get("stage") == stage:
            lf["count"] = int(lf.get("count", 0)) + 1
        else:
            lf = {"stage": stage, "signature": sig, "count": 1}
        self.st["last_failure"] = lf
        self.save()
        limit = int(self.ctx.c("limits.same_failure", 2))
        if lf["count"] >= limit:
            raise Blocked("repeated_failure", f"same {stage} failure {lf['count']} times (signature {sig})")

    # -- agent calls
    def prompt_header(self, stage):
        c = os.path.join(self.rd, "context")
        rule = RULE_FOR_STAGE.get(stage)
        lines = [
            f"You are the {'Reviewer' if stage == 'review' else 'Worker'} of the mycrew AI team harness.",
            f"Issue: {self.key}. Current stage: {stage}.",
            f"Your working tree is {self.wt} (branch {self.st['branch']}). Stay inside it.",
            "Your shell already starts in the working tree. Run commands in their plain form: no `cd ... &&`,",
            "no `git -C`, no pipes or redirects. Other forms are not on the permission allowlist and get denied.",
            f"Run directory (inputs and outputs for this issue): {self.rd}",
            "",
            "Read these first, and nothing else from the harness:",
            f"- {c}/AGENTS.md (index)",
        ]
        if rule:
            lines.append(f"- {c}/rules/{rule} (rules for this stage)")
        lines.append(f"- {c}/config.json (commands, protected paths, limits)")
        return lines

    def result_contract(self):
        return [
            "",
            "When you finish, write the stage result as JSON to:",
            f"  {self.rd}/stage-result.json",
            'Shape: {"outcome": "ok" | "needs_human", "reason": "<needs_human value or empty>",',
            '        "summary": "<one line, for the human dashboard>", "pr_url": "<only in pr stage>"}',
            "Use outcome needs_human only for the stop conditions in your stage rules.",
        ]

    def call_agent(self, stage, body_lines, role="writer", perspective=None):
        self.check_budget()
        n = len(os.listdir(os.path.join(self.rd, "prompts"))) + 1
        tag = f"{n:02d}-{stage}" + (f"-{perspective}" if perspective else "")
        pf = os.path.join(self.rd, "prompts", f"{tag}.md")
        write_atomic(pf, "\n".join(body_lines) + "\n")
        rp = os.path.join(self.rd, "stage-result.json")
        if os.path.exists(rp) and role == "writer":
            os.remove(rp)
        agent = self.ctx.c(f"agents.{'reviewer' if role == 'reviewer' else 'writer'}", "claude-code")
        env = self.ctx.adapter_env(self.key)
        env["HARNESS_PROMPT_FILE"] = pf
        env["HARNESS_MAX_TURNS"] = str(self.stage_turns(stage))
        env["HARNESS_LOG_PREFIX"] = os.path.join(self.rd, "logs", tag)
        env["HARNESS_ALLOWED_TOOLS"] = "\n".join(self.allowed_tools())
        env["HARNESS_DISALLOWED_TOOLS"] = "\n".join(self.disallowed_tools())
        model = self.ctx.c(f"agents.options.{agent}.model")
        if model:
            env["HARNESS_MODEL"] = str(model)
        if self.ctx.c("budget.plan") == "api" and self.ctx.c("budget.max_usd_per_issue") is not None:
            left = float(self.ctx.c("budget.max_usd_per_issue")) - self.st["metrics"]["cost_usd"]
            env["HARNESS_MAX_USD"] = f"{max(left, 0.01):.2f}"
        action = ["review", perspective] if role == "reviewer" else ["run", stage]
        self.note(f"agent {agent} {' '.join(action)} (max {env['HARNESS_MAX_TURNS']} turns)")
        code, out = sh([self.ctx.adapter("agents", agent), *action, self.wt], env=env)
        res = {}
        for line in reversed(out.strip().splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    res = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        self.add_metrics(res)
        if res.get("error") == "usage_limit":
            self.st["budget_reset"] = res.get("reset_at") or res.get("message")
            raise Blocked("budget_exceeded", f"usage limit hit: {res.get('message', '')[:200]}")
        if code != 0 or res.get("error"):
            self.record_failure(stage, f"agent exit {code}: {res.get('message', out[-2000:])}")
            return None
        if role == "reviewer":
            return res
        result = {}
        if os.path.exists(rp):
            try:
                result = json.loads(read(rp))
            except json.JSONDecodeError:
                result = {}
        if not result:
            self.record_failure(stage, f"no stage-result.json written in {stage}")
            return None
        return result

    def allowed_tools(self):
        base = ["Read", "Glob", "Grep", "Edit", "Write", "TodoWrite"]
        git = ["Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)",
               "Bash(git add:*)", "Bash(git commit:*)", "Bash(git restore:*)", "Bash(git mv:*)",
               "Bash(git rm:*)", "Bash(git push:*)", "Bash(git fetch:*)", "Bash(git rebase:*)",
               "Bash(git switch:*)", "Bash(git checkout:*)", "Bash(git branch:*)", "Bash(git stash:*)"]
        gh = ["Bash(gh pr create:*)", "Bash(gh pr view:*)", "Bash(gh pr edit:*)", "Bash(gh pr checks:*)",
              "Bash(gh pr comment:*)", "Bash(gh run view:*)", "Bash(gh run list:*)", "Bash(gh issue view:*)",
              "Bash(gh api repos/:*)"]
        cmds = []
        for name in ("build", "test", "lint"):
            c = self.ctx.c(f"commands.{name}")
            if c:
                cmds.append(f"Bash({c}:*)")
        for c in self.ctx.c("verify.must_pass", []) or []:
            cmds.append(f"Bash({c}:*)")
        extra = list(self.ctx.c("permissions.allow", []) or [])
        return base + git + gh + cmds + extra

    def disallowed_tools(self):
        out = ["Bash(git push --force:*)", "Bash(git push -f:*)", "Bash(git reset --hard:*)",
               "Bash(gh pr merge:*)", "Bash(rm -rf:*)", "WebFetch", "WebSearch"]
        for p in self.ctx.c("protected_paths", []) or []:
            out += [f"Edit({p})", f"Write({p})"]
        out += list(self.ctx.c("permissions.deny", []) or [])
        return out

    # -- git helpers
    def base_ref(self):
        base = str(self.ctx.c("project.base_branch", "main"))
        code, _ = sh(["git", "rev-parse", "--verify", f"origin/{base}"], cwd=self.wt)
        return f"origin/{base}" if code == 0 else base

    def changed_files(self):
        files = set()
        _, out = sh(["git", "diff", "--name-only", f"{self.base_ref()}...HEAD"], cwd=self.wt)
        files.update(x for x in out.splitlines() if x.strip())
        _, out = sh(["git", "status", "--porcelain"], cwd=self.wt)
        for line in out.splitlines():
            if len(line) > 3:
                files.add(line[3:].split(" -> ")[-1].strip())
        return sorted(files)

    def protected_hits(self):
        pats = self.ctx.c("protected_paths", []) or []
        hits = []
        for f in self.changed_files():
            for p in pats:
                if fnmatch.fnmatch(f, p) or fnmatch.fnmatch(f, p.replace("**/", "")):
                    hits.append(f)
                    break
        return hits

    # -- stages
    def s_intake(self):
        tracker = self.ctx.c("tracker.type", "github")
        env = self.ctx.adapter_env(self.key)
        code, out = sh([self.ctx.adapter("trackers", tracker), "fetch", raw_issue(self.key)], env=env)
        if code != 0:
            self.record_failure("intake", out)
            raise Blocked("repeated_failure", f"could not fetch issue from {tracker}: {out.strip()[:200]}")
        write_atomic(os.path.join(self.rd, "issue.md"), out)
        first = out.strip().splitlines()[0] if out.strip() else self.key
        self.st["title"] = re.sub(r"^#+\s*", "", first)[:120]
        self.goto("plan", "issue fetched")

    def s_plan(self):
        answers = os.path.join(self.rd, "answers.md")
        body = self.prompt_header("plan") + [
            "",
            f"Input: {self.rd}/issue.md" + (f" and the human's answers in {answers}" if os.path.exists(answers) else ""),
            f"Output: {self.rd}/plan.md (acceptance criteria, scope, files to touch, test plan).",
            f"If you must stop, also write your questions to {self.rd}/questions.md.",
        ] + self.result_contract()
        r = self.call_agent("plan", body)
        if r is None:
            return
        if r.get("outcome") == "needs_human":
            raise Blocked(r.get("reason") or "ambiguous_requirements", r.get("summary") or "questions in questions.md")
        if not os.path.exists(os.path.join(self.rd, "plan.md")):
            self.record_failure("plan", "plan.md missing")
            return
        self.goto("implement", r.get("summary") or "plan written")

    def s_implement(self):
        fb = self.st.pop("pending_feedback", None)
        body = self.prompt_header("implement") + [
            "",
            f"Plan: {self.rd}/plan.md. Implement it inside the plan's scope and commit in small steps.",
        ]
        if fb:
            body.append(f"Fix this feedback first: {fb}")
        body += self.result_contract()
        r = self.call_agent("implement", body)
        if r is None:
            return
        if r.get("outcome") == "needs_human":
            raise Blocked(r.get("reason") or "ambiguous_requirements", r.get("summary") or "worker asked to stop")
        hits = self.protected_hits()
        if hits:
            raise Blocked("protected_path", "changes touch protected paths: " + ", ".join(hits[:5]))
        self.goto("verify", r.get("summary") or "implemented")

    def s_verify(self):
        cmds = []
        for name in ("build", "lint", "test"):
            c = self.ctx.c(f"commands.{name}")
            if c:
                cmds.append((name, c))
        for i, c in enumerate(self.ctx.c("verify.must_pass", []) or []):
            cmds.append((f"must_pass_{i + 1}", c))
        timeout = int(self.ctx.c("verify.timeout_seconds", 1800))
        self.st["attempts"]["verify"] = self.st["attempts"].get("verify", 0) + 1
        n = self.st["attempts"]["verify"]
        logp = os.path.join(self.rd, f"verify-{n}.log")
        report = []
        failed = None
        for name, c in cmds:
            self.note(f"verify: {name}: {c}")
            code, out = sh(c, cwd=self.wt, timeout=timeout)
            report.append(f"$ {c}\n(exit {code})\n{out}\n")
            if code != 0:
                failed = (name, c, out)
                break
        write_atomic(logp, "\n".join(report))
        if failed:
            name, c, out = failed
            self.save(f"verify failed: {name}")
            self.record_failure("verify", out)
            self.st["pending_feedback"] = f"verification `{c}` failed; see {logp}"
            self.goto("implement", f"verify {n} failed on {name}, fixing")
            return
        self.goto("review", f"verify passed ({len(cmds)} commands)")

    def s_review(self):
        rnd = self.st["attempts"].get("review", 0) + 1
        diff_path = os.path.join(self.rd, f"review-{rnd}.diff")
        _, diff = sh(["git", "diff", f"{self.base_ref()}...HEAD"], cwd=self.wt)
        _, wip = sh(["git", "diff", "HEAD"], cwd=self.wt)
        write_atomic(diff_path, diff + ("\n# uncommitted\n" + wip if wip.strip() else ""))
        perspectives = self.ctx.c("review.perspectives", ["correctness", "security", "tests", "simplicity"])
        total_must = 0
        sections = []
        for p in perspectives:
            out = os.path.join(self.rd, f"review-{rnd}-{p}.md")
            if os.path.exists(out):
                os.remove(out)
            body = self.prompt_header("review") + [
                "",
                f"Perspective: {p}. Review ONLY from this perspective.",
                f"Inputs: {self.rd}/plan.md and the diff in {diff_path}. You may read files in the working tree.",
                f"You cannot run commands. The latest test results are in {self.rd}/verify-{self.st['attempts'].get('verify', 0)}.log.",
                "Do not edit any file except your output.",
                f"Output: write {out}. Its FIRST line must be exactly `MUST_FIX: <n>`",
                "followed by sections `## Must fix`, `## Suggestions`, `## Ignorable`.",
            ]
            env_res = self.call_agent("review", body, role="reviewer", perspective=p)
            text = read(out)
            m = re.match(r"\s*MUST_FIX:\s*(\d+)", text)
            if env_res is None:
                return  # call_agent already recorded the failure
            if not m:
                self.record_failure("review", f"reviewer {p} wrote no valid output")
                return
            total_must += int(m.group(1))
            sections.append(f"# {p}\n\n{text}")
        merged = os.path.join(self.rd, f"review-{rnd}.md")
        write_atomic(merged, f"TOTAL_MUST_FIX: {total_must}\n\n" + "\n\n".join(sections))
        self.st["attempts"]["review"] = rnd
        if total_must == 0:
            self.st["last_failure"] = None
            self.goto("pr", f"review round {rnd}: no must-fix items")
            return
        if rnd > int(self.ctx.c("limits.review_rounds", 3)):
            raise Blocked("repeated_failure", f"review still has {total_must} must-fix items after {rnd} rounds")
        self.st["pending_feedback"] = f"reviewers found {total_must} must-fix items; see {merged}"
        self.goto("implement", f"review round {rnd}: {total_must} must-fix, fixing")

    def s_pr(self):
        rnd = self.st["attempts"].get("review", 0)
        checks = self.st.get("human_checks") or []
        body = self.prompt_header("pr") + [
            "",
            f"Push branch {self.st['branch']} and open a pull request against {self.ctx.c('project.base_branch', 'main')}.",
            f"Use {self.rd}/plan.md, the latest verify log, and {self.rd}/review-{rnd}.md for the body.",
            f"Link the issue {self.key}.",
        ]
        if checks:
            body.append("Add a 'Human checks' checklist with these unchecked items: " + "; ".join(checks))
        body.append("Never merge the PR.")
        body += self.result_contract()
        r = self.call_agent("pr", body)
        if r is None:
            return
        if r.get("outcome") == "needs_human":
            raise Blocked(r.get("reason") or "repeated_failure", r.get("summary") or "could not open the PR")
        url = r.get("pr_url")
        if not url:
            self.record_failure("pr", "no pr_url in stage-result")
            return
        self.st["pr"] = url
        tracker = self.ctx.c("tracker.type", "github")
        sh([self.ctx.adapter("trackers", tracker), "link-pr", raw_issue(self.key), url],
           env=self.ctx.adapter_env(self.key))
        self.goto("ci", "PR opened")

    def s_ci(self):
        if not self.ctx.c("ci.enabled", True):
            self.goto("merge_wait", "CI check disabled in config")
            return
        timeout = int(self.ctx.c("ci.timeout_seconds", 3600))
        self.note("waiting for CI checks")
        code, out = sh(["gh", "pr", "checks", self.st["pr"], "--watch", "--interval", "30"],
                       cwd=self.wt, timeout=timeout)
        write_atomic(os.path.join(self.rd, f"ci-{self.st['attempts'].get('ci', 0) + 1}.log"), out)
        if code == 0 or "no checks reported" in out.lower():
            self.st["last_failure"] = None
            self.goto("merge_wait", "CI green" if code == 0 else "no CI checks on this PR")
            return
        if code == 124:
            raise Blocked("repeated_failure", "CI did not finish in time")
        self.st["attempts"]["ci"] = self.st["attempts"].get("ci", 0) + 1
        if self.st["attempts"]["ci"] > int(self.ctx.c("limits.ci_attempts", 3)):
            raise Blocked("repeated_failure", "CI still failing after max attempts")
        self.record_failure("ci", out)
        body = self.prompt_header("ci") + [
            "",
            f"CI failed on {self.st['pr']}. Output: {self.rd}/ci-{self.st['attempts']['ci']}.log.",
            "Use `gh run view --log-failed` for details, fix, commit, push. Also answer unresolved review comments.",
        ] + self.result_contract()
        r = self.call_agent("ci", body)
        if r and r.get("outcome") == "needs_human":
            raise Blocked(r.get("reason") or "repeated_failure", r.get("summary") or "CI needs a human")

    def s_merge_wait(self):
        checks = self.st.get("human_checks") or []
        msg = "ready to merge" + (f" after {len(checks)} human checks" if checks else "")
        raise Blocked("merge_approval", msg)

    def retro(self):
        if os.path.exists(os.path.join(self.rd, "retro.md")) and self.st.get("needs_human") == "merge_approval":
            return
        try:
            body = self.prompt_header("retro") + [
                "",
                f"Look at {self.rd} (status, logs, reviews, worker.log) and write {self.rd}/retro.md:",
                "where the run got stuck, why, and concrete rule changes (file + diff-style suggestion).",
                "Do not change any rule files yourself.",
            ] + self.result_contract()
            saved = self.st.get("stage")
            self.st["stage"] = saved
            old = os.environ.get("HARNESS_RETRO")
            os.environ["HARNESS_RETRO"] = "1"
            self.call_agent("retro", body)
            if old is None:
                os.environ.pop("HARNESS_RETRO", None)
        except Blocked as b:
            self.note(f"retro skipped: {b.summary}")

    def block(self, needs, summary):
        self.st["state"] = "blocked"
        self.st["needs_human"] = needs
        self.st.setdefault("stops", []).append({"needs_human": needs, "stage": self.st["stage"], "at": now_iso()})
        self.st["metrics"]["human_interventions"] = self.st["metrics"].get("human_interventions", 0) + 1
        if self.st["stage"] == "merge_wait":
            self.st["metrics"]["finished_at"] = now_iso()
        self.save(summary)
        self.note(f"BLOCKED {needs}: {summary}")
        tracker = self.ctx.c("tracker.type", "github")
        if self.ctx.c("tracker.comment_on_stop", True):
            note = os.path.join(self.rd, "stop-comment.md")
            write_atomic(note, f"mycrew stopped at **{self.st['stage']}**: `{needs}`\n\n{summary}\n")
            sh([self.ctx.adapter("trackers", tracker), "comment", raw_issue(self.key), note],
               env=self.ctx.adapter_env(self.key))

    def loop(self):
        self.snapshot_context()
        self.save()
        handlers = {
            "intake": self.s_intake, "plan": self.s_plan, "implement": self.s_implement,
            "verify": self.s_verify, "review": self.s_review, "pr": self.s_pr, "ci": self.s_ci,
            "merge_wait": self.s_merge_wait,
        }
        guard = 0
        try:
            while True:
                guard += 1
                if guard > 200:
                    raise Blocked("repeated_failure", "stage loop guard tripped")
                h = handlers.get(self.st["stage"])
                if not h:
                    raise Blocked("repeated_failure", f"unknown stage {self.st['stage']}")
                h()
        except Blocked as b:
            self.block(b.needs, b.summary)
            if self.ctx.c("retro.enabled", True):
                self.retro()
        except KeyboardInterrupt:
            self.st["state"] = "failed"
            self.save("interrupted by human")
            raise
        except Exception as e:  # noqa: BLE001
            self.st["state"] = "failed"
            self.save(f"harness error: {e}")
            raise


def cmd_worker(args):
    ctx = Ctx()
    key = issue_key(ctx, args.issue)
    wt = args.worktree or os.getcwd()
    Worker(ctx, key, wt).loop()
    st = load_status(ctx, key)
    print(json.dumps({k: st[k] for k in ("issue", "stage", "state", "needs_human", "pr", "summary")},
                     ensure_ascii=False))


def cmd_review(args):
    ctx = Ctx()
    key = issue_key(ctx, args.issue)
    w = Worker(ctx, key, args.worktree or os.getcwd())
    w.snapshot_context()
    try:
        w.s_review()
    except Blocked as b:
        w.block(b.needs, b.summary)
    st = load_status(ctx, key)
    print(f"{key}: stage={st['stage']} review_round={st['attempts'].get('review')} summary={st['summary']}")


# ------------------------------------------------------------------- status

def bucket(st):
    n = st.get("needs_human")
    if st.get("state") == "running":
        return "running"
    if n == "merge_approval":
        return "review_request" if st.get("human_checks") else "merge_now"
    if n == "ambiguous_requirements":
        return "answer_needed"
    if st.get("state") == "done":
        return "done"
    return "on_hold"


BUCKET_LABEL = {"merge_now": "지금 머지", "review_request": "리뷰 요청", "answer_needed": "답변 필요",
                "on_hold": "보류", "running": "진행 중", "done": "완료"}


def cmd_status(args):
    ctx = Ctx()
    sts = all_statuses(ctx)
    if args.json:
        print(json.dumps(sts, ensure_ascii=False, indent=2))
        return
    if not sts:
        print("no issues yet. Start one with .harness/bin/new-worker.sh <issue>")
        return
    order = ["merge_now", "review_request", "answer_needed", "on_hold", "running", "done"]
    rows = sorted(sts, key=lambda s: order.index(bucket(s)))
    print(f"{'구분':<8} {'이슈':<12} {'단계':<11} {'사유':<23} {'턴':>5} {'비용':>8}  요약")
    tot_t = tot_c = interventions = 0
    for s in rows:
        m = s.get("metrics", {})
        cost = m.get("cost_usd") or m.get("cost_equiv_usd") or 0
        tot_t += m.get("turns", 0)
        tot_c += cost
        interventions += m.get("human_interventions", 0)
        print(f"{BUCKET_LABEL[bucket(s)]:<8} {s['issue']:<12} {s['stage']:<11} {str(s.get('needs_human') or '-'):<23}"
              f" {m.get('turns', 0):>5} {cost:>8.2f}  {s.get('summary', '')[:60]}")
        if s.get("pr"):
            print(f"{'':<8} {'':<12} PR: {s['pr']}")
    print(f"\n합계: 이슈 {len(sts)}건, 턴 {tot_t}, 비용 ${tot_c:.2f}"
          f"{' (환산)' if ctx.c('budget.plan') != 'api' else ''}, 실행당 사람 개입 {interventions / len(sts):.1f}회")


# -------------------------------------------------------------------- retro

def cmd_retro(args):
    ctx = Ctx()
    out_dir = os.path.join(ctx.runs_dir, "_retro")
    os.makedirs(out_dir, exist_ok=True)
    parts = []
    stops = {}
    for st in all_statuses(ctx):
        for s in st.get("stops", []):
            stops[s["needs_human"]] = stops.get(s["needs_human"], 0) + 1
        r = read(os.path.join(ctx.runs_dir, st["issue"], "retro.md"))
        if r.strip():
            parts.append(f"## {st['issue']} — {st.get('title', '')}\n\n{r.strip()}\n")
    head = ["# Retro summary", "", f"Generated {now_iso()}", "", "## Stop reasons", ""]
    head += [f"- {k}: {v}" for k, v in sorted(stops.items(), key=lambda x: -x[1])] or ["- none"]
    path = os.path.join(out_dir, "summary.md")
    write_atomic(path, "\n".join(head) + "\n\n" + "\n".join(parts))
    print(path)


# -------------------------------------------------------------------- board

def cmd_board(args):
    ctx = Ctx()
    port = int(args.port or ctx.c("dashboard.port", 7420))
    html_path = os.path.join(ctx.h, "dashboard", "index.html")
    safe_name = re.compile(r"^[A-Za-z0-9._-]+$")

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            parts = [p for p in u.path.split("/") if p]
            if not parts:
                return self.send(200, read(html_path), "text/html; charset=utf-8")
            if parts == ["api", "status"]:
                items = []
                for st in all_statuses(ctx):
                    st["bucket"] = bucket(st)
                    rd = os.path.join(ctx.runs_dir, st["issue"])
                    st["files"] = sorted(f for f in os.listdir(rd) if f.endswith((".md", ".log"))) \
                        if os.path.isdir(rd) else []
                    items.append(st)
                meta = {"repo": os.path.basename(ctx.root), "plan": ctx.c("budget.plan"),
                        "stale_minutes": ctx.c("dashboard.stale_minutes", 20), "now": now_iso()}
                return self.send(200, json.dumps({"meta": meta, "issues": items}, ensure_ascii=False),
                                 "application/json; charset=utf-8")
            if len(parts) == 4 and parts[:2] == ["api", "runs"] and all(safe_name.match(p) for p in parts[2:]):
                p = os.path.join(ctx.runs_dir, parts[2], parts[3])
                if os.path.isfile(p) and parts[3].endswith((".md", ".log")):
                    return self.send(200, read(p), "text/plain; charset=utf-8")
            return self.send(404, "not found", "text/plain")

        def do_POST(self):
            self.send(405, "read-only dashboard (phase 1)", "text/plain")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"dashboard: http://127.0.0.1:{port}  (read-only, Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


# --------------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="harness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("issue")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("worker")
    p.add_argument("issue")
    p.add_argument("--worktree")
    p.set_defaults(fn=cmd_worker)
    p = sub.add_parser("review")
    p.add_argument("issue")
    p.add_argument("--worktree")
    p.set_defaults(fn=cmd_review)
    p = sub.add_parser("status")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("retro")
    p.set_defaults(fn=cmd_retro)
    p = sub.add_parser("board")
    p.add_argument("--port")
    p.set_defaults(fn=cmd_board)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
