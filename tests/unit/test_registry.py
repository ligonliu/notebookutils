"""Unit tests for the Global Registry and client resolution."""

import pytest

from notebookutils import fs
from notebookutils.fs import _registry
from notebookutils.fs._client import (
    get_canonical_protocol,
    get_fs_client,
    strip_protocol_for_local,
)


class TestProtocolParsing:
    @pytest.mark.parametrize(
        "path,expected",
        [
            ("s3://bucket/key", "s3"),
            ("s3a://bucket/key", "s3"),
            ("abfss://c@a.dfs.core.windows.net/p", "abfs"),
            ("abfs://c/p", "abfs"),
            ("gs://bucket/obj", "gcs"),
            ("gcs://bucket/obj", "gcs"),
            ("memory://x", "memory"),
            ("/local/path", "file"),
            ("file:///local/path", "file"),
            ("file:/local/path", "file"),
            ("relative/path", "file"),
        ],
    )
    def test_canonical_protocol(self, path, expected):
        assert get_canonical_protocol(path) == expected

    def test_strip_local(self):
        assert strip_protocol_for_local("file:///a/b") == "/a/b"
        assert strip_protocol_for_local("file:/a/b") == "/a/b"
        assert strip_protocol_for_local("/a/b") == "/a/b"


class TestConfigure:
    def test_configure_splits_mount_options(self):
        fs.configure("s3", key="AK", secret="SK", mount_options={"allow_other": False})
        assert _registry.get_fsspec_options("s3") == {"key": "AK", "secret": "SK"}
        assert _registry.get_mount_options("s3") == {"allow_other": False}

    def test_configure_normalizes_alias(self):
        fs.configure("s3a", anon=True)
        assert _registry.get_fsspec_options("s3") == {"anon": True}
        assert _registry.get_fsspec_options("s3a") == {"anon": True}

    def test_configure_invalidates_cache(self):
        client1 = get_fs_client("memory://x")
        assert _registry.get_cached_instance("memory") is client1
        fs.configure("memory")
        assert _registry.get_cached_instance("memory") is None

    def test_client_cached_after_first_use(self):
        c1 = get_fs_client("memory://x")
        c2 = get_fs_client("memory://y")
        assert c1 is c2

    def test_missing_backend_hint(self, monkeypatch):
        import fsspec

        def raise_import_error(protocol, **kw):
            raise ImportError("no gcsfs")

        monkeypatch.setattr(fsspec, "filesystem", raise_import_error)
        with pytest.raises(ImportError, match=r"notebookutils\[gcs\]"):
            get_fs_client("gs://bucket/x")
