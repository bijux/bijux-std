"""Protect checkout identity, consumer work and the complete generated commit."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath
import stat
import subprocess


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(["git", "-C", str(root), *arguments], check=True,
                          capture_output=True, text=True).stdout.strip()


def admit_index_visibility(root: Path) -> None:
    """Refuse hidden or partial index views without refreshing or changing flags."""
    defaults = {
        "core.ignorestat": False, "core.sparseCheckout": False,
        "core.sparseCheckoutCone": False, "index.sparse": False,
        "core.splitIndex": False, "core.untrackedCache": False, "core.trustctime": True,
    }
    for name, expected in defaults.items():
        default = "true" if expected else "false"
        if git(root, "config", "--bool", f"--default={default}", "--get", name) != default:
            raise ValueError(f"index visibility requires ordinary checkout configuration: {name}")
    if git(root, "config", "--default=default", "--get", "core.checkStat").lower() != "default":
        raise ValueError("index visibility requires ordinary stat checks: core.checkStat")
    monitor = git(root, "config", "--default=", "--get", "core.fsmonitor").lower()
    if monitor not in {"", "false", "no", "off", "0"}:
        raise ValueError("index visibility refuses a configured filesystem monitor: core.fsmonitor")
    if git(root, "rev-parse", "--shared-index-path"):
        raise ValueError("index visibility refuses a shared split index")
    # -v exposes assume-unchanged and -f exposes fsmonitor-valid. --sparse
    # retains sparse-directory entries so inspection never expands the index.
    for option in ("-v", "-f"):
        for record in git(root, "ls-files", "--sparse", option, "-z").split("\0"):
            if record and not record.startswith("H "):
                raise ValueError("index flags must expose every tracked path before synchronization")


def admit_checkout(root: Path, repository: str, *, branch: str | None = None) -> dict:
    root = root.resolve()
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError(f"target must be an exact repository root: {repository}")
    origin = git(root, "remote", "get-url", "origin").removesuffix(".git")
    allowed = {f"https://github.com/bijux/{repository}", f"git@github.com:bijux/{repository}",
               f"https://gitlab.com/bijux-oss/{repository}", f"git@gitlab.com:bijux-oss/{repository}",
               f"https://gitlab.com/bijux/{repository}", f"git@gitlab.com:bijux/{repository}"}
    if origin not in allowed:
        raise ValueError(f"target origin does not identify {repository}: {origin}")
    if git(root, "config", "--bool", "--default=true", "--get", "core.filemode") != "true":
        raise ValueError(f"checkout must track executable modes during synchronization: {repository}")
    current = git(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if branch is not None and current != branch:
        raise ValueError(f"target branch must be {branch}: {repository} is on {current}")
    admit_index_visibility(root)
    if git(root, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError(f"preserve staged, unstaged and untracked target work before synchronization: {repository}")
    common = Path(git(root, "rev-parse", "--git-common-dir"))
    if not common.is_absolute():
        common = root / common
    return dict(root=root, common=common.resolve(), branch=current, head=git(root, "rev-parse", "HEAD"))


def admit_paths(root: Path, paths: set[str]) -> None:
    """Reject aliases and special files, including ignored inputs at owned paths."""
    root = root.resolve()
    for relative in sorted(paths):
        parts = PurePosixPath(relative)
        if parts.is_absolute() or not parts.parts or any(p in {".", ".."} for p in parts.parts):
            raise ValueError(f"managed path must be bounded: {relative}")
        current = root
        for index, part in enumerate(parts.parts):
            current /= part
            if not os.path.lexists(current):
                continue
            mode = current.lstat()
            if stat.S_ISLNK(mode.st_mode) or not (stat.S_ISDIR(mode.st_mode) or stat.S_ISREG(mode.st_mode)):
                raise ValueError(f"managed paths require regular files and directories: {relative}")
            if stat.S_ISREG(mode.st_mode) and (mode.st_nlink != 1 or index != len(parts.parts) - 1):
                raise ValueError(f"managed path aliases or file ancestors are unsupported: {relative}")
            if index == len(parts.parts) - 1 and stat.S_ISDIR(mode.st_mode):
                raise ValueError(f"managed file destination is a directory: {relative}")
    # Source-only fixture generation can use a fresh directory. Existing Git
    # destinations must preserve every local preimage, including ignored files.
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                            capture_output=True, text=True)
    if result.returncode == 0 and Path(result.stdout.strip()).resolve() == root:
        admit_index_visibility(root)
        selected = sorted(paths)
        for record in git(root, "ls-files", "--stage", "-z", "--", *selected).split("\0"):
            if not record:
                continue
            metadata, relative = record.split("\t", 1)
            mode, _, stage = metadata.split()
            path = root / relative
            if mode not in {"100644", "100755"} or stage != "0":
                raise ValueError(f"managed Git entries require unambiguous regular-file modes: {relative}")
            if path.is_file() and bool(path.stat().st_mode & 0o111) != (mode == "100755"):
                raise ValueError(f"preserve local managed executable changes before synchronization: {relative}")
        for arguments in (("diff", "--name-only", "--"),
                          ("diff", "--cached", "--name-only", "--"),
                          ("ls-files", "--others", "--")):
            if git(root, *arguments, *selected):
                raise ValueError("preserve local managed changes before synchronization")


def refuse_legacy_trees(root: Path, repository: str) -> None:
    if repository == "bijux-std":
        return
    for name in ("bijux-docs", "bijux-makes-py", "bijux-checks", "bijux-gh"):
        path = root / "shared" / name
        if os.path.lexists(path):
            raise ValueError(f"preserve potentially mixed-ownership legacy tree before synchronization: shared/{name}")


def commit_paths(root: Path, owned: set[str], message: str) -> bool:
    """Stage a finite reviewed set and compare the entire index and resulting tree."""
    admit_index_visibility(root)
    if git(root, "diff", "--cached", "--name-only"):
        raise ValueError("preserve the pre-existing index before generated staging")
    changed = set(git(root, "diff", "--name-only", "-z", "HEAD").split("\0")) - {""}
    changed.update(set(git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")) - {""})
    if not changed:
        return False
    if not changed <= owned:
        raise ValueError(f"generated change escaped the reviewed owned path set: {sorted(changed - owned)}")
    parent = git(root, "rev-parse", "HEAD")
    git(root, "--literal-pathspecs", "add", "--all", "--", *sorted(changed))
    staged = set(git(root, "diff", "--cached", "--name-only", "-z", parent).split("\0")) - {""}
    if staged != changed or git(root, "diff", "--name-only"):
        raise ValueError("complete generated index differs from reviewed changes")
    tree = git(root, "write-tree")
    git(root, "commit", "-m", message)
    if git(root, "rev-parse", "HEAD^{tree}") != tree or git(root, "rev-parse", "HEAD^") != parent:
        raise ValueError("resulting generated commit differs from the complete reviewed tree or parent")
    committed = set(git(root, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "HEAD").split("\0")) - {""}
    if committed != changed:
        raise ValueError("complete generated commit diff differs from reviewed owned paths")
    return True
