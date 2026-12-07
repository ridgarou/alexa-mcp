#!/usr/bin/env python3
"""Upgrade a stopped, existing root-owned installation; preserve local .env.

Run only from a reviewed, root-controlled staging directory with Python -I -B.
No Docker build/pull, firewall mutation, credential access, or service startup.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).absolute().parent
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin",
       "HOME": "/root", "LANG": "C.UTF-8"}
DOCKER = ["docker", "--host", "unix:///var/run/docker.sock"]
PROJECT = "label=com.docker.compose.project=alexa-egress"


def trusted_directory(path):
    for directory in (path, *path.parents):
        st = directory.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise RuntimeError("Untrusted directory or ancestor: " + str(directory))


def owned_regular(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or (st.st_uid, st.st_gid) != (0, 0) or st.st_mode & 0o022:
        raise RuntimeError("Untrusted installed or staging file: " + str(path))
    return stat.S_IMODE(st.st_mode)


def output(args):
    return subprocess.check_output(args, text=True, timeout=30, env=ENV)


def assert_inactive():
    for args in (["ps", "-aq", "--filter", PROJECT],
                 ["network", "ls", "-q", "--filter", PROJECT]):
        if output(DOCKER + args).strip():
            raise RuntimeError("Guarded Docker resources still exist")
    tables = json.loads(output(["nft", "-j", "list", "tables"]))["nftables"]
    if any(t.get("table", {}).get("name") == "alexa_guard" for t in tables):
        raise RuntimeError("Guard table still exists")
    links = json.loads(output(["ip", "-j", "link", "show"]))
    if any(x["ifname"] in ("br-alexa-priv", "br-alexa-egress") for x in links):
        raise RuntimeError("Guarded bridge still exists")


def atomic_write(path, data, mode):
    fd, name = tempfile.mkstemp(prefix=".egress-upgrade-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchown(stream.fileno(), 0, 0)
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.lexists(name):
            os.unlink(name)


def main():
    if os.geteuid() != 0 or len(sys.argv) != 1:
        raise RuntimeError("Run as root without arguments")
    os.umask(0o077)
    trusted_directory(SOURCE)
    owned_regular(SOURCE / "install.py")
    sys.path.insert(0, str(SOURCE))
    import install as layout
    for directory in (*layout.LAYOUT, layout.COMMAND.parent):
        trusted_directory(directory)
        if directory in layout.LAYOUT and (
            directory.stat().st_gid != 0 or stat.S_IMODE(directory.stat().st_mode) != 0o700
        ):
            raise RuntimeError("Unsafe installed directory: " + str(directory))
    owned_regular(layout.COMMAND)
    local_env = layout.CONFIG / ".env"
    if owned_regular(local_env) != 0o600:
        raise RuntimeError("Unsafe local configuration permissions")
    trusted_directory(layout.STATE.parent)
    layout.STATE.mkdir(mode=0o700, exist_ok=True)
    trusted_directory(layout.STATE)
    if layout.STATE.stat().st_gid != 0 or stat.S_IMODE(layout.STATE.stat().st_mode) != 0o700:
        raise RuntimeError("Unsafe runtime state directory")
    with contextlib.ExitStack() as stack:
        fd = os.open(layout.STATE / "session.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        stack.callback(os.close, fd)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (st.st_uid, st.st_gid) != (0,0) or stat.S_IMODE(st.st_mode) != 0o600:
            raise RuntimeError("Unsafe session lock")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("EGRESS_SESSION_BUSY") from None
        assert_inactive()
        entries = [(d / target, source, 0o600 if d == layout.CONFIG else 0o644)
                   for d, mapping in layout.LAYOUT.items() for source, target in mapping.items()]
        entries.append((layout.COMMAND, "alexa-egress-manager", 0o755))
        prepared = []
        for dest, name, mode in entries:
            owned_regular(SOURCE / name)
            prior = None
            if os.path.lexists(dest):
                prior_mode = owned_regular(dest)
                prior = (dest.read_bytes(), prior_mode)
            prepared.append((dest, (SOURCE / name).read_bytes(), mode, prior))
        backup_root = Path("/var/backups")
        trusted_directory(backup_root)
        backup = Path(tempfile.mkdtemp(prefix="alexa-egress-upgrade-", dir=backup_root))
        for dest, _, _, prior in prepared:
            if prior is not None:
                saved = backup / dest.relative_to("/")
                saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                atomic_write(saved, *prior)
        # Also keep a private copy of the previous local configuration.
        saved_env = backup / local_env.relative_to("/")
        saved_env.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        atomic_write(saved_env, local_env.read_bytes(), 0o600)
        modified = []
        try:
            for dest, data, mode, prior in prepared:
                modified.append((dest, prior))
                atomic_write(dest, data, mode)
        except BaseException:
            for dest, prior in reversed(modified):
                if prior is not None:
                    atomic_write(dest, *prior)
                elif os.path.lexists(dest):
                    dest.unlink()
            raise
        print("EGRESS_MANAGER_UPGRADE: PASS")
        print("BACKUP: " + str(backup))
        print("Local .env preserved. Review the new example before starting.")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never print command output or configuration contents.
        print("EGRESS_MANAGER_UPGRADE: FAIL (" + type(exc).__name__ + ")", file=sys.stderr)
        if isinstance(exc, RuntimeError):
            print(str(exc), file=sys.stderr)
        sys.exit(1)
