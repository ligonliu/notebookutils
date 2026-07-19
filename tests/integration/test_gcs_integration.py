"""Opt-in Google Cloud Storage integration tests (Application Default Credentials)."""

import os

import pytest

from tests.integration.conftest import gcp_chain_resolves, has_binary, require_env_url

pytestmark = [pytest.mark.integration, pytest.mark.gcs]

if not gcp_chain_resolves():
    pytest.skip("GCP Application Default Credentials do not resolve", allow_module_level=True)

from notebookutils import fs  # noqa: E402


@pytest.fixture
def base_url(run_id):
    url = require_env_url("NBU_TEST_GCS_URL")
    base = f"{url}/nbu-it-{run_id}"
    yield base
    try:
        fs.rm(base, recurse=True)
    except Exception:
        pass


def test_roundtrip(base_url):
    fs.put(f"{base_url}/hello.txt", "gcs hello", overwrite=True)
    assert fs.exists(f"{base_url}/hello.txt")
    assert fs.head(f"{base_url}/hello.txt") == "gcs hello"
    assert any(e.name == "hello.txt" for e in fs.ls(base_url))


@pytest.mark.fuse
def test_mount_gcs(base_url, run_id):
    if not has_binary("gcsfuse"):
        pytest.skip("gcsfuse binary not installed")
    fs.put(f"{base_url}/mounted.txt", "visible via gcsfuse", overwrite=True)
    mount_point = f"/nbu_it_{run_id}"
    assert fs.mount(base_url, mount_point)
    try:
        local = fs.getMountPath(mount_point)
        with open(os.path.join(local, "mounted.txt")) as f:
            assert f.read() == "visible via gcsfuse"
    finally:
        fs.unmount(mount_point)
