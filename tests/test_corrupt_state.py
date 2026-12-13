"""Corrupt or hostile ``.minigit`` state must exit with ``fatal:`` and 128, not a traceback.

Every case here crashed with a raw Python exception before the parse boundaries
learned to raise MinigitError.
"""

import zlib

import pytest

from minigit.errors import MinigitError
from minigit.index import HEADER, INDEX_FILE, Index
from minigit.objects import Signature, parse_tree, read_commit, read_object, write_object
from minigit.refs import read_ref


def test_symbolic_ref_loop_is_an_error(repo):
    (repo.gitdir / "refs/heads").mkdir(parents=True, exist_ok=True)
    (repo.gitdir / "refs/heads/main").write_text("ref: refs/heads/main\n")
    with pytest.raises(MinigitError, match="symbolic ref chain"):
        read_ref(repo, "refs/heads/main")


def test_symbolic_ref_mutual_loop_is_an_error(repo):
    heads = repo.gitdir / "refs/heads"
    heads.mkdir(parents=True, exist_ok=True)
    (heads / "a").write_text("ref: refs/heads/b\n")
    (heads / "b").write_text("ref: refs/heads/a\n")
    with pytest.raises(MinigitError, match="symbolic ref chain"):
        read_ref(repo, "refs/heads/a")


def test_index_with_non_hex_sha_is_an_error(repo):
    (repo.gitdir / INDEX_FILE).write_text(f"{HEADER}\n100644 zzzz-not-a-sha hello.txt\n")
    with pytest.raises(MinigitError, match="does not hold a 40-character blob sha"):
        Index.load(repo)


def test_index_with_short_sha_is_an_error(repo):
    (repo.gitdir / INDEX_FILE).write_text(f"{HEADER}\n100644 abc hello.txt\n")
    with pytest.raises(MinigitError, match="does not hold a 40-character blob sha"):
        Index.load(repo)


def test_corrupt_tree_object_is_an_error(repo):
    sha = write_object(repo, b"garbage without the entry framing", "tree")
    with pytest.raises(MinigitError, match="corrupt"):
        parse_tree(read_object(repo, sha)[1])


def test_truncated_tree_entry_is_an_error():
    with pytest.raises(MinigitError, match="corrupt"):
        parse_tree(b"100644 ab")


def test_object_that_is_not_zlib_is_an_error(repo):
    sha = "ab" + "c" * 38
    path = repo.gitdir / "objects" / "ab" / ("c" * 38)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"definitely not zlib")
    with pytest.raises(MinigitError, match="corrupt"):
        read_object(repo, sha)


def test_object_with_bad_header_is_an_error(repo):
    sha = write_object(repo, b"x", "blob")
    path = repo.gitdir / "objects" / sha[:2] / sha[2:]
    path.write_bytes(zlib.compress(b"blob nonumber here\0x"))
    with pytest.raises(MinigitError, match="corrupt"):
        read_object(repo, sha)


def test_commit_with_binary_garbage_is_an_error(repo):
    sha = write_object(repo, b"tree \x80\x81\x82\n\nmessage", "commit")
    with pytest.raises(MinigitError, match="not valid UTF-8"):
        read_commit(repo, sha)


def test_signature_with_impossible_timezone_is_an_error():
    with pytest.raises(MinigitError, match="time zone offset"):
        Signature.parse("Ada <ada@example.com> 1700000000 +9999")


def test_log_survives_commit_with_huge_timestamp(repo, run, write, monkeypatch):
    monkeypatch.setenv("MINIGIT_AUTHOR_DATE", f"{2**70} +0530")
    write("a.txt", "a\n")
    run("add", "a.txt")
    result = run("commit", "-m", "first")
    assert result.code == 0
    result = run("log")
    assert result.code == 128
    assert "cannot be shown" in result.err
