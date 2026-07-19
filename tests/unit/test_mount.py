"""Unit tests for the POSIX mount layer (mocked subprocess, no real FUSE)."""

import json
import os

import pytest

from notebookutils import fs
from notebookutils.fs import _mount
from notebookutils.fs._fileinfo import MountPointInfo


@pytest.fixture
def fake_exec(monkeypatch):
    """Capture FUSE translator invocations instead of running binaries."""
    calls = []

    def _capture(name):
        def inner(source, mount_point, config, mount_opts, extra_configs):
            calls.append(
                {
                    "backend": name,
                    "source": source,
                    "mount_point": mount_point,
                    "config": config,
                    "mount_opts": mount_opts,
                    "extra_configs": extra_configs,
                }
            )

        return inner

    import notebookutils.fs._mount_azure as ma
    import notebookutils.fs._mount_gcs as mg
    import notebookutils.fs._mount_s3 as ms

    monkeypatch.setattr(ms, "exec_mount_s3", _capture("s3"))
    monkeypatch.setattr(ma, "exec_blobfuse2", _capture("azure"))
    monkeypatch.setattr(mg, "exec_gcsfuse", _capture("gcs"))
    return calls


class TestMountDispatch:
    def test_s3_dispatch(self, fake_exec):
        assert fs.mount("s3://bucket/prefix", "/data1") is True
        assert fake_exec[0]["backend"] == "s3"
        assert fake_exec[0]["source"] == "s3://bucket/prefix"

    def test_abfss_dispatch(self, fake_exec):
        assert fs.mount("abfss://c@a.dfs.core.windows.net/p", "/data2") is True
        assert fake_exec[0]["backend"] == "azure"

    def test_gs_dispatch(self, fake_exec):
        assert fs.mount("gs://bucket", "/data3") is True
        assert fake_exec[0]["backend"] == "gcs"

    def test_unsupported_protocol(self, fake_exec):
        with pytest.raises(ValueError, match="Unsupported mount"):
            fs.mount("ftp://host/x", "/data4")

    def test_extra_configs_passed(self, fake_exec):
        fs.mount("s3://b", "/data5", {"fileCacheTimeout": 0, "timeout": 60})
        assert fake_exec[0]["extra_configs"] == {"fileCacheTimeout": 0, "timeout": 60}

    def test_already_mounted_skips_exec(self, fake_exec, monkeypatch):
        monkeypatch.setattr(os.path, "ismount", lambda p: True)
        assert fs.mount("s3://bucket", "/data6") is True
        assert fake_exec == []


class TestMountRegistry:
    def test_mounts_lists_active(self, fake_exec, monkeypatch):
        fs.mount("s3://bucket-a", "/ma")
        fs.mount("gs://bucket-b", "/mb")
        monkeypatch.setattr(os.path, "ismount", lambda p: True)
        infos = fs.mounts()
        assert all(isinstance(i, MountPointInfo) for i in infos)
        assert {i.mountPoint for i in infos} == {"/ma", "/mb"}
        assert {i.source for i in infos} == {"s3://bucket-a", "gs://bucket-b"}

    def test_mounts_drops_stale_entries(self, fake_exec, monkeypatch):
        fs.mount("s3://bucket-a", "/stale")
        monkeypatch.setattr(os.path, "ismount", lambda p: False)
        assert fs.mounts() == []

    def test_get_mount_path(self, fake_exec):
        fs.mount("s3://bucket", "/gm")
        path = fs.getMountPath("/gm")
        assert os.path.isdir(path)

    def test_get_mount_path_missing_raises(self):
        with pytest.raises(ValueError, match="not found"):
            fs.getMountPath("/never-mounted")

    def test_credentials_not_persisted(self, fake_exec):
        fs.mount(
            "abfss://c@a.dfs.core.windows.net/p",
            "/sec",
            {"accountKey": "SECRET", "sasToken": "TOKEN", "fileCacheTimeout": 5},
        )
        with open(_mount._registry_path()) as f:
            raw = f.read()
        assert "SECRET" not in raw and "TOKEN" not in raw
        data = json.loads(raw)
        assert data["/sec"]["extraConfigs"] == {"fileCacheTimeout": 5}

    def test_unmount_removes_entry(self, fake_exec, monkeypatch):
        fs.mount("s3://bucket", "/um")
        monkeypatch.setattr(os.path, "ismount", lambda p: False)
        assert fs.unmount("/um") is True
        with pytest.raises(ValueError):
            fs.getMountPath("/um")

    def test_unmount_calls_fusermount(self, fake_exec, monkeypatch):
        fs.mount("s3://bucket", "/um2")
        local = fs.getMountPath("/um2")
        monkeypatch.setattr(os.path, "ismount", lambda p: p == local)
        cmds = []

        class OK:
            returncode = 0

        def fake_run(cmd, **kw):
            cmds.append(cmd)
            monkeypatch.setattr(os.path, "ismount", lambda p: False)
            return OK()

        monkeypatch.setattr(_mount.subprocess, "run", fake_run)
        assert fs.unmount("/um2") is True
        assert cmds[0][:2] == ["fusermount", "-u"]

    def test_mount_point_normalization(self, fake_exec):
        fs.mount("s3://bucket", "trailing/")
        assert fs.getMountPath("/trailing")
