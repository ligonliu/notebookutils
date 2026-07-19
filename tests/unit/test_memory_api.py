"""Unit tests for the memory-space API using local and in-memory filesystems."""

import os

import fsspec
import pytest

from notebookutils import fs
from notebookutils.fs import FileInfo


@pytest.fixture
def workdir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    (d / "a.txt").write_text("hello world")
    (d / "b.txt").write_text("second file content")
    sub = d / "sub"
    sub.mkdir()
    (sub / "c.txt").write_text("nested")
    return d


# ---------------------------------------------------------------------------
# ls
# ---------------------------------------------------------------------------

class TestLs:
    def test_returns_fileinfo_objects(self, workdir):
        entries = fs.ls(str(workdir))
        assert all(isinstance(e, FileInfo) for e in entries)
        names = sorted(e.name for e in entries)
        assert names == ["a.txt", "b.txt", "sub"]

    def test_fileinfo_attributes(self, workdir):
        entries = {e.name: e for e in fs.ls(str(workdir))}
        assert entries["a.txt"].isFile and not entries["a.txt"].isDir
        assert entries["sub"].isDir and not entries["sub"].isFile
        assert entries["a.txt"].size == len("hello world")
        assert entries["a.txt"].path.endswith("a.txt")

    def test_parity_with_raw_fsspec(self, workdir):
        """Design verification 6.1: parity with a raw fsspec client."""
        raw = fsspec.filesystem("file").ls(str(workdir))
        ours = [e.path for e in fs.ls(str(workdir))]
        assert sorted(os.path.normpath(p) for p in raw) == sorted(
            os.path.normpath(p) for p in ours
        )

    def test_file_url(self, workdir):
        entries = fs.ls(f"file://{workdir}")
        assert len(entries) == 3

    def test_memory_protocol_prefixes_path(self):
        mem = fsspec.filesystem("memory")
        mem.pipe_file("/mem_ls/x.bin", b"12345")
        entries = fs.ls("memory://mem_ls")
        assert entries[0].path.startswith("memory://")
        assert entries[0].size == 5


# ---------------------------------------------------------------------------
# mkdirs / exists / rm
# ---------------------------------------------------------------------------

class TestDirOps:
    def test_mkdirs_creates_parents(self, tmp_path):
        target = tmp_path / "x" / "y" / "z"
        assert fs.mkdirs(str(target)) is True
        assert target.is_dir()

    def test_mkdirs_idempotent(self, tmp_path):
        assert fs.mkdirs(str(tmp_path)) is True

    def test_exists(self, workdir):
        assert fs.exists(str(workdir / "a.txt")) is True
        assert fs.exists(str(workdir / "nope.txt")) is False

    def test_rm_file(self, workdir):
        assert fs.rm(str(workdir / "a.txt")) is True
        assert not (workdir / "a.txt").exists()

    def test_rm_dir_requires_recurse(self, workdir):
        with pytest.raises(Exception):
            fs.rm(str(workdir / "sub"))
        assert fs.rm(str(workdir / "sub"), recurse=True) is True
        assert not (workdir / "sub").exists()


# ---------------------------------------------------------------------------
# put / head / append (Fabric string semantics)
# ---------------------------------------------------------------------------

class TestPutHeadAppend:
    def test_put_writes_string(self, tmp_path):
        target = tmp_path / "out.txt"
        assert fs.put(str(target), "héllo") is True
        assert target.read_text(encoding="utf-8") == "héllo"

    def test_put_no_overwrite_raises(self, tmp_path):
        target = tmp_path / "out.txt"
        fs.put(str(target), "one")
        with pytest.raises(FileExistsError):
            fs.put(str(target), "two")
        assert fs.put(str(target), "two", overwrite=True) is True
        assert target.read_text() == "two"

    def test_put_creates_parent_dirs(self, tmp_path):
        target = tmp_path / "deep" / "dir" / "out.txt"
        assert fs.put(str(target), "data") is True
        assert target.read_text() == "data"

    def test_head_default_and_limited(self, tmp_path):
        target = tmp_path / "big.txt"
        target.write_text("x" * 200000)
        assert len(fs.head(str(target))) == 1024 * 100
        assert fs.head(str(target), 10) == "x" * 10

    def test_head_utf8(self, tmp_path):
        target = tmp_path / "u.txt"
        fs.put(str(target), "日本語テキスト")
        assert fs.head(str(target)) == "日本語テキスト"

    def test_append_local(self, tmp_path):
        target = tmp_path / "log.txt"
        fs.put(str(target), "line1\n")
        assert fs.append(str(target), "line2\n") is True
        assert target.read_text() == "line1\nline2\n"

    def test_append_missing_requires_flag(self, tmp_path):
        target = tmp_path / "new.txt"
        with pytest.raises(FileNotFoundError):
            fs.append(str(target), "data")
        assert fs.append(str(target), "data", createFileIfNotExists=True) is True
        assert target.read_text() == "data"

    def test_append_on_object_store(self):
        fs.put("memory://append_test/f.txt", "a")
        fs.append("memory://append_test/f.txt", "b")
        assert fs.head("memory://append_test/f.txt") == "ab"


# ---------------------------------------------------------------------------
# cp / mv
# ---------------------------------------------------------------------------

class TestCp:
    def test_cp_file_same_fs(self, workdir, tmp_path):
        dest = tmp_path / "copy.txt"
        assert fs.cp(str(workdir / "a.txt"), str(dest)) is True
        assert dest.read_text() == "hello world"

    def test_cp_dir_requires_recurse(self, workdir, tmp_path):
        with pytest.raises(IsADirectoryError):
            fs.cp(str(workdir), str(tmp_path / "copydir"))

    def test_cp_dir_recursive(self, workdir, tmp_path):
        dest = tmp_path / "copydir"
        assert fs.cp(str(workdir), str(dest), recurse=True) is True
        assert (dest / "a.txt").exists()
        assert (dest / "sub" / "c.txt").read_text() == "nested"

    def test_cp_cross_protocol_file(self, workdir):
        """Design verification 6.3: cross-provider bridge."""
        assert fs.cp(str(workdir / "a.txt"), "memory://bridge/a.txt") is True
        assert fs.head("memory://bridge/a.txt") == "hello world"

    def test_cp_cross_protocol_back(self, tmp_path):
        fs.put("memory://bridge2/src.txt", "roundtrip")
        dest = tmp_path / "back.txt"
        assert fs.cp("memory://bridge2/src.txt", str(dest)) is True
        assert dest.read_text() == "roundtrip"

    def test_cp_cross_protocol_recursive(self, workdir):
        assert fs.cp(str(workdir), "memory://bridge3/data", recurse=True) is True
        assert fs.head("memory://bridge3/data/sub/c.txt") == "nested"

    def test_cp_cross_protocol_leaves_no_temp_files(self, workdir, tmp_path, monkeypatch):
        """Design verification 6.3: no lingering files on local disk."""
        import tempfile as _tempfile

        probe = tmp_path / "probe_tmp"
        probe.mkdir()
        monkeypatch.setattr(_tempfile, "gettempdir", lambda: str(probe))
        monkeypatch.setenv("TMPDIR", str(probe))
        fs.cp(str(workdir / "b.txt"), "memory://bridge4/b.txt")
        assert list(probe.iterdir()) == []


class TestFastcp:
    def test_fastcp_falls_back_without_azcopy(self, workdir, tmp_path, monkeypatch):
        import shutil as _shutil

        monkeypatch.setattr(_shutil, "which", lambda name: None)
        dest = tmp_path / "fast.txt"
        assert fs.fastcp(str(workdir / "a.txt"), str(dest), recurse=False) is True
        assert dest.read_text() == "hello world"

    def test_fastcp_invokes_azcopy_for_azure(self, monkeypatch):
        import shutil as _shutil

        calls = {}

        class FakeResult:
            returncode = 0
            stderr = ""

        def fake_run(cmd, **kwargs):
            calls["cmd"] = cmd
            return FakeResult()

        monkeypatch.setattr(_shutil, "which", lambda name: "/usr/bin/azcopy")
        monkeypatch.setattr("notebookutils.fs.subprocess.run", fake_run)
        assert fs.fastcp(
            "abfss://cont@acct.dfs.core.windows.net/src",
            "abfss://cont@acct.dfs.core.windows.net/dst",
        )
        assert calls["cmd"][0] == "/usr/bin/azcopy"
        assert calls["cmd"][1] == "copy"
        assert "--recursive" in calls["cmd"]
        assert "https://acct.blob.core.windows.net/cont/src" in calls["cmd"]


class TestMv:
    def test_mv_file(self, workdir, tmp_path):
        dest = tmp_path / "moved.txt"
        assert fs.mv(str(workdir / "a.txt"), str(dest)) is True
        assert dest.read_text() == "hello world"
        assert not (workdir / "a.txt").exists()

    def test_mv_no_overwrite_raises(self, workdir, tmp_path):
        dest = tmp_path / "dst.txt"
        dest.write_text("old")
        with pytest.raises(FileExistsError):
            fs.mv(str(workdir / "a.txt"), str(dest))
        assert fs.mv(str(workdir / "a.txt"), str(dest), overwrite=True) is True
        assert dest.read_text() == "hello world"

    def test_mv_missing_parent_requires_create_path(self, workdir, tmp_path):
        dest = tmp_path / "nodir" / "moved.txt"
        with pytest.raises(FileNotFoundError):
            fs.mv(str(workdir / "a.txt"), str(dest))
        assert fs.mv(str(workdir / "a.txt"), str(dest), create_path=True) is True
        assert dest.read_text() == "hello world"

    def test_mv_cross_protocol(self, workdir):
        assert fs.mv(str(workdir / "b.txt"), "memory://mv_test/b.txt") is True
        assert fs.head("memory://mv_test/b.txt") == "second file content"
        assert not (workdir / "b.txt").exists()

    def test_mv_directory(self, workdir, tmp_path):
        dest = tmp_path / "moved_dir"
        assert fs.mv(str(workdir / "sub"), str(dest)) is True
        assert (dest / "c.txt").read_text() == "nested"
        assert not (workdir / "sub").exists()


# ---------------------------------------------------------------------------
# getProperties / help
# ---------------------------------------------------------------------------

class TestMisc:
    def test_get_properties(self, workdir):
        props = fs.getProperties(str(workdir / "a.txt"))
        assert props["size"] == len("hello world")
        assert props["type"] == "file"

    def test_help_prints_all(self, capsys):
        fs.help()
        out = capsys.readouterr().out
        for method in ("ls", "mkdirs", "cp", "fastcp", "mv", "put", "head",
                       "append", "rm", "exists", "getProperties", "mount",
                       "unmount", "mounts", "getMountPath"):
            assert method in out

    def test_help_single_method(self, capsys):
        fs.help("head")
        out = capsys.readouterr().out
        assert "max_bytes" in out
