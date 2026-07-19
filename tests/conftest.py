import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    """Isolate registry/mount state per test."""
    from notebookutils.fs import _registry

    monkeypatch.setenv("NOTEBOOKUTILS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("NOTEBOOKUTILS_MOUNT_BASE", str(tmp_path / "mnt"))
    _registry.reset()
    yield
    _registry.reset()
