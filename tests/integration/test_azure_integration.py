"""Opt-in Azure ADLS Gen2 integration tests (DefaultAzureCredential chain)."""

import os

import pytest

from tests.integration.conftest import azure_chain_resolves, has_binary, require_env_url

pytestmark = [pytest.mark.integration, pytest.mark.azure]

if not azure_chain_resolves():
    pytest.skip("Azure credential chain does not resolve", allow_module_level=True)

from notebookutils import fs  # noqa: E402


@pytest.fixture
def base_url(run_id):
    url = require_env_url("NBU_TEST_ABFS_URL")
    base = f"{url}/nbu-it-{run_id}"
    yield base
    try:
        fs.rm(base, recurse=True)
    except Exception:
        pass


def test_roundtrip(base_url):
    fs.put(f"{base_url}/hello.txt", "azure hello", overwrite=True)
    assert fs.exists(f"{base_url}/hello.txt")
    assert fs.head(f"{base_url}/hello.txt") == "azure hello"
    assert any(e.name == "hello.txt" for e in fs.ls(base_url))


def test_fastcp_local_to_azure(base_url, tmp_path):
    src = tmp_path / "bulk.bin"
    src.write_bytes(os.urandom(1024 * 512))
    assert fs.fastcp(str(src), f"{base_url}/bulk.bin", recurse=False)
    assert fs.exists(f"{base_url}/bulk.bin")


@pytest.mark.fuse
def test_mount_abfss(base_url, run_id):
    if not has_binary("blobfuse2"):
        pytest.skip("blobfuse2 binary not installed")
    fs.put(f"{base_url}/mounted.txt", "visible via blobfuse2", overwrite=True)
    mount_point = f"/nbu_it_{run_id}"
    assert fs.mount(base_url, mount_point, {"fileCacheTimeout": 0})
    try:
        local = fs.getMountPath(mount_point)
        with open(os.path.join(local, "mounted.txt")) as f:
            assert f.read() == "visible via blobfuse2"
    finally:
        fs.unmount(mount_point)
