"""Container entrypoint: validate the environment, drop privileges, exec the command.

Run as ``python -m hugging_raid.entrypoint``. The module is deliberately independent
of the application modules, so it can be imported and unit-tested on the host, with
no Docker and no application installed.

Design notes, because they are decisions and not accidents:

* Defaults: ``PUID=1000``, ``PGID=1000``, ``UMASK=022``. 1000 is the conventional
  first regular user on Debian-based images and on most NAS distributions, and 022
  gives files 0644 and directories 0755, which an archive read by other containers
  and over SMB is expected to have. ``docker-compose.yml`` and ``.env.example``
  carry the same defaults.
* ``PUID=0`` (and ``PGID=0``) is refused. The whole point of this image is that the
  process which writes terabytes into the archive does not run as root; a zero there
  is a template typo that would silently put root-owned files on the share. A
  container started as root always ends up as ``PUID:PGID``: the default user of the
  image is root, so an explicit ``--user 0:0`` is indistinguishable from no ``--user``
  at all, and it cannot mean "stay root". To poke at the image as root, override the
  entrypoint.
* As root, chown and chmod are best effort. A NAS share can refuse them while the
  application user can still write there, so a refusal is kept as a note for the
  error message of a later, real failure; it is not fatal and prints nothing on its
  own. Under ``/models`` nothing below the top directory is ever touched (AGENTS.md
  rule 4: a finished archive changes only on an explicit Update or Delete, and a
  share can hold terabytes). The top directory itself is chowned to ``PUID:PGID``
  and gets the owner-write bits added, nothing more.
* Writability is judged after the privilege drop, by doing, as the user that will
  actually write. ``/config`` must accept a temporary file, created and removed:
  when it cannot, the container exits with one line on stderr and code 2, before
  anything is started. ``/models`` is judged without creating anything in the
  archive: only the job worker writes there (MILESTONES.md, section 5). The
  permission bits come from ``os.access`` and the mount's read-only flag from
  ``os.statvfs``. When it cannot be written there is exactly one warning and the
  container starts anyway, because a read-only archive is still worth serving. A
  start with ``--user`` follows the same rules, with no drop and nothing chowned.
* ``HOME`` is ``/config/home``, created by the application user after the drop, so
  it is never left owned by root, with mode 0700. When the user cannot use it,
  HOME falls back to /tmp, the one directory that is always writable, so libraries
  never try to write into /.
* The interpreter ignores SIGPIPE, SIGXFZ and SIGXFSZ, and an exec keeps dispositions
  that are ignored. They are restored to their defaults before the exec, so the
  application sees the same process it would have without this entrypoint.
"""

from __future__ import annotations

import os
import signal
import stat
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NoReturn

PROGRAM = "hugging-raid entrypoint"

DEFAULT_PUID = 1000
DEFAULT_PGID = 1000
DEFAULT_UMASK = 0o022
MAX_ID = 2**31 - 1

CONFIG_DIR = Path("/config")
MODELS_DIR = Path("/models")
HOME_DIRNAME = "home"
PROBE_PREFIX = ".hugging-raid-probe-"

#: Started when the caller gives no command. ``python -m uvicorn`` rather than the
#: ``uvicorn`` script so the exec does not depend on PATH. One worker, foreground:
#: the application must be PID 1 to receive SIGTERM. The access log stays on, on
#: purpose: the application's logging setup sends it through its one redacting
#: handler on stderr (AGENTS.md rule 5), so nothing reaches stdout.
DEFAULT_COMMAND: tuple[str, ...] = (
    "-m",
    "uvicorn",
    "hugging_raid.main:app",
    "--host",
    "0.0.0.0",
    "--port",
    "8080",
    "--workers",
    "1",
)

#: The signals CPython sets to SIG_IGN at startup. SIGXFZ and SIGXFSZ do not exist
#: on every platform; missing ones are skipped.
RESTORED_SIGNALS = ("SIGPIPE", "SIGXFZ", "SIGXFSZ")


class EntrypointError(Exception):
    """A configuration error that stops the container before anything is started."""


def _fail(message: str) -> NoReturn:
    print(f"{PROGRAM}: {message}", file=sys.stderr)
    raise SystemExit(2)


def parse_id(name: str, raw: str | None, default: int) -> int:
    """Parse ``PUID``/``PGID``: ASCII decimal digits, 1 to 2**31-1.

    Only the digits 0-9, with optional surrounding whitespace: Python's ``int()``
    also accepts underscores, a plus sign and digits from other scripts, and an id
    is none of those. Zero is refused because it means root (see the module
    docstring). An empty or missing value gives the default.
    """
    if raw is None or raw.strip() == "":
        return default
    text = raw.strip()
    if text.startswith("-"):
        raise EntrypointError(f"{name} must not be negative, got {text}")
    if any(char not in "0123456789" for char in text):
        raise EntrypointError(f"{name} must be ASCII decimal digits, got {text!r}")
    value = int(text, 10)
    if value == 0:
        raise EntrypointError(
            f"{name}=0 means root, and this image refuses to run as root on purpose; "
            "to inspect the image as root, override the entrypoint"
        )
    if value > MAX_ID:
        raise EntrypointError(f"{name}={value} does not fit in a user or group id")
    return value


def parse_umask(raw: str | None) -> int:
    """Parse ``UMASK``: octal digits, at most 0777. An empty or missing value gives 022."""
    if raw is None or raw.strip() == "":
        return DEFAULT_UMASK
    text = raw.strip()
    if not text or any(char not in "01234567" for char in text):
        raise EntrypointError(f"UMASK must be octal digits (0-7), got {text!r}")
    value = int(text, 8)
    if value > 0o777:
        raise EntrypointError(f"UMASK must not be above 0777, got {text!r}")
    return value


def restore_signal_defaults() -> list[int]:
    """Set SIG_DFL for the signals the interpreter ignores, and return the ones set.

    exec keeps dispositions that are ignored, so SIGPIPE, SIGXFZ and SIGXFSZ would
    reach the application ignored, and pipes closed by a reader would turn into
    EPIPE errors instead of a quiet death. Call this right before the exec.
    """
    restored: list[int] = []
    for name in RESTORED_SIGNALS:
        number = getattr(signal, name, None)
        if isinstance(number, signal.Signals):
            signal.signal(number, signal.SIG_DFL)
            restored.append(number)
    return restored


def build_command(args: Sequence[str]) -> list[str]:
    """The command to exec: the caller's arguments, or the default uvicorn command."""
    if args:
        return list(args)
    return [sys.executable, *DEFAULT_COMMAND]


def child_env(env: Mapping[str, str], home: Path) -> dict[str, str]:
    """The environment for the exec: the current one, with HOME pointing at *home*.

    The user has no passwd entry, so nothing may be left to guess HOME: libraries
    would try to write into / and fail.
    """
    child = dict(env)
    child["HOME"] = str(home)
    return child


def chown_tree(path: Path, uid: int, gid: int) -> None:
    """chown *path* and everything below it, files first, without following symlinks."""
    for dirpath, dirnames, filenames in os.walk(path, topdown=False, followlinks=False):
        here = Path(dirpath)
        for name in sorted(dirnames) + sorted(filenames):
            target = here / name
            if target.is_symlink():
                continue
            os.chown(target, uid, gid)
    os.chown(path, uid, gid)


def prepare_config(path: Path, uid: int, gid: int) -> str | None:
    """Make /config and everything below it owned by uid:gid, best effort.

    /config is application data: small, and this app's own. A filesystem that
    refuses chown or chmod is not a reason to stop: the application user may
    still be able to write, which is what the probe after the drop decides.
    This returns a note for that probe's error message, or None on success.
    """
    try:
        path.mkdir(parents=True, exist_ok=True)
        chown_tree(path, uid, gid)
        mode = stat.S_IMODE(path.stat().st_mode)
        os.chmod(path, mode | 0o700)
    except OSError as exc:
        return f"preparing {path} as root failed: {exc}"
    return None


def prepare_models(path: Path, uid: int, gid: int) -> str | None:
    """Make the top of /models writable by uid:gid. Touch nothing below it.

    AGENTS.md rule 4: only an explicit Update or Delete may change a finished model
    directory, and chowning a share recursively would walk terabytes. The top
    directory's own mode bits are kept and only the owner-write bits are added.
    Best effort, like prepare_config: a refusal is a note, not a stop.
    """
    try:
        os.chown(path, uid, gid)
        mode = stat.S_IMODE(path.stat().st_mode)
        os.chmod(path, mode | 0o700)
    except OSError as exc:
        return f"preparing {path} as root failed: {exc}"
    return None


def probe_writable(directory: Path) -> OSError | None:
    """Create and remove a temporary file in *directory*: the writability test.

    Returns the failure when the current user cannot write there, None when it
    can. The file is removed in a finally, so a probe that worked leaves nothing
    behind whatever happens next.
    """
    try:
        descriptor, name = tempfile.mkstemp(dir=directory, prefix=PROBE_PREFIX)
        try:
            os.close(descriptor)
        finally:
            os.unlink(name)
    except OSError as exc:
        return exc
    return None


def models_reason(path: Path) -> str | None:
    """Why *path* cannot serve as the archive top, or None when it can.

    Nothing is ever created in the archive: only the job worker writes there. The
    permission bits are read with ``os.access`` as the user that will write, and the
    mount's read-only flag with ``os.statvfs``; either one refusing is enough.
    """
    if not os.access(path, os.W_OK | os.X_OK):
        return f"the permission bits do not let uid {os.geteuid()} write and search it"
    try:
        flags = os.statvfs(path).f_flag
    except OSError as exc:
        return f"its file system cannot be inspected: {exc}"
    if flags & os.ST_RDONLY:
        return "the mount is read-only"
    return None


def config_error(path: Path, failure: OSError, notes: Sequence[str]) -> str:
    """The one-line error for a /config the application user cannot write.

    Names the directory, the ids and the reason, and carries the notes root kept
    from its best-effort preparation, so the owner sees both halves at once.
    """
    message = f"cannot write to {path} as uid {os.geteuid()} gid {os.getegid()}: {failure}"
    if notes:
        message += f" (note: {'; '.join(notes)})"
    return message


def prepare_home(config: Path) -> Path:
    """Return the HOME directory for the unprivileged user.

    /config/home, created here by the application user (this runs after the
    drop), so it is never left owned by root, with mode 0700. When the user
    cannot use it, HOME falls back to /tmp, the one directory that is always
    writable, so libraries never try to write into /.
    """
    home = config / HOME_DIRNAME
    try:
        home.mkdir(parents=True, exist_ok=True)
        os.chmod(home, 0o700)
    except OSError:
        pass
    if os.access(home, os.W_OK | os.X_OK):
        return home
    print(
        f"{PROGRAM}: warning: {home} is not writable; HOME falls back to /tmp",
        file=sys.stderr,
    )
    return Path("/tmp")


def drop_privileges(uid: int, gid: int) -> None:
    """Become uid:gid with no supplementary group left over from root.

    setgroups first (it needs root), then the gid, then the uid: after the uid is
    dropped there is no way back.
    """
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)


def main(argv: Sequence[str] | None = None) -> NoReturn:
    """Validate, prepare, drop, judge, exec. Never returns: the exec replaces this process."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        puid = parse_id("PUID", os.environ.get("PUID"), DEFAULT_PUID)
        pgid = parse_id("PGID", os.environ.get("PGID"), DEFAULT_PGID)
        umask = parse_umask(os.environ.get("UMASK"))
    except EntrypointError as exc:
        _fail(str(exc))

    root = os.geteuid() == 0
    notes: list[str] = []
    if root:
        preparations = (
            prepare_config(CONFIG_DIR, puid, pgid),
            prepare_models(MODELS_DIR, puid, pgid),
        )
        for note in preparations:
            if note is not None:
                notes.append(note)
    elif puid != os.geteuid():
        print(
            f"{PROGRAM}: note: running as uid {os.geteuid()}; PUID={puid} is ignored",
            file=sys.stderr,
        )

    if root:
        drop_privileges(puid, pgid)

    # From here the process is the application user, and writability is judged
    # for exactly that user, by doing.
    failure = probe_writable(CONFIG_DIR)
    if failure is not None:
        _fail(config_error(CONFIG_DIR, failure, notes))

    reason = models_reason(MODELS_DIR)
    if reason is not None:
        print(
            f"{PROGRAM}: warning: {MODELS_DIR} cannot be written ({reason}); "
            "starting anyway, the archive will be read-only",
            file=sys.stderr,
        )

    home = prepare_home(CONFIG_DIR)
    os.umask(umask)
    restore_signal_defaults()

    command = build_command(args)
    try:
        os.execvpe(command[0], command, child_env(os.environ, home))
    except FileNotFoundError:
        _fail(f"command not found: {command[0]}")
    except OSError as exc:
        _fail(f"cannot run {command[0]}: {exc}")


if __name__ == "__main__":
    main()
