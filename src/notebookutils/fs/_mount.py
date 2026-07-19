"""Process-safe POSIX mounting layer.

Concurrency safety across processes (e.g. co-scheduled Spark executors on a
shared host) is enforced with a POSIX ``fcntl`` file-lock protocol:

1. Acquire an exclusive ``flock`` on a lock file derived from a SHA-256 hash
   of the resolved local mount path (hashing avoids ``/tmp`` name collisions
   between distinct paths).
2. Inside the critical section, check ``os.path.ismount``: if already
   mounted, step over the FUSE launch (idempotency).
3. Otherwise translate the Global Registry payload + ``extraConfigs`` into an
   explicit CLI command and execute the FUSE daemon.

An on-disk JSON mount registry (guarded by its own lock) backs ``mounts()``,
``getMountPath()`` and ``unmount()`` across processes on the same host.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from notebookutils.fs import _registry
from notebookutils.fs._client import get_canonical_protocol
from notebookutils.fs._fileinfo import MountPointInfo

DEFAULT_MOUNT_TIMEOUT = 30  # seconds, per Fabric documentation


def _state_dir() -> str:
    base = os.environ.get(
        "NOTEBOOKUTILS_STATE_DIR",
        os.path.join(tempfile.gettempdir(), f"notebookutils-{os.getuid()}"),
    )
    os.makedirs(base, mode=0o700, exist_ok=True)
    return base


def _mount_base_dir() -> str:
    base = os.environ.get(
        "NOTEBOOKUTILS_MOUNT_BASE", os.path.join(_state_dir(), "mounts")
    )
    os.makedirs(base, exist_ok=True)
    return base


def _registry_path() -> str:
    return os.path.join(_state_dir(), "mounts.json")


def _lock_path_for(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return os.path.join(_state_dir(), f"lock_{digest}.lock")


@contextmanager
def _flock(lock_path: str):
    with open(lock_path, "w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


# ---------------------------------------------------------------------------
# Mount registry persistence
# ---------------------------------------------------------------------------

def _read_registry() -> Dict[str, Dict[str, Any]]:
    path = _registry_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _write_registry(data: Dict[str, Dict[str, Any]]) -> None:
    path = _registry_path()
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


@contextmanager
def _registry_transaction():
    with _flock(_lock_path_for("__mount_registry__")):
        data = _read_registry()
        yield data
        _write_registry(data)


# ---------------------------------------------------------------------------
# Mount point resolution
# ---------------------------------------------------------------------------

def _normalize_mount_point(mount_point: str) -> str:
    mount_point = mount_point.rstrip("/") or "/"
    if not mount_point.startswith("/"):
        mount_point = "/" + mount_point
    return mount_point


def _resolve_local_path(mount_point: str) -> str:
    """Resolve the actual local directory backing a logical mount point.

    Prefer mounting directly at ``mount_point``; if it cannot be created
    (e.g. unprivileged ``/test``), fall back to a per-user base directory.
    """
    try:
        os.makedirs(mount_point, exist_ok=True)
        if os.access(mount_point, os.W_OK):
            return mount_point
    except OSError:
        pass
    fallback = os.path.join(_mount_base_dir(), mount_point.lstrip("/"))
    os.makedirs(fallback, exist_ok=True)
    return fallback


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def mount(
    source: str,
    mount_point: str,
    extra_configs: Optional[Dict[str, Any]] = None,
) -> bool:
    """Mount a cloud storage location at a local POSIX path.

    Supported ``extra_configs`` keys (Fabric-compatible):

    - ``accountKey``: Azure storage account key (abfs/abfss only).
    - ``sasToken``: Azure SAS token (abfs/abfss only).
    - ``fileCacheTimeout``: local file cache timeout in seconds.
    - ``timeout``: mount operation timeout in seconds (default 30).
    """
    extra_configs = dict(extra_configs or {})
    protocol = get_canonical_protocol(source)
    mount_point = _normalize_mount_point(mount_point)
    local_path = _resolve_local_path(mount_point)

    with _flock(_lock_path_for(local_path)):
        # Critical section: evaluate filesystem status inside the safe window
        if os.path.ismount(local_path):
            _record_mount(mount_point, source, local_path, extra_configs)
            return True  # already handled by a neighboring process

        config = _registry.get_fsspec_options(protocol)
        mount_opts = _registry.get_mount_options(protocol)

        if protocol == "abfs":
            from notebookutils.fs._mount_azure import exec_blobfuse2

            exec_blobfuse2(source, local_path, config, mount_opts, extra_configs)
        elif protocol == "s3":
            from notebookutils.fs._mount_s3 import exec_mount_s3

            exec_mount_s3(source, local_path, config, mount_opts, extra_configs)
        elif protocol == "gcs":
            from notebookutils.fs._mount_gcs import exec_gcsfuse

            exec_gcsfuse(source, local_path, config, mount_opts, extra_configs)
        else:
            raise ValueError(
                f"Unsupported mount target protocol scheme: {protocol}"
            )

        _record_mount(mount_point, source, local_path, extra_configs)
        return True


def unmount(mount_point: str, extra_configs: Optional[Dict[str, Any]] = None) -> bool:
    """Unmount and remove a mount point previously created with :func:`mount`."""
    mount_point = _normalize_mount_point(mount_point)
    with _registry_transaction() as data:
        entry = data.get(mount_point)
    local_path = entry["localPath"] if entry else _resolve_local_path(mount_point)

    with _flock(_lock_path_for(local_path)):
        if os.path.ismount(local_path):
            _exec_unmount(local_path)

    with _registry_transaction() as data:
        data.pop(mount_point, None)
    return True


def mounts() -> List[MountPointInfo]:
    """List all existing mount points registered on this host."""
    result: List[MountPointInfo] = []
    with _registry_transaction() as data:
        stale = [
            mp for mp, e in data.items() if not os.path.ismount(e.get("localPath", ""))
        ]
        for mp in stale:
            data.pop(mp, None)
        for mp, entry in sorted(data.items()):
            result.append(
                MountPointInfo(
                    mountPoint=mp,
                    source=entry.get("source", ""),
                    localPath=entry.get("localPath", ""),
                    extraConfigs=entry.get("extraConfigs", {}),
                )
            )
    return result


def getMountPath(mount_point: str, scope: str = "") -> str:
    """Get the local file system path backing a mount point."""
    mount_point = _normalize_mount_point(mount_point)
    with _registry_transaction() as data:
        entry = data.get(mount_point)
    if entry is None:
        raise ValueError(f"Mount point not found: {mount_point}")
    return entry["localPath"]


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _record_mount(
    mount_point: str,
    source: str,
    local_path: str,
    extra_configs: Dict[str, Any],
) -> None:
    # Never persist raw credentials in the on-disk registry
    safe_configs = {
        k: v
        for k, v in extra_configs.items()
        if k not in ("accountKey", "sasToken")
    }
    with _registry_transaction() as data:
        data[mount_point] = {
            "source": source,
            "localPath": local_path,
            "extraConfigs": safe_configs,
        }


def _exec_unmount(local_path: str) -> None:
    timeout = DEFAULT_MOUNT_TIMEOUT
    for cmd in (["fusermount", "-u", local_path], ["umount", local_path]):
        try:
            subprocess.run(
                cmd,
                check=True,
                timeout=timeout,
                capture_output=True,
            )
            return
        except (FileNotFoundError, subprocess.CalledProcessError):
            continue
    raise RuntimeError(f"Failed to unmount {local_path}")
