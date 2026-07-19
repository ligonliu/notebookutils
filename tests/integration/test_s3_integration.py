"""Opt-in S3 integration tests (AWS default credential chain)."""

import os

import pytest

from tests.integration.conftest import aws_chain_resolves, has_binary, require_env_url

pytestmark = [pytest.mark.integration, pytest.mark.s3]

if not aws_chain_resolves():
    pytest.skip("AWS credential chain does not resolve", allow_module_level=True)

from notebookutils import fs  # noqa: E402


@pytest.fixture
def base_url(run_id):
    url = require_env_url("NBU_TEST_S3_URL")
    base = f"{url}/nbu-it-{run_id}"
    yield base
    try:
        fs.rm(base, recurse=True)
    except Exception:
        pass


def test_roundtrip(base_url):
    fs.put(f"{base_url}/hello.txt", "integration hello", overwrite=True)
    assert fs.exists(f"{base_url}/hello.txt")
    assert fs.head(f"{base_url}/hello.txt") == "integration hello"
    entries = fs.ls(base_url)
    assert any(e.name == "hello.txt" and e.isFile for e in entries)
    props = fs.getProperties(f"{base_url}/hello.txt")
    assert props["size"] == len("integration hello")
    fs.rm(f"{base_url}/hello.txt")
    assert not fs.exists(f"{base_url}/hello.txt")


def test_cp_local_to_s3_and_back(base_url, tmp_path):
    src = tmp_path / "src.bin"
    src.write_bytes(os.urandom(1024 * 256))
    fs.cp(str(src), f"{base_url}/src.bin")
    back = tmp_path / "back.bin"
    fs.cp(f"{base_url}/src.bin", str(back))
    assert back.read_bytes() == src.read_bytes()


@pytest.mark.fuse
def test_mount_s3(base_url, run_id):
    if not has_binary("mount-s3"):
        pytest.skip("mount-s3 binary not installed")
    fs.put(f"{base_url}/mounted.txt", "visible via FUSE", overwrite=True)
    mount_point = f"/nbu_it_{run_id}"
    assert fs.mount(base_url, mount_point)
    try:
        local = fs.getMountPath(mount_point)
        with open(os.path.join(local, "mounted.txt")) as f:
            assert f.read() == "visible via FUSE"
        assert any(m.mountPoint == mount_point for m in fs.mounts())
    finally:
        fs.unmount(mount_point)
