"""Command-generation tests for the FUSE translator layers (mocked subprocess)."""

import os

import pytest

from notebookutils.fs import _mount_azure, _mount_gcs, _mount_s3


@pytest.fixture
def captured_run(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append({"cmd": cmd, "kwargs": kwargs})

        class R:
            returncode = 0

        return R()

    monkeypatch.setattr(_mount_s3.subprocess, "run", fake_run)
    monkeypatch.setattr(_mount_gcs.subprocess, "run", fake_run)
    monkeypatch.setattr(_mount_azure.subprocess, "run", fake_run)
    return calls


class TestMountS3:
    def test_basic_command(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3("s3://mybucket", str(tmp_path), {}, {}, {})
        cmd = captured_run[0]["cmd"]
        assert cmd[:3] == ["mount-s3", "mybucket", str(tmp_path)]
        assert "--allow-other" in cmd

    def test_prefix(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3("s3://b/some/prefix", str(tmp_path), {}, {}, {})
        cmd = captured_run[0]["cmd"]
        assert "--prefix" in cmd
        assert cmd[cmd.index("--prefix") + 1] == "some/prefix/"

    def test_explicit_keys_via_env(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3(
            "s3://b", str(tmp_path), {"key": "AK", "secret": "SK"}, {}, {}
        )
        env = captured_run[0]["kwargs"]["env"]
        assert env["AWS_ACCESS_KEY_ID"] == "AK"
        assert env["AWS_SECRET_ACCESS_KEY"] == "SK"

    def test_profile_and_anon(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3(
            "s3://b", str(tmp_path), {"profile": "dev", "anon": True}, {}, {}
        )
        cmd = captured_run[0]["cmd"]
        assert "--profile" in cmd and "dev" in cmd
        assert "--no-sign-request" in cmd

    def test_custom_endpoint(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3(
            "s3://b",
            str(tmp_path),
            {"client_kwargs": {"endpoint_url": "https://minio.local:9000"}},
            {},
            {},
        )
        cmd = captured_run[0]["cmd"]
        assert "--endpoint-url" in cmd
        assert "https://minio.local:9000" in cmd
        assert "--force-path-style" in cmd

    def test_mount_opts(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3(
            "s3://b",
            str(tmp_path),
            {},
            {"allow_other": False, "uid": 1000, "gid": 100, "read_only": True},
            {},
        )
        cmd = captured_run[0]["cmd"]
        assert "--allow-other" not in cmd
        assert "--allow-delete" not in cmd
        assert cmd[cmd.index("--uid") + 1] == "1000"

    def test_timeout_from_extra_configs(self, captured_run, tmp_path):
        _mount_s3.exec_mount_s3("s3://b", str(tmp_path), {}, {}, {"timeout": 99})
        assert captured_run[0]["kwargs"]["timeout"] == 99


class TestGcsfuse:
    def test_basic_command(self, captured_run, tmp_path, monkeypatch):
        monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
        _mount_gcs.exec_gcsfuse("gs://gbucket", str(tmp_path), {}, {}, {})
        cmd = captured_run[0]["cmd"]
        assert cmd[0] == "gcsfuse"
        assert cmd[-2:] == ["gbucket", str(tmp_path)]

    def test_key_file_from_env(self, captured_run, tmp_path, monkeypatch):
        key = tmp_path / "key.json"
        key.write_text("{}")
        monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(key))
        _mount_gcs.exec_gcsfuse("gs://gbucket", str(tmp_path), {}, {}, {})
        cmd = captured_run[0]["cmd"]
        assert "--key-file" in cmd and str(key) in cmd

    def test_only_dir_prefix(self, captured_run, tmp_path, monkeypatch):
        monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
        _mount_gcs.exec_gcsfuse("gs://gbucket/sub/dir", str(tmp_path), {}, {}, {})
        cmd = captured_run[0]["cmd"]
        assert cmd[cmd.index("--only-dir") + 1] == "sub/dir"

    def test_file_cache_timeout(self, captured_run, tmp_path, monkeypatch):
        monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
        _mount_gcs.exec_gcsfuse(
            "gs://gbucket", str(tmp_path), {}, {}, {"fileCacheTimeout": 0}
        )
        cmd = captured_run[0]["cmd"]
        assert "--stat-cache-ttl" in cmd and "0s" in cmd


class TestBlobfuse2:
    def _capture_config(self, monkeypatch, captured_run):
        """Snapshot the YAML config file content at subprocess.run time."""
        contents = {}
        original = captured_run

        def fake_run(cmd, **kwargs):
            cfg = [a for a in cmd if a.startswith("--config-file=")][0]
            path = cfg.split("=", 1)[1]
            with open(path) as f:
                contents["yaml"] = f.read()
            contents["mode"] = oct(os.stat(path).st_mode & 0o777)
            original.append({"cmd": cmd, "kwargs": kwargs})

            class R:
                returncode = 0

            return R()

        monkeypatch.setattr(_mount_azure.subprocess, "run", fake_run)
        return contents

    def test_account_key_auth(self, captured_run, tmp_path, monkeypatch):
        contents = self._capture_config(monkeypatch, captured_run)
        _mount_azure.exec_blobfuse2(
            "abfss://cont@acct.dfs.core.windows.net/pre",
            str(tmp_path),
            {},
            {},
            {"accountKey": "KEY123"},
            cache_dir=str(tmp_path / "cache"),
        )
        yaml = contents["yaml"]
        assert "account-name: acct" in yaml
        assert "container: cont" in yaml
        assert "mode: key" in yaml
        assert "account-key: KEY123" in yaml
        assert "subdirectory: pre" in yaml
        assert contents["mode"] == oct(0o600)

    def test_sas_token_auth(self, captured_run, tmp_path, monkeypatch):
        contents = self._capture_config(monkeypatch, captured_run)
        _mount_azure.exec_blobfuse2(
            "abfss://cont@acct.dfs.core.windows.net",
            str(tmp_path),
            {},
            {},
            {"sasToken": "sv=..."},
            cache_dir=str(tmp_path / "cache"),
        )
        assert "mode: sas" in contents["yaml"]
        assert "sas: sv=..." in contents["yaml"]

    def test_file_cache_timeout(self, captured_run, tmp_path, monkeypatch):
        contents = self._capture_config(monkeypatch, captured_run)
        _mount_azure.exec_blobfuse2(
            "abfss://cont@acct.dfs.core.windows.net",
            str(tmp_path),
            {},
            {},
            {"accountKey": "K", "fileCacheTimeout": 0},
            cache_dir=str(tmp_path / "cache"),
        )
        assert "timeout-sec: 0" in contents["yaml"]

    def test_config_file_removed_after_mount(self, captured_run, tmp_path, monkeypatch):
        contents = self._capture_config(monkeypatch, captured_run)
        _mount_azure.exec_blobfuse2(
            "abfss://cont@acct.dfs.core.windows.net",
            str(tmp_path),
            {},
            {},
            {"accountKey": "K"},
            cache_dir=str(tmp_path / "cache"),
        )
        cfg_arg = [a for a in captured_run[0]["cmd"] if a.startswith("--config-file=")][0]
        assert not os.path.exists(cfg_arg.split("=", 1)[1])

    def test_account_from_config(self, captured_run, tmp_path, monkeypatch):
        contents = self._capture_config(monkeypatch, captured_run)
        _mount_azure.exec_blobfuse2(
            "abfs://mycontainer/data",
            str(tmp_path),
            {"account_name": "cfgacct", "account_key": "CK"},
            {},
            {},
            cache_dir=str(tmp_path / "cache"),
        )
        assert "account-name: cfgacct" in contents["yaml"]
        assert "mode: key" in contents["yaml"]

    def test_missing_account_raises(self, tmp_path):
        with pytest.raises(ValueError, match="account name"):
            _mount_azure.exec_blobfuse2(
                "abfs://onlycontainer/p", str(tmp_path), {}, {}, {"accountKey": "K"}
            )
