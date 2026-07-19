"""Unit tests against a moto-backed S3 endpoint (no real credentials)."""

import pytest

pytest.importorskip("s3fs")
moto_server = pytest.importorskip("moto.server")

from notebookutils import fs  # noqa: E402


@pytest.fixture(scope="module")
def moto_endpoint():
    server = moto_server.ThreadedMotoServer(port=0)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def s3_bucket(moto_endpoint, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    fs.configure("s3", client_kwargs={"endpoint_url": moto_endpoint})
    import s3fs

    raw = s3fs.S3FileSystem(client_kwargs={"endpoint_url": moto_endpoint})
    bucket = "test-bucket"
    if not raw.exists(bucket):
        raw.mkdir(bucket)
    yield bucket, raw
    try:
        raw.rm(bucket, recursive=True)
    except Exception:
        pass


class TestS3:
    def test_put_ls_head(self, s3_bucket):
        bucket, raw = s3_bucket
        fs.put(f"s3://{bucket}/dir/file.txt", "s3 content", overwrite=True)
        entries = fs.ls(f"s3://{bucket}/dir")
        assert len(entries) == 1
        assert entries[0].name == "file.txt"
        assert entries[0].path == f"s3://{bucket}/dir/file.txt"
        assert entries[0].isFile
        assert fs.head(f"s3://{bucket}/dir/file.txt") == "s3 content"

    def test_ls_parity_with_raw_s3fs(self, s3_bucket):
        """Design verification 6.1: parity vs raw s3fs client."""
        bucket, raw = s3_bucket
        fs.put(f"s3://{bucket}/parity/a.txt", "a", overwrite=True)
        fs.put(f"s3://{bucket}/parity/b.txt", "b", overwrite=True)
        raw_paths = sorted(raw.ls(f"{bucket}/parity"))
        our_paths = sorted(e.path.replace("s3://", "") for e in fs.ls(f"s3://{bucket}/parity"))
        assert raw_paths == our_paths

    def test_exists_rm(self, s3_bucket):
        bucket, _ = s3_bucket
        fs.put(f"s3://{bucket}/x.txt", "x", overwrite=True)
        assert fs.exists(f"s3://{bucket}/x.txt")
        fs.rm(f"s3://{bucket}/x.txt")
        assert not fs.exists(f"s3://{bucket}/x.txt")

    def test_cross_cloud_cp_s3_to_memory(self, s3_bucket):
        """Design verification 6.3: cross-provider pipeline."""
        bucket, _ = s3_bucket
        fs.put(f"s3://{bucket}/pipe/src.csv", "col1,col2\n1,2\n", overwrite=True)
        fs.cp(f"s3://{bucket}/pipe/src.csv", "memory://dest/src.csv")
        assert fs.head("memory://dest/src.csv") == "col1,col2\n1,2\n"

    def test_cross_cloud_cp_local_to_s3(self, s3_bucket, tmp_path):
        bucket, _ = s3_bucket
        local = tmp_path / "up.txt"
        local.write_text("upload me")
        fs.cp(str(local), f"s3://{bucket}/up.txt")
        assert fs.head(f"s3://{bucket}/up.txt") == "upload me"

    def test_append_on_s3(self, s3_bucket):
        bucket, _ = s3_bucket
        fs.put(f"s3://{bucket}/app.txt", "one;", overwrite=True)
        fs.append(f"s3://{bucket}/app.txt", "two;")
        assert fs.head(f"s3://{bucket}/app.txt") == "one;two;"

    def test_get_properties(self, s3_bucket):
        bucket, _ = s3_bucket
        fs.put(f"s3://{bucket}/props.txt", "abcde", overwrite=True)
        props = fs.getProperties(f"s3://{bucket}/props.txt")
        assert props["size"] == 5
