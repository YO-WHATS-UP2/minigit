"""minigit fsck: verify the connectivity and validity of objects in the database."""

from __future__ import annotations

import re
import sys
import zlib
from typing import TYPE_CHECKING

from minigit.errors import MinigitError
from minigit.objects import OBJECT_TYPES, Commit, hash_object, parse_tree
from minigit.refs import iter_refs

if TYPE_CHECKING:
    from minigit.repo import Repository

NAME = "fsck"
HELP = "Verify the connectivity and validity of objects in the database"

_TWO_HEX_RE = re.compile(r"[0-9a-f]{2}")
_THIRTY_EIGHT_HEX_RE = re.compile(r"[0-9a-f]{38}")


def configure(parser) -> None:
    pass


def _load_objects(repo: Repository, errors: list[str]) -> tuple[int, dict[str, tuple[str, bytes]]]:
    """Read and hash-verify every loose object under ``.minigit/objects``."""
    objects_dir = repo.gitdir / "objects"
    if not objects_dir.is_dir():
        return 0, {}

    checked = 0
    objects: dict[str, tuple[str, bytes]] = {}
    for bucket in sorted(objects_dir.iterdir()):
        if not bucket.is_dir() or not _TWO_HEX_RE.fullmatch(bucket.name):
            continue
        for obj_file in sorted(bucket.iterdir()):
            if not obj_file.is_file() or not _THIRTY_EIGHT_HEX_RE.fullmatch(obj_file.name):
                continue
            sha = bucket.name + obj_file.name
            checked += 1
            try:
                raw = zlib.decompress(obj_file.read_bytes())
            except zlib.error:
                errors.append(f"error: object {sha}: corrupt zlib data")
                continue

            header, sep, content = raw.partition(b"\0")
            if not sep:
                errors.append(f"error: object {sha}: missing header")
                continue

            try:
                obj_type, size_str = header.decode().split(" ", 1)
                expected_size = int(size_str)
            except (UnicodeDecodeError, ValueError):
                errors.append(f"error: object {sha}: malformed header")
                continue

            if obj_type not in OBJECT_TYPES:
                errors.append(f"error: object {sha}: invalid object type {obj_type!r}")
                continue
            if expected_size != len(content):
                errors.append(f"error: object {sha}: size mismatch")
                continue
            if hash_object(content, obj_type) != sha:
                errors.append(f"error: object {sha}: hash mismatch")
                continue

            objects[sha] = (obj_type, content)

    return checked, objects


def _check_connectivity(objects: dict[str, tuple[str, bytes]], errors: list[str]) -> None:
    """Verify that every tree entry, commit tree, and commit parent exists with the right type."""
    for sha, (obj_type, content) in sorted(objects.items()):
        if obj_type == "tree":
            try:
                entries = parse_tree(content)
            except (UnicodeDecodeError, ValueError):
                errors.append(f"error: tree {sha}: malformed tree")
                continue
            for entry in entries:
                expected = "tree" if entry.is_tree else "blob"
                target = objects.get(entry.sha)
                if target is None:
                    errors.append(f"error: tree {sha}: points to missing {expected} {entry.sha}")
                elif target[0] != expected:
                    errors.append(
                        f"error: tree {sha}: entry '{entry.name}' has type {target[0]}, "
                        f"expected {expected}"
                    )
        elif obj_type == "commit":
            try:
                commit = Commit.parse(content)
            except (MinigitError, UnicodeDecodeError):
                errors.append(f"error: commit {sha}: malformed commit")
                continue
            tree_obj = objects.get(commit.tree)
            if tree_obj is None:
                errors.append(f"error: commit {sha}: points to missing tree {commit.tree}")
            elif tree_obj[0] != "tree":
                errors.append(
                    f"error: commit {sha}: tree {commit.tree} is a {tree_obj[0]}, not a tree"
                )
            for parent in commit.parents:
                parent_obj = objects.get(parent)
                if parent_obj is None:
                    errors.append(f"error: commit {sha}: points to missing parent {parent}")
                elif parent_obj[0] != "commit":
                    errors.append(
                        f"error: commit {sha}: parent {parent} is a {parent_obj[0]}, not a commit"
                    )


def _check_refs(repo: Repository, objects: dict[str, tuple[str, bytes]], errors: list[str]) -> None:
    """Verify that every branch, tag, and detached HEAD points to an existing object."""
    for prefix, require_commit in (("refs/heads", True), ("refs/tags", False)):
        for name, target_sha in iter_refs(repo, prefix).items():
            target = objects.get(target_sha)
            if target is None:
                errors.append(f"error: ref {prefix}/{name}: points to missing object {target_sha}")
            elif require_commit and target[0] != "commit":
                errors.append(f"error: ref {prefix}/{name}: points to {target[0]}, expected commit")

    head_file = repo.gitdir / "HEAD"
    if head_file.is_file():
        head_content = head_file.read_text().strip()
        if not head_content.startswith("ref: "):
            target = objects.get(head_content)
            if target is None:
                errors.append(f"error: HEAD: points to missing object {head_content}")
            elif target[0] != "commit":
                errors.append(f"error: HEAD: points to {target[0]}, expected commit")


def run(args, repo: Repository) -> int:
    errors: list[str] = []
    checked, objects = _load_objects(repo, errors)
    _check_connectivity(objects, errors)
    _check_refs(repo, objects, errors)

    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1

    print(f"checked {checked} objects, no problems found")
    return 0
