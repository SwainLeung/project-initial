#!/usr/bin/env python3
"""project-initial: thin routing layer bootstrap.

One run does three things:

1. Fetch the pinned triad repositories into ``.ai-triad/`` (shallow clone).
2. Verify that every triad exposes its entry contract (``AGENTS.md``); a
   missing contract aborts before anything is generated (fail-closed).
3. Refresh the generated routing block in ``AGENTS.md`` and report the
   estimated token cost of the startup chain.

Only the Python standard library and a ``git`` executable are required.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_REL = "config/triad.json"
CONFIG_PATH = ROOT / CONFIG_REL
AGENTS_REL = "AGENTS.md"
AGENTS_PATH = ROOT / AGENTS_REL
TRIAD_DIR = ".ai-triad"
ROUTING_START = "<!-- project-initial:routing:start -->"
ROUTING_END = "<!-- project-initial:routing:end -->"
REQUIRED_TRIAD = ("governance", "manager", "coding")
COMMIT_RE = re.compile(r"^[0-9a-fA-F]{40}$")
DEFAULT_BUDGET_TOKENS = 2500
DEFAULT_CHARS_PER_TOKEN = 4

# Passed to git via -c. The token itself lives in the environment, never in
# argv or in .git/config.
CREDENTIAL_HELPER = (
    '!f() { echo username=x-access-token; '
    'echo "password=$PROJECT_INITIAL_GITHUB_TOKEN"; }; f'
)

STARTUP_PROMPT = (
    "Read AGENTS.md and follow its startup path. Load only the entry that "
    "matches this task; do not preload files it does not route to."
)


class InitError(Exception):
    """A deterministic, user-facing failure."""


@dataclass(frozen=True)
class TriadSource:
    name: str
    repo: str
    ref: str
    commit: str | None
    mount: str  # posix path relative to the repo root, under .ai-triad/
    entry: str  # posix path relative to the mount, default AGENTS.md
    route: str

    @property
    def lock(self) -> str:
        """Short lock label shown in the routing table."""
        return self.commit[:7] if self.commit else self.ref

    @property
    def entry_path(self) -> str:
        return f"{self.mount}/{self.entry}"


# --------------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------------


def _relative_path(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InitError(f"{where} must be a non-empty relative path")
    raw = value.strip().replace("\\", "/")
    parsed = Path(raw)
    if parsed.is_absolute() or parsed.drive or raw.startswith("/") or ".." in parsed.parts:
        raise InitError(f"{where} must be a relative path without '..': {value!r}")
    return parsed.as_posix()


def _text_field(value: object, where: str, *, forbid_leading_dash: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InitError(f"{where} must be a non-empty string")
    cleaned = value.strip()
    if any(ch in cleaned for ch in "\r\n\t\x00"):
        raise InitError(f"{where} must be a single line")
    if forbid_leading_dash and cleaned.startswith("-"):
        raise InitError(f"{where} must not start with '-': {cleaned!r}")
    return cleaned


def _parse_source(name: str, obj: object) -> TriadSource:
    where = f"triad.{name}"
    if not isinstance(obj, dict):
        raise InitError(f"{where} must be an object")

    repo = _text_field(obj.get("repo"), f"{where}.repo", forbid_leading_dash=True)
    ref = _text_field(obj.get("ref"), f"{where}.ref", forbid_leading_dash=True)

    commit = obj.get("commit")
    if commit is None:
        commit = None
    elif isinstance(commit, str) and COMMIT_RE.match(commit.strip()):
        commit = commit.strip().lower()
    else:
        raise InitError(f"{where}.commit must be null or a full 40-character hex commit SHA")

    mount = _relative_path(obj.get("mount"), f"{where}.mount")
    if not mount.startswith(TRIAD_DIR + "/"):
        raise InitError(f"{where}.mount must live under {TRIAD_DIR}/: {mount!r}")
    if mount == TRIAD_DIR + "/" or Path(mount).name in ("", ".", ".."):
        raise InitError(f"{where}.mount is not a usable directory: {mount!r}")

    entry = _relative_path(obj.get("entry", "AGENTS.md"), f"{where}.entry")
    route = _text_field(obj.get("route", name), f"{where}.route")

    return TriadSource(
        name=name, repo=repo, ref=ref, commit=commit, mount=mount, entry=entry, route=route
    )


def load_config() -> tuple[list[TriadSource], int, int | float]:
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InitError(f"missing config: {CONFIG_REL}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise InitError(f"{CONFIG_REL} is not valid UTF-8 JSON: {exc}") from None

    if not isinstance(raw, dict):
        raise InitError(f"{CONFIG_REL} must contain a JSON object")

    triad = raw.get("triad")
    if not isinstance(triad, dict):
        raise InitError(f"{CONFIG_REL} must contain a 'triad' object")
    missing = [name for name in REQUIRED_TRIAD if name not in triad]
    if missing:
        raise InitError(f"{CONFIG_REL} is missing triad entries: {', '.join(missing)}")

    ordered = list(REQUIRED_TRIAD) + [name for name in triad if name not in REQUIRED_TRIAD]
    specs = [_parse_source(name, triad[name]) for name in ordered]

    # Mounts must be distinct and must not nest inside each other.
    mounts = sorted(spec.mount for spec in specs)
    for i, mount in enumerate(mounts):
        for other in mounts[i + 1 :]:
            if other == mount or other.startswith(mount + "/"):
                raise InitError(f"triad mounts overlap: {mount!r} and {other!r}")

    budget = raw.get("budget_tokens", DEFAULT_BUDGET_TOKENS)
    if isinstance(budget, bool) or not isinstance(budget, int) or budget <= 0:
        raise InitError(f"{CONFIG_REL} 'budget_tokens' must be a positive integer")

    chars_per_token = raw.get("chars_per_token", DEFAULT_CHARS_PER_TOKEN)
    if (
        isinstance(chars_per_token, bool)
        or not isinstance(chars_per_token, (int, float))
        or chars_per_token <= 0
    ):
        raise InitError(f"{CONFIG_REL} 'chars_per_token' must be a positive number")

    return specs, budget, chars_per_token


def load_token() -> str | None:
    """Return GITHUB_TOKEN from the environment or a local .env file.

    The environment wins. The token is optional: public sources clone without
    it, and it is only ever used to answer git credential prompts.
    """
    env_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if env_token:
        return env_token

    env_file = ROOT / ".env"
    if not env_file.is_file():
        return None
    try:
        lines = env_file.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise InitError(f"cannot read .env: {exc}") from None

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() != "GITHUB_TOKEN":
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if value:
            return value
    return None


# --------------------------------------------------------------------------
# Git operations
# --------------------------------------------------------------------------


def _git_env(token: str | None) -> dict[str, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    if token:
        env["PROJECT_INITIAL_GITHUB_TOKEN"] = token
    else:
        env.pop("PROJECT_INITIAL_GITHUB_TOKEN", None)
    return env


def _git(
    args: list[str],
    *,
    env: dict[str, str],
    token: str | None,
    check: bool = True,
    ssl_backend: str | None = None,
) -> subprocess.CompletedProcess[str]:
    command = ["git"]
    if ssl_backend:
        command += ["-c", f"http.sslBackend={ssl_backend}"]
    if token:
        command += ["-c", "credential.helper=", "-c", CREDENTIAL_HELPER]
    else:
        # Public path: never consult interactive credential helpers.
        command += ["-c", "credential.helper="]
    command += args

    try:
        proc = subprocess.run(
            command,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        raise InitError("git executable not found; install Git and ensure it is on PATH") from None

    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 1500:
            detail = detail[:1500] + " ..."
        raise InitError(f"git {' '.join(args)} failed (exit {proc.returncode})\n{detail}")
    return proc


def _head_sha(mount: Path, env: dict[str, str]) -> str | None:
    # Check for .git explicitly: without it, `git -C <dir> rev-parse HEAD`
    # would walk up and report the parent project repository's HEAD.
    if not (mount / ".git").exists():
        return None
    proc = _git(["-C", str(mount), "rev-parse", "HEAD"], env=env, token=None, check=False)
    if proc.returncode != 0:
        return None
    sha = proc.stdout.strip()
    return sha if re.fullmatch(r"[0-9a-fA-F]{40}", sha) else None


def _fetch(tmp: Path, target: str, *, env: dict[str, str], token: str | None) -> None:
    """Fetch ``target`` into a freshly initialised staging repository.

    Two graceful degradations keep the script usable on varied hosts:

    * Git for Windows' schannel backend can fail with SEC_E_NO_CREDENTIALS
      when spawned by a non-interactive host; retry once with OpenSSL.
    * Remotes without shallow support (e.g. dumb HTTP) get a full fetch.
    """
    base = ["-C", str(tmp), "fetch", "-q"]
    ssl_backend: str | None = None
    try:
        try:
            _git(base + ["--depth", "1", "origin", target], env=env, token=token)
            return
        except InitError as exc:
            message = str(exc)
            if "schannel" not in message and "SEC_E_" not in message:
                raise
            print("[note] git schannel failed; retrying fetch with http.sslBackend=openssl")
            ssl_backend = "openssl"
            _git(
                base + ["--depth", "1", "origin", target],
                env=env,
                token=token,
                ssl_backend=ssl_backend,
            )
            return
    except InitError as exc:
        if "shallow" not in str(exc).lower():
            raise
        print("[note] remote does not support shallow fetch; retrying a full fetch")
        _git(base + ["origin", target], env=env, token=token, ssl_backend=ssl_backend)


def _ls_remote(repo: str, ref: str, *, env: dict[str, str], token: str | None) -> str:
    """Resolve the commit ``ref`` currently points at on ``repo`` (read-only)."""
    if ref.startswith("refs/"):
        patterns = [ref, ref + "^{}"]
    else:
        patterns = [f"refs/heads/{ref}", f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}"]
    args = ["ls-remote", repo, *patterns]
    try:
        try:
            proc = _git(args, env=env, token=token)
        except InitError as exc:
            message = str(exc)
            if "schannel" not in message and "SEC_E_" not in message:
                raise
            print("[note] git schannel failed; retrying ls-remote with http.sslBackend=openssl")
            proc = _git(args, env=env, token=token, ssl_backend="openssl")
    except InitError as exc:
        raise InitError(f"cannot query upstream {repo}: {exc}") from None

    tips: dict[str, str] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2:
            tips[parts[1].strip()] = parts[0].strip()

    if ref.startswith("refs/"):
        sha = tips.get(ref + "^{}") or tips.get(ref)
    else:
        sha = (
            tips.get(f"refs/heads/{ref}")
            or tips.get(f"refs/tags/{ref}^{{}}")
            or tips.get(f"refs/tags/{ref}")
        )
    if not sha or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise InitError(f"cannot resolve ref {ref!r} at {repo}")
    return sha.lower()


def check_updates(specs: list[TriadSource], *, env: dict[str, str], token: str | None) -> int:
    """Report whether each pinned source is behind its upstream ref.

    Read-only: nothing is written and no mount is touched. Returns the number
    of pinned sources that have a newer upstream commit.
    """
    print(f"[updates] comparing {CONFIG_REL} locks with upstream refs (read-only)")
    updates = 0
    for spec in specs:
        upstream = _ls_remote(spec.repo, spec.ref, env=env, token=token)
        if spec.commit is None:
            print(
                f"[unpinned] {spec.name:<10} follows {spec.ref} -> {upstream[:7]} "
                "(no commit lock)"
            )
            continue
        if upstream == spec.commit:
            print(
                f"[ok] {spec.name:<10} locked {spec.commit[:7]} == upstream "
                f"{spec.ref} {upstream[:7]} (up to date)"
            )
        else:
            updates += 1
            print(
                f"[update] {spec.name:<10} locked {spec.commit[:7]} != upstream "
                f"{spec.ref} {upstream[:7]} (update available)"
            )

    if updates:
        print(f"[updates] {updates} update(s) available. Nothing was changed.")
        print(
            f"          Review the upstream changes, edit {CONFIG_REL}, "
            "then run `python init.py --refresh`."
        )
    else:
        print("[updates] no pinned updates available; nothing to do.")
    return updates


def _clone_at(mount: Path, spec: TriadSource, *, env: dict[str, str], token: str | None) -> str:
    parent = mount.parent
    parent.mkdir(parents=True, exist_ok=True)
    # Do not use tempfile.mkdtemp here: on Windows it applies a restrictive
    # ACL that can stop git from creating files inside the staging directory.
    tmp = parent / f".{mount.name}.tmp-{os.getpid()}-{secrets.token_hex(4)}"
    tmp.mkdir()
    try:
        _git(["init", "-q", str(tmp)], env=env, token=token)
        _git(["-C", str(tmp), "remote", "add", "origin", spec.repo], env=env, token=token)
        target = spec.commit or spec.ref
        _fetch(tmp, target, env=env, token=token)
        _git(
            ["-C", str(tmp), "checkout", "-q", "--detach", "FETCH_HEAD"],
            env=env,
            token=token,
        )
        sha = _head_sha(tmp, env)
        if sha is None:
            raise InitError(f"{spec.name}: checkout produced no readable HEAD")
        if spec.commit and sha.lower() != spec.commit:
            raise InitError(
                f"{spec.name}: fetched {sha[:7]} but {CONFIG_REL} locks {spec.commit[:7]}"
            )
        if mount.exists():
            if mount.is_dir():
                shutil.rmtree(mount)
            else:
                mount.unlink()
        os.replace(tmp, mount)
        return sha
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def ensure_mount(
    spec: TriadSource,
    *,
    env: dict[str, str],
    token: str | None,
    refresh: bool,
    check_only: bool,
) -> tuple[str, str]:
    mount = ROOT / spec.mount

    if refresh:
        return _clone_at(mount, spec, env=env, token=token), "cloned"

    existing = _head_sha(mount, env) if mount.is_dir() else None
    if existing is not None:
        if spec.commit and existing.lower() != spec.commit:
            raise InitError(
                f"{spec.name}: {spec.mount} is at {existing[:7]}, but {CONFIG_REL} locks "
                f"{spec.commit[:7]}; run `python init.py --refresh` to re-clone it"
            )
        return existing, "reused"

    if check_only:
        raise InitError(f"{spec.name}: missing mount {spec.mount}; run `python init.py` first")

    if mount.exists():
        raise InitError(
            f"{spec.name}: {spec.mount} exists but is not a git checkout; "
            "move it away or run `python init.py --refresh`"
        )

    return _clone_at(mount, spec, env=env, token=token), "cloned"


def verify_entry(spec: TriadSource) -> None:
    mount = ROOT / spec.mount
    entry = mount / spec.entry
    try:
        resolved = entry.resolve(strict=True)
        mount_root = mount.resolve(strict=True)
    except OSError:
        resolved = None
        mount_root = None

    if (
        resolved is None
        or mount_root is None
        or not resolved.is_file()
        or not resolved.is_relative_to(mount_root)
    ):
        raise InitError(
            f"fail-closed: {spec.name}: missing contract entry {spec.entry_path}; "
            "refusing to generate a routing block without it"
        )


# --------------------------------------------------------------------------
# Routing block and startup budget
# --------------------------------------------------------------------------


def render_routing_block(specs: list[TriadSource]) -> str:
    lines = [
        ROUTING_START,
        "<!-- generated by init.py from config/triad.json; edit the config, not this block -->",
        "## Triad entrypoints (load only the one your task needs)",
        "",
    ]
    for spec in specs:
        lines.append(f"- {spec.route} → `{spec.entry_path}` @ `{spec.lock}`")
    lines.append(ROUTING_END)
    return "\n".join(lines)


def apply_routing_block(text: str, block: str) -> str:
    starts = [m.start() for m in re.finditer(re.escape(ROUTING_START), text)]
    ends = [m.end() for m in re.finditer(re.escape(ROUTING_END), text)]
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise InitError(
            f"{AGENTS_REL} must contain exactly one '{ROUTING_START}' ... "
            f"'{ROUTING_END}' marker pair"
        )
    return text[: starts[0]] + block + text[ends[0] :]


def refresh_agents(block: str, *, check_only: bool) -> None:
    if not AGENTS_PATH.is_file():
        raise InitError(f"missing {AGENTS_REL}")
    original = AGENTS_PATH.read_text(encoding="utf-8")
    updated = apply_routing_block(original, block)
    if updated == original:
        print(f"[ok] {AGENTS_REL} routing block up to date")
        return
    if check_only:
        raise InitError(f"{AGENTS_REL} routing block is out of date; run `python init.py`")
    with open(AGENTS_PATH, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(updated)
    print(f"[ok] {AGENTS_REL} routing block refreshed")


def report_budget(specs: list[TriadSource], budget: int, chars_per_token: int | float) -> bool:
    files: list[tuple[str, Path]] = [
        (AGENTS_REL, AGENTS_PATH),
        (CONFIG_REL, CONFIG_PATH),
    ] + [(spec.entry_path, ROOT / spec.mount / spec.entry) for spec in specs]

    rows: list[tuple[str, int]] = []
    total = 0
    for label, path in files:
        size = len(path.read_text(encoding="utf-8"))
        rows.append((label, size))
        total += size

    tokens = math.ceil(total / chars_per_token)
    print(
        f"[budget] startup chain: {total:,} chars ~ {tokens:,} tokens "
        f"(budget {budget:,}; ~{chars_per_token} chars/token)"
    )
    for label, size in rows:
        print(f"         {size:>7,}  {label}")

    if tokens > budget:
        print(
            f"[warn] startup chain is over budget by {tokens - budget:,} tokens. "
            "Keep heavy files out of the startup chain, or justify and raise "
            f"'budget_tokens' in {CONFIG_REL}."
        )
        return False
    print(f"[ok] within budget ({budget - tokens:,} tokens headroom)")
    return True


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="init.py",
        description="Bootstrap the thin project-initial routing layer.",
        epilog=(
            "Typical first run: python init.py. "
            f"Startup prompt: {STARTUP_PROMPT}"
        ),
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--refresh",
        action="store_true",
        help="discard and re-clone the triad mounts at the versions locked in config/triad.json",
    )
    group.add_argument(
        "--check",
        action="store_true",
        help="verify mounts, entry contracts, routing block and budget without cloning or writing",
    )
    group.add_argument(
        "--check-updates",
        action="store_true",
        help="compare pinned commits with upstream refs (read-only, network required, writes nothing)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        specs, budget, chars_per_token = load_config()
        token = None if args.check else load_token()
        env = _git_env(token)

        if args.check_updates:
            print(f"project-initial: checking {len(specs)} triad sources against upstream (read-only)")
            check_updates(specs, env=env, token=token)
            return 0

        print(f"project-initial: {len(specs)} triad sources -> {TRIAD_DIR}/")
        if args.refresh:
            print(f"[refresh] re-cloning {TRIAD_DIR}/ at the versions locked in {CONFIG_REL}")

        for spec in specs:
            if not args.check and (args.refresh or not (ROOT / spec.mount).exists()):
                print(f"[clone] {spec.name}: {spec.repo} @ {spec.commit or spec.ref}")
            sha, status = ensure_mount(
                spec, env=env, token=token, refresh=args.refresh, check_only=args.check
            )
            lock_note = "locked" if spec.commit else f"ref {spec.ref}"
            print(f"[ok] {spec.name:<10} {spec.mount} @ {sha[:7]} ({lock_note}) [{status}]")

        for spec in specs:
            verify_entry(spec)
        print("[ok] entry contracts present: " + ", ".join(spec.entry_path for spec in specs))

        refresh_agents(render_routing_block(specs), check_only=args.check)
        report_budget(specs, budget, chars_per_token)

        print()
        print("Startup prompt for the agent's first context window:")
        print(f"  {STARTUP_PROMPT}")
        return 0
    except InitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
