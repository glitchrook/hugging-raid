"""Corners of the entrypoint's pure functions (decisions 3 and 4).

Decision 4: PUID and PGID are ASCII decimal digits, with optional surrounding
whitespace. Anything else is refused with a clear message.
"""

from __future__ import annotations

import os
import signal
import stat
from pathlib import Path

import pytest

from hugging_raid.entrypoint import (
    EntrypointError,
    chown_tree,
    parse_id,
    parse_umask,
    restore_signal_defaults,
)


# Decision 4: an id is ASCII decimal digits, with optional surrounding
# whitespace. Underscores, a sign and digits from other scripts are refused;
# Python's int() would accept every one of them.
@pytest.mark.parametrize(
    "raw",
    [
        "1_000",
        "+5",
        "\u0661\u0660\u0660\u0660",  # Arabic-Indic digits for 1000 (escaped)
        "\uff11\uff10\uff10\uff10",  # full-width digits (escaped)
        "  \u0661\u0660\u0660\u0660  ",
    ],
)
def test_ids_that_are_not_ascii_decimal_digits_are_refused(raw: str) -> None:
    with pytest.raises(EntrypointError, match="PUID"):
        parse_id("PUID", raw, 1000)


@pytest.mark.parametrize("raw", ["1000.0", "1e3", "0x10"])
def test_more_wrong_id_shapes_are_refused(raw: str) -> None:
    with pytest.raises(EntrypointError, match="PUID"):
        parse_id("PUID", raw, 1000)


def test_surrounding_whitespace_is_still_accepted() -> None:
    assert parse_id("PUID", " 1000\t", 1000) == 1000


@pytest.mark.parametrize("raw", ["0o644", "7777", "6.4", "+7", "07 7"])
def test_umasks_in_every_wrong_form_are_refused(raw: str) -> None:
    with pytest.raises(EntrypointError, match="UMASK"):
        parse_umask(raw)


def test_restore_signal_defaults_leaves_other_dispositions_alone() -> None:
    def handler(signum: int, frame: object) -> None:
        del signum, frame

    watched = []
    for name in ("SIGUSR1", "SIGCHLD"):
        number = getattr(signal, name, None)
        if not isinstance(number, signal.Signals):
            continue
        try:
            before = signal.getsignal(number)
            signal.signal(number, handler)
        except (OSError, ValueError):  # a signal this process may not register
            continue
        watched.append((number, before))
    try:
        restore_signal_defaults()
        for number, _ in watched:
            assert signal.getsignal(number) is handler
    finally:
        for number, before in watched:
            signal.signal(number, before)


def test_restore_signal_defaults_is_safe_to_call_twice() -> None:
    restore_signal_defaults()
    restore_signal_defaults()  # must not raise

    for name in ("SIGPIPE", "SIGXFZ", "SIGXFSZ"):
        number = getattr(signal, name, None)
        if isinstance(number, signal.Signals):
            assert signal.getsignal(number) is signal.SIG_DFL


def test_chown_tree_does_not_follow_a_symlink_out_of_the_tree(
    tmp_path: Path,
) -> None:
    """A symlink inside the tree points at a file outside it: the target keeps
    its owner and its modification time (chown to our own uid is allowed)."""
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "inside.txt").write_text("inside", encoding="utf-8")
    (tree / "link.txt").symlink_to(outside)

    before = outside.stat()
    chown_tree(tree, os.getuid(), os.getgid())

    after = outside.stat()
    assert (after.st_uid, after.st_gid, after.st_mtime_ns) == (
        before.st_uid,
        before.st_gid,
        before.st_mtime_ns,
    )
    assert (tree / "link.txt").is_symlink()  # still a link, not followed
    assert stat.S_ISLNK((tree / "link.txt").lstat().st_mode)
