import io
import json
import subprocess
import tarfile

import pytest

from tools import worker_records
from tools.at120_entries import release_name
from tools.oddsbot_entries import source_commit


def packed(files, kind=tarfile.REGTYPE):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for name, body in files.items():
            info = tarfile.TarInfo(name)
            info.type, info.size = kind, len(body)
            archive.addfile(info, io.BytesIO(body))
    return stream.getvalue()


def export(at=1000, up=True, **files):
    stamp = {"v": 1, "at": at, "up": {"oddsbot": up, "at120": up}}
    return packed({"./exported.json": json.dumps(stamp).encode(), **files})


def test_a_new_export_replaces_the_mirror_and_keeps_the_launch_line(tmp_path):
    (tmp_path / "oddsbot-launch-history.log").write_text("first start\n")
    worker_records.install(
        export(**{"oddsbot/logs/oddsbot.log": b"new start\n", "at120/state/PAUSE": b""}),
        tmp_path,
    )
    mirror = tmp_path / "worker-records"
    assert (mirror / "oddsbot/logs/oddsbot.log").read_text().split("\n")[:2] == [
        "first start", "new start",
    ]
    worker_records.install(export(2000), tmp_path)
    # A lifted pause must not survive in the mirror.
    assert not (mirror / "at120").exists()
    with pytest.raises(ValueError, match="back in time"):
        worker_records.install(export(1500), tmp_path)
    assert json.loads((mirror / "exported.json").read_bytes())["at"] == 2000


@pytest.mark.parametrize("name", ["../evil", "/evil", "keys/one", "oddsbot/../../evil", "evil"])
def test_files_outside_the_known_folders_are_refused(tmp_path, name):
    with pytest.raises(ValueError):
        worker_records.install(export(**{name: b"x"}), tmp_path)
    assert not (tmp_path / "worker-records").exists()


def test_links_are_refused(tmp_path):
    with pytest.raises(ValueError):
        worker_records.unpack(packed({"oddsbot/link": b""}, tarfile.SYMTYPE), tmp_path / "x")


def test_a_worker_is_judged_at_the_time_of_its_export(tmp_path):
    worker = tmp_path / "oddsbot"
    worker.mkdir()
    assert worker_records.exported_at(worker, 5000) == 5000  # read in place
    stamp = tmp_path / "exported.json"
    stamp.write_text(json.dumps({"v": 1, "at": 4000, "up": {"oddsbot": True}}))
    assert worker_records.exported_at(worker, 5000) == 4000
    assert worker_records.exported_at(worker, 4000 + 45 * 60 + 1) is None
    assert worker_records.exported_at(tmp_path / "unknown", 5000) is None
    stamp.write_text(json.dumps({"v": 1, "at": 4000, "up": {"oddsbot": False}}))
    assert worker_records.exported_at(worker, 5000) is None


def test_exported_version_names_replace_git(tmp_path):
    (tmp_path / "COMMIT").write_text("a" * 40 + "\n")
    (tmp_path / "RELEASE").write_text("BTC90-v1.2.3\n")
    assert source_commit(tmp_path) == "a" * 40
    assert release_name(tmp_path) == "BTC90-v1.2.3"
    (tmp_path / "COMMIT").write_text("private words")
    (tmp_path / "RELEASE").write_text("private words")
    assert source_commit(tmp_path) == release_name(tmp_path) == ""


def test_failed_fetch_keeps_the_older_records_and_the_service_states(tmp_path):
    assert worker_records.fetch(tmp_path) == {}
    (tmp_path / "worker-records.json").write_text(json.dumps(
        {"host": "relay", "file": "/page", "services": {"solana": "a", "bnb": "b"}}
    ))
    worker_records.install(export(), tmp_path)

    def answer(body, code=0):
        return lambda *args, **kwargs: subprocess.CompletedProcess(args, code, body, b"")

    running = worker_records.fetch(tmp_path, answer(b"active inactive \n" + export(2000)))
    assert running == {"solana": True, "bnb": False}
    for body, code in ((b"active active \n", 1), (b"active active \nbroken", 0)):
        with pytest.raises(worker_records.RunningOnly) as failure:
            worker_records.fetch(tmp_path, answer(body, code))
        assert failure.value.running == {"solana": True, "bnb": True}
    mirror = tmp_path / "worker-records/exported.json"
    assert json.loads(mirror.read_bytes())["at"] == 2000
