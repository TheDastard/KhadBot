"""
tests/unit/scripts/data/test_copy_blobs.py

scripts/data/copy_blobs.py, from a local data directory into a moto bucket: every key arrives through the hosted
store (``raw/`` as ``.zst``, an old uncompressed raw page included) and reads back the same, top-level files such as
``khadbot.sqlite`` stay behind, a rerun skips what the bucket already holds unless ``--overwrite``, a dry run writes
nothing, ``--prefix`` limits the copy, a failed key is reported while the rest go on (exit 1), and the source is
never changed.
"""

from __future__ import annotations

import boto3
import pytest
from helpers.scripts import load_script
from helpers.storage.s3 import BUCKET, REGION, create_bucket, moto_s3_store, stored_keys
from moto import mock_aws

from khadbot.storage import COMPRESSED_PREFIXES, CompressedBlobStore, LocalBlobStore, local_blob_store

script = load_script("data", "copy_blobs")

STORAGE_ENV = ("KHADBOT_STORAGE", "KHADBOT_S3_BUCKET", "KHADBOT_S3_PREFIX", "KHADBOT_S3_ENDPOINT", "KHADBOT_S3_REGION")

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def _moto_service():
    mp = pytest.MonkeyPatch()
    mp.delenv("AWS_ENDPOINT_URL", raising=False)
    mp.delenv("AWS_ENDPOINT_URL_S3", raising=False)
    with mock_aws():
        create_bucket()
        yield
    mp.undo()


@pytest.fixture
def bucket(_moto_service, monkeypatch):
    for name in STORAGE_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KHADBOT_STORAGE", "s3")
    monkeypatch.setenv("KHADBOT_S3_BUCKET", BUCKET)
    monkeypatch.setenv("KHADBOT_S3_REGION", REGION)
    yield CompressedBlobStore(moto_s3_store(), COMPRESSED_PREFIXES)
    boto3.resource("s3", region_name=REGION).Bucket(BUCKET).objects.delete()


@pytest.fixture
def data_dir(tmp_path):
    blobs = local_blob_store(tmp_path)
    blobs.put("raw/ABC/report.json", b'{"report": 1}' * 50)
    blobs.put("events/ABC/1/events.parquet", b"PAR1 events")
    blobs.put("annotated/ABC/1.json", b"{}")
    # A raw page from before local mode compressed, and the local findings database.
    (tmp_path / "raw" / "OLD").mkdir(parents=True)
    (tmp_path / "raw" / "OLD" / "page.json").write_bytes(b'{"old": true}')
    (tmp_path / "khadbot.sqlite").write_bytes(b"SQLite format 3")
    return tmp_path


def _snapshot(root):
    return {k: LocalBlobStore(root).get(k) for k in LocalBlobStore(root).list()}


EXPECTED_KEYS = ["annotated/ABC/1.json", "events/ABC/1/events.parquet", "raw/ABC/report.json", "raw/OLD/page.json"]


# ---------------------------------------------------------------------------
# Copy
# ---------------------------------------------------------------------------


def test_copies_every_blob_through_the_hosted_store(bucket, data_dir):
    before = _snapshot(data_dir)
    source = local_blob_store(data_dir)
    report = script.copy_blobs(source, bucket, log=lambda _: None)
    assert (report.copied, report.skipped, report.failed, report.ignored) == (4, 0, [], ["khadbot.sqlite"])
    assert bucket.list() == EXPECTED_KEYS
    assert {k: bucket.get(k) for k in EXPECTED_KEYS} == {k: source.get(k) for k in EXPECTED_KEYS}
    assert stored_keys() == [
        "annotated/ABC/1.json",
        "events/ABC/1/events.parquet",
        "raw/ABC/report.json.zst",
        "raw/OLD/page.json.zst",
    ]
    assert _snapshot(data_dir) == before


def test_a_rerun_skips_what_the_bucket_holds_unless_overwrite(bucket, data_dir):
    source = local_blob_store(data_dir)
    script.copy_blobs(source, bucket, log=lambda _: None)
    bucket.put("events/ABC/1/events.parquet", b"different")
    report = script.copy_blobs(source, bucket, log=lambda _: None)
    assert (report.copied, report.skipped) == (1, 3)
    assert bucket.get("events/ABC/1/events.parquet") == b"PAR1 events"

    report = script.copy_blobs(source, bucket, overwrite=True, log=lambda _: None)
    assert (report.copied, report.skipped) == (4, 0)


def test_dry_run_lists_and_writes_nothing(bucket, data_dir):
    bucket.put("annotated/ABC/1.json", b"{}")
    lines: list[str] = []
    report = script.copy_blobs(local_blob_store(data_dir), bucket, dry_run=True, log=lines.append)
    assert (report.copied, report.skipped) == (3, 1)
    assert report.copied_bytes == len(b'{"report": 1}' * 50) + len(b"PAR1 events") + len(b'{"old": true}')
    assert lines == [
        "would copy events/ABC/1/events.parquet (11 bytes)",
        "would copy raw/ABC/report.json (650 bytes)",
        "would copy raw/OLD/page.json (13 bytes)",
    ]
    assert stored_keys() == ["annotated/ABC/1.json"]
    assert report.summary(dry_run=True).startswith("would copy 3 keys")


def test_prefix_limits_the_copy(bucket, data_dir):
    report = script.copy_blobs(local_blob_store(data_dir), bucket, prefix="raw/", log=lambda _: None)
    assert report.copied == 2 and report.ignored == []
    assert bucket.list() == ["raw/ABC/report.json", "raw/OLD/page.json"]


class _FailingPut:
    """The bucket store, with puts of one key failing."""

    def __init__(self, inner, bad_key):
        self.inner, self.bad_key = inner, bad_key

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def put(self, key, data):
        if key == self.bad_key:
            raise OSError("connection reset")
        self.inner.put(key, data)


def test_a_failed_key_is_reported_and_the_rest_go_on(bucket, data_dir):
    lines: list[str] = []
    target = _FailingPut(bucket, "events/ABC/1/events.parquet")
    report = script.copy_blobs(local_blob_store(data_dir), target, log=lines.append)
    assert report.copied == 3
    assert report.failed == [("events/ABC/1/events.parquet", "OSError: connection reset")]
    assert lines == ["FAILED events/ABC/1/events.parquet: OSError: connection reset"]
    assert "events/ABC/1/events.parquet" not in bucket.list()


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def test_main_copies_into_the_configured_bucket(bucket, data_dir, capsys):
    assert script.main(["--from", str(data_dir), "--dry-run"]) == 0
    assert stored_keys() == []
    assert "would copy 4 keys" in capsys.readouterr().out

    assert script.main(["--from", str(data_dir)]) == 0
    assert bucket.list() == EXPECTED_KEYS
    assert script.main(["--from", str(data_dir)]) == 0
    assert "copied 0 keys (0.0 MB), skipped 4" in capsys.readouterr().out


def test_main_exits_1_when_a_key_fails(bucket, data_dir, monkeypatch):
    monkeypatch.setattr(script, "default_blob_store", lambda: _FailingPut(bucket, "raw/OLD/page.json"))
    assert script.main(["--from", str(data_dir)]) == 1
    assert bucket.list() == ["annotated/ABC/1.json", "events/ABC/1/events.parquet", "raw/ABC/report.json"]


def test_main_refuses_without_a_bucket_or_with_bad_arguments(bucket, data_dir, monkeypatch, tmp_path):
    assert script.main(["--from", str(tmp_path / "missing")]) == 2
    assert script.main(["--from", str(data_dir), "--prefix", "../x"]) == 2
    monkeypatch.setenv("KHADBOT_STORAGE", "local")
    assert script.main(["--from", str(data_dir)]) == 2
    assert stored_keys() == []
