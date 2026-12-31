"""Bring the live workers' read-only records from the trading server to this host.

The server exports a small file without keys, orders or limits. This module
fetches it into `.local/worker-records/`, where the entry readers find it.
"""

import io
import json
import shutil
import subprocess
import tarfile
from pathlib import Path


LOCAL = Path(__file__).resolve().parents[1] / ".local"
NAME = "worker-records"
MAX_AGE = 45 * 60
MAX_BYTES = 100_000_000
WORKERS = frozenset({"oddsbot", "at120", "heat", "far", "quick"})
SSH = r"C:\Windows\System32\OpenSSH\ssh.exe"


def exported_at(directory, now):
    """The moment a worker's files describe, or None when they are too old.

    A directory outside an export is read in place, so its moment is `now`.
    """
    try:
        stamp = json.loads((Path(directory).parent / "exported.json").read_bytes())
    except FileNotFoundError:
        return now
    except (OSError, ValueError):
        return None
    try:
        at, up = stamp["at"], stamp["up"][Path(directory).name]
    except (KeyError, TypeError):
        return None
    if type(at) is not int or up is not True or not -60 <= now - at <= MAX_AGE:
        return None
    return at


def exported_text(directory, name):
    """One line that the server wrote beside a worker's records."""
    try:
        return (Path(directory) / name).read_text(encoding="utf-8").strip()
    except OSError:
        return None


def unpack(packed, target):
    """Write the export's plain files, and nothing outside its known folders."""
    target.mkdir(parents=True)
    total = 0
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as archive:
        for member in archive:
            parts = Path(member.name).parts
            if member.isdir():
                continue
            if (
                not member.isfile()
                or not parts
                or ".." in parts
                or Path(member.name).is_absolute()
                or not (parts == ("exported.json",) or parts[0] in WORKERS)
            ):
                raise ValueError("Unexpected file in the worker export")
            total += member.size
            if total > MAX_BYTES:
                raise ValueError("Worker export is too large")
            path = target.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.extractfile(member).read())
    stamp = json.loads((target / "exported.json").read_bytes())
    if stamp.get("v") != 1 or type(stamp.get("at")) is not int:
        raise ValueError("Unknown worker export")
    return stamp


def install(packed, local=LOCAL):
    """Replace the mirror as a whole, never by an older or damaged export."""
    current, fresh, old = (local / (NAME + end) for end in ("", ".new", ".old"))
    for path in (fresh, old):
        shutil.rmtree(path, ignore_errors=True)
    stamp = unpack(packed, fresh)
    # The server's log starts with the move. The launch line of the original
    # start, which dates the first wallet balance, was kept on this host.
    history = local / "oddsbot-launch-history.log"
    log = fresh / "oddsbot" / "logs" / "oddsbot.log"
    if history.is_file() and log.is_file():
        log.write_bytes(history.read_bytes().rstrip() + b"\n" + log.read_bytes())
    if current.exists():
        previous = json.loads((current / "exported.json").read_bytes())
        if stamp["at"] < previous["at"]:
            shutil.rmtree(fresh)
            raise ValueError("Worker export went back in time")
        current.rename(old)
    fresh.rename(current)
    shutil.rmtree(old, ignore_errors=True)
    return stamp


def fetch(local=LOCAL, run=subprocess.run):
    """Refresh the mirror. Return which on-chain bots their host reports running.

    `.local/worker-records.json` names the host, the file and those services.
    Without it nothing is fetched and no on-chain bot counts as running.
    """
    config_path = local / "worker-records.json"
    if not config_path.is_file():
        return {}
    config = json.loads(config_path.read_text(encoding="utf-8"))
    names = list(config["services"])
    units = " ".join(config["services"][name] for name in names)
    result = run(
        [SSH, "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", config["host"],
         f"systemctl is-active {units} | tr '\\n' ' '; echo; cat {config['file']}"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    states, _, packed = result.stdout.partition(b"\n")
    states = states.decode(errors="replace").split()
    running = (
        {name: state == "active" for name, state in zip(names, states)}
        if len(states) == len(names)
        else {}
    )
    if result.returncode or not packed:
        raise RunningOnly(running)
    try:
        install(packed, local)
    except (OSError, ValueError, KeyError, tarfile.TarError) as exc:
        raise RunningOnly(running) from exc
    return running


class RunningOnly(RuntimeError):
    """The records could not be refreshed. The older mirror stays in place."""

    def __init__(self, running):
        super().__init__("Worker records unavailable")
        self.running = running
