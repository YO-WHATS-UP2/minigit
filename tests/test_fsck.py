"""Tests for minigit fsck command."""

import zlib

from minigit.objects import (
    Commit,
    Signature,
    object_path,
    read_commit,
    write_object,
)
from minigit.refs import head_commit, set_head, update_ref


def test_fsck_empty_repo(repo, run):
    result = run("fsck")
    assert result.code == 0
    assert result.out == "checked 0 objects, no problems found\n"


def test_fsck_clean_repo(repo, run, write, git):
    write("a.txt", "hello\n")
    write("sub/b.txt", "world\n")
    run("add", "a.txt", "sub/b.txt")
    assert run("commit", "-m", "initial").code == 0
    assert run("tag", "v1.0").code == 0

    result = run("fsck")
    assert result.code == 0
    assert "no problems found" in result.out
    # 2 blobs + 2 trees (root + sub) + 1 commit = 5 objects
    assert result.out == "checked 5 objects, no problems found\n"
    git("fsck")


def test_fsck_detects_corrupted_object_hash(repo, run, write):
    write("a.txt", "hello\n")
    run("add", "a.txt")
    run("commit", "-m", "initial")

    commit_sha = head_commit(repo)
    tree_sha = read_commit(repo, commit_sha).tree
    # Find the blob SHA from the tree
    from minigit.objects import flatten_tree

    blob_sha = flatten_tree(repo, tree_sha)["a.txt"].sha
    # Overwrite the blob file with different content of the exact same length
    corrupted = b"blob 6\0hellx\n"
    object_path(repo, blob_sha).write_bytes(zlib.compress(corrupted))

    result = run("fsck")
    assert result.code == 1
    assert f"error: object {blob_sha}: hash mismatch" in result.err


def test_fsck_detects_corrupt_zlib(repo, run, write):
    write("a.txt", "hello\n")
    run("add", "a.txt")
    run("commit", "-m", "initial")

    commit_sha = head_commit(repo)
    object_path(repo, commit_sha).write_bytes(b"not-valid-zlib")

    result = run("fsck")
    assert result.code == 1
    assert f"error: object {commit_sha}: corrupt zlib data" in result.err


def test_fsck_detects_missing_commit_tree(repo, run, write):
    write("a.txt", "hello\n")
    run("add", "a.txt")
    run("commit", "-m", "initial")

    commit_sha = head_commit(repo)
    tree_sha = read_commit(repo, commit_sha).tree
    object_path(repo, tree_sha).unlink()

    result = run("fsck")
    assert result.code == 1
    assert f"error: commit {commit_sha}: points to missing tree {tree_sha}" in result.err


def test_fsck_detects_missing_commit_parent(repo, run, write):
    write("a.txt", "1\n")
    run("add", "a.txt")
    run("commit", "-m", "first")
    first_sha = head_commit(repo)

    write("a.txt", "2\n")
    run("add", "a.txt")
    run("commit", "-m", "second")
    second_sha = head_commit(repo)

    object_path(repo, first_sha).unlink()

    result = run("fsck")
    assert result.code == 1
    assert f"error: commit {second_sha}: points to missing parent {first_sha}" in result.err


def test_fsck_detects_missing_tree_entry(repo, run, write):
    write("a.txt", "hello\n")
    run("add", "a.txt")
    run("commit", "-m", "initial")

    commit_sha = head_commit(repo)
    tree_sha = read_commit(repo, commit_sha).tree
    from minigit.objects import flatten_tree

    blob_sha = flatten_tree(repo, tree_sha)["a.txt"].sha
    object_path(repo, blob_sha).unlink()

    result = run("fsck")
    assert result.code == 1
    assert f"error: tree {tree_sha}: points to missing blob {blob_sha}" in result.err


def test_fsck_detects_wrong_object_type_in_commit(repo, run, write):
    blob_sha = write_object(repo, b"not a tree\n", "blob")
    sig = Signature("Ada Lovelace", "ada@example.com", 1700000000, "+0530")
    bad_commit = Commit(tree=blob_sha, parents=[], author=sig, committer=sig, message="bad\n")
    bad_sha = write_object(repo, bad_commit.serialize(), "commit")
    update_ref(repo, "refs/heads/main", bad_sha)

    result = run("fsck")
    assert result.code == 1
    assert f"error: commit {bad_sha}: tree {blob_sha} is a blob, not a tree" in result.err


def test_fsck_detects_dangling_branch_tag_and_detached_head(repo, run, write):
    write("a.txt", "hello\n")
    run("add", "a.txt")
    run("commit", "-m", "initial")

    missing_sha = "0" * 40
    update_ref(repo, "refs/heads/broken", missing_sha)
    update_ref(repo, "refs/tags/broken-tag", missing_sha)
    set_head(repo, missing_sha, symbolic=False)

    result = run("fsck")
    assert result.code == 1
    assert f"error: ref refs/heads/broken: points to missing object {missing_sha}" in result.err
    assert f"error: ref refs/tags/broken-tag: points to missing object {missing_sha}" in result.err
    assert f"error: HEAD: points to missing object {missing_sha}" in result.err
