"""Offline tests for init.py.

Every test starts a local HTTP server that exposes temporary git repositories
through git's dumb HTTP transport, so no external network is required. The
fixtures deliberately do not support shallow fetches, which also exercises
init.py's full-fetch fallback.

Run with:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import dataclasses
import functools
import http.server
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import init as init_module  # noqa: E402


@dataclass(frozen=True)
class Fixture:
    repo: Path
    sha: str
    url: str


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


def make_temp_dir(prefix: str) -> Path:
    """Create a temp directory without tempfile.mkdtemp's restrictive ACL."""
    path = Path(tempfile.gettempdir()) / f"{prefix}-{uuid.uuid4().hex}"
    path.mkdir()
    return path


def rmtree(path: Path) -> None:
    """Remove a tree, clearing read-only bits that git sets on object files."""

    def handle(func, target, _exc_info):  # type: ignore[no-untyped-def]
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)
        except OSError:
            pass

    if path.exists():
        shutil.rmtree(path, onerror=handle)


def git(cwd: Path, *args: str) -> str:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed:\n{proc.stderr or proc.stdout}")
    return proc.stdout.strip()


def make_fixture(parent: Path, name: str, url_base: str, *, with_agents: bool = True) -> Fixture:
    repo = parent / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "project-initial tests")
    git(repo, "config", "user.email", "tests@example.invalid")

    if with_agents:
        (repo / "AGENTS.md").write_text(f"contract for {name}\n", encoding="utf-8", newline="\n")
    else:
        (repo / "README.md").write_text(f"no contract for {name}\n", encoding="utf-8", newline="\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "update-server-info")
    sha = git(repo, "rev-parse", "HEAD")
    return Fixture(repo=repo, sha=sha, url=f"{url_base}/{name}/.git")


def add_commit(fixture: Fixture, filename: str, text: str) -> str:
    """Add a commit and keep the previously locked commit advertised by a tag."""
    repo = fixture.repo
    (repo / filename).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", filename)
    git(repo, "commit", "-q", "-m", f"add {filename}")
    new_sha = git(repo, "rev-parse", "HEAD")
    # Dumb HTTP only serves advertised objects; the tag keeps the old pinned
    # commit reachable for the tests that need to fetch a non-tip commit.
    git(repo, "tag", f"keep-{fixture.sha[:12]}", fixture.sha)
    git(repo, "update-server-info")
    return new_sha


def build_config(fixtures: dict[str, Fixture], *, budget: int = 2500) -> dict:
    triad = {}
    for key, fixture in fixtures.items():
        triad[key] = {
            "repo": fixture.url,
            "ref": "main",
            "commit": fixture.sha,
            "mount": f".ai-triad/{fixture.repo.name}",
            "route": f"route for {key}",
        }
    return {
        "version": 1,
        "budget_tokens": budget,
        "chars_per_token": 4,
        "triad": triad,
    }


class InitTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.base = make_temp_dir("project-initial-test")
        self.addCleanup(rmtree, self.base)
        self.fixtures_dir = self.base / "fixtures"
        self.fixtures_dir.mkdir()

        handler = functools.partial(_QuietHandler, directory=str(self.fixtures_dir))
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

        self.url_base = f"http://127.0.0.1:{self.server.server_address[1]}"

    # -- helpers ---------------------------------------------------------

    def make_fixtures(self, *, with_agents: bool = True) -> dict[str, Fixture]:
        return {
            "governance": make_fixture(self.fixtures_dir, "gov-repo", self.url_base, with_agents=with_agents),
            "manager": make_fixture(self.fixtures_dir, "mgr-repo", self.url_base, with_agents=with_agents),
            "coding": make_fixture(self.fixtures_dir, "code-repo", self.url_base, with_agents=with_agents),
        }

    def make_workspace(self, fixtures: dict[str, Fixture], *, budget: int = 2500) -> Path:
        workspace = self.base / f"workspace-{uuid.uuid4().hex[:8]}"
        workspace.mkdir()
        shutil.copy2(REPO_ROOT / "init.py", workspace / "init.py")
        shutil.copy2(REPO_ROOT / "AGENTS.md", workspace / "AGENTS.md")
        (workspace / "config").mkdir()
        self.write_config(workspace, fixtures, budget=budget)
        return workspace

    def write_config(self, workspace: Path, fixtures: dict[str, Fixture], *, budget: int = 2500) -> None:
        (workspace / "config" / "triad.json").write_text(
            json.dumps(build_config(fixtures, budget=budget), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

    def run_init(self, workspace: Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(key, None)
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["no_proxy"] = "127.0.0.1,localhost"
        env["GIT_TERMINAL_PROMPT"] = "0"
        return subprocess.run(
            [sys.executable, str(workspace / "init.py"), *args],
            cwd=str(workspace),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    @staticmethod
    def mount(workspace: Path, repo: Path) -> Path:
        return workspace / ".ai-triad" / repo.name

    # -- tests -----------------------------------------------------------

    def test_first_run_clones_locked_commits_and_refreshes_routing(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)

        result = self.run_init(workspace)

        self.assertEqual(result.returncode, 0, result.stderr)
        for fixture in fixtures.values():
            self.assertEqual(git(self.mount(workspace, fixture.repo), "rev-parse", "HEAD"), fixture.sha)

        agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
        for fixture in fixtures.values():
            self.assertIn(f"@ `{fixture.sha[:7]}`", agents)
        for key in fixtures:
            self.assertIn(f"route for {key}", agents)
        self.assertIn("within budget", result.stdout)
        self.assertIn("Startup prompt", result.stdout)

    def test_second_run_is_idempotent_and_reuses_mounts(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        self.assertEqual(self.run_init(workspace).returncode, 0)
        agents_before = (workspace / "AGENTS.md").read_text(encoding="utf-8")

        result = self.run_init(workspace)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("[reused]"), 3)
        self.assertNotIn("[clone]", result.stdout)
        self.assertNotIn("[refresh]", result.stdout)
        self.assertIn("routing block up to date", result.stdout)
        self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), agents_before)

    def test_pinned_commit_is_fetched_even_when_no_longer_tip(self) -> None:
        fixtures = self.make_fixtures()
        gov = fixtures["governance"]
        new_sha = add_commit(gov, "NOTES.md", "moved on\n")
        self.assertNotEqual(gov.sha, new_sha)

        workspace = self.make_workspace(fixtures)
        result = self.run_init(workspace)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(git(self.mount(workspace, gov.repo), "rev-parse", "HEAD"), gov.sha)

    def test_lock_drift_fails_without_refresh_then_refresh_updates(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        self.assertEqual(self.run_init(workspace).returncode, 0)

        gov = fixtures["governance"]
        old_sha = gov.sha
        new_sha = add_commit(gov, "NOTES.md", "new governance rules\n")
        fixtures["governance"] = dataclasses.replace(gov, sha=new_sha)
        self.write_config(workspace, fixtures)
        agents_before = (workspace / "AGENTS.md").read_text(encoding="utf-8")

        result = self.run_init(workspace)

        self.assertEqual(result.returncode, 1)
        self.assertIn("--refresh", result.stderr)
        self.assertIn(old_sha[:7], result.stderr)
        self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), agents_before)

        refreshed = self.run_init(workspace, "--refresh")

        self.assertEqual(refreshed.returncode, 0, refreshed.stderr)
        self.assertEqual(git(self.mount(workspace, gov.repo), "rev-parse", "HEAD"), new_sha)
        agents = (workspace / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(f"@ `{new_sha[:7]}`", agents)

    def test_missing_entry_contract_is_fail_closed(self) -> None:
        fixtures = self.make_fixtures(with_agents=False)
        workspace = self.make_workspace(fixtures)
        agents_before = (workspace / "AGENTS.md").read_text(encoding="utf-8")

        result = self.run_init(workspace)

        self.assertEqual(result.returncode, 1)
        self.assertIn("fail-closed", result.stderr)
        self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), agents_before)

    def test_check_mode_does_not_clone_or_write(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        agents_before = (workspace / "AGENTS.md").read_text(encoding="utf-8")

        result = self.run_init(workspace, "--check")

        self.assertEqual(result.returncode, 1)
        self.assertIn("missing mount", result.stderr)
        self.assertFalse((workspace / ".ai-triad").exists())
        self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), agents_before)

    def test_check_mode_passes_after_init_and_detects_stale_routing(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        self.assertEqual(self.run_init(workspace).returncode, 0)

        ok = self.run_init(workspace, "--check")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("routing block up to date", ok.stdout)

        # Simulate a hand edit inside the generated block.
        agents_path = workspace / "AGENTS.md"
        edited = agents_path.read_text(encoding="utf-8").replace("route for manager", "hand edited")
        agents_path.write_text(edited, encoding="utf-8", newline="\n")

        stale = self.run_init(workspace, "--check")
        self.assertEqual(stale.returncode, 1)
        self.assertIn("out of date", stale.stderr)

        repaired = self.run_init(workspace)
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertIn("route for manager", agents_path.read_text(encoding="utf-8"))

    def test_budget_overflow_is_a_warning_not_a_failure(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures, budget=1)

        result = self.run_init(workspace)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[warn]", result.stdout)
        self.assertIn("over budget", result.stdout)

        check = self.run_init(workspace, "--check")
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("[warn]", check.stdout)

    def test_check_updates_reports_all_current_without_writing(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        agents_before = (workspace / "AGENTS.md").read_text(encoding="utf-8")

        result = self.run_init(workspace, "--check-updates")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("(up to date)"), 3)
        self.assertNotIn("(update available)", result.stdout)
        self.assertIn("no pinned updates available", result.stdout)
        self.assertFalse((workspace / ".ai-triad").exists())
        self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), agents_before)

    def test_check_updates_reports_available_update_without_writing(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        gov = fixtures["governance"]
        new_sha = add_commit(gov, "NOTES.md", "newer governance\n")
        agents_before = (workspace / "AGENTS.md").read_text(encoding="utf-8")

        result = self.run_init(workspace, "--check-updates")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("update available", result.stdout)
        self.assertIn(new_sha[:7], result.stdout)
        self.assertIn(gov.sha[:7], result.stdout)
        self.assertIn("1 update(s) available", result.stdout)
        self.assertFalse((workspace / ".ai-triad").exists())
        self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), agents_before)

    def test_invalid_mount_is_rejected(self) -> None:
        fixtures = self.make_fixtures()
        workspace = self.make_workspace(fixtures)
        config_path = workspace / "config" / "triad.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["triad"]["governance"]["mount"] = "../outside"
        config_path.write_text(json.dumps(config), encoding="utf-8", newline="\n")

        result = self.run_init(workspace, "--check")

        self.assertEqual(result.returncode, 1)
        self.assertIn("mount", result.stderr)

    def test_routing_block_requires_exactly_one_marker_pair(self) -> None:
        block = init_module.render_routing_block([])
        self.assertEqual(block.count(init_module.ROUTING_START), 1)
        self.assertEqual(block.count(init_module.ROUTING_END), 1)

        good = f"before\n{init_module.ROUTING_START}\nold\n{init_module.ROUTING_END}\nafter\n"
        updated = init_module.apply_routing_block(good, block)
        self.assertTrue(updated.startswith("before\n"))
        self.assertTrue(updated.endswith("\nafter\n"))
        self.assertIn(block, updated)

        with self.assertRaises(init_module.InitError):
            init_module.apply_routing_block("no markers here", block)
        with self.assertRaises(init_module.InitError):
            init_module.apply_routing_block(good + good, block)


if __name__ == "__main__":
    unittest.main()
