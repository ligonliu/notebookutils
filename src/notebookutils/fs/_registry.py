"""Thread-safe Global Registry for per-protocol configuration.

The registry tracks two groups of parameters per protocol:

- ``fsspec_options``: kwargs passed directly to ``fsspec.filesystem()``
  (memory-space client wrappers).
- ``mount_options``: OS-specific tuning parameters consumed during FUSE
  mount command generation (uid, gid, cache settings, allow_other, ...).
"""

from __future__ import annotations

import threading
from typing import Any, Dict

_lock = threading.RLock()

_fs_registry: Dict[str, Dict[str, Any]] = {}
_fs_instances: Dict[str, Any] = {}


def configure(protocol: str, **kwargs: Any) -> None:
    """Explicit setup interface to override environment discovery.

    Strips out system-level mount configurations (``mount_options``) from
    pure fsspec parameters. Invalidates any cached fsspec client instance
    for the protocol.

    Example::

        notebookutils.fs.configure("s3", key="AKIA...", secret="...",
                                   mount_options={"allow_other": False})
    """
    protocol = normalize_protocol(protocol)
    mount_options = kwargs.pop("mount_options", {})
    with _lock:
        _fs_registry[protocol] = {
            "fsspec_options": dict(kwargs),
            "mount_options": dict(mount_options),
        }
        _fs_instances.pop(protocol, None)


def normalize_protocol(protocol: str) -> str:
    """Collapse protocol aliases to their canonical fsspec name."""
    aliases = {
        "s3a": "s3",
        "s3n": "s3",
        "abfss": "abfs",
        "adl": "abfs",
        "gs": "gcs",
        "": "file",
        "local": "file",
    }
    return aliases.get(protocol, protocol)


def get_fsspec_options(protocol: str) -> Dict[str, Any]:
    with _lock:
        return dict(
            _fs_registry.get(normalize_protocol(protocol), {}).get("fsspec_options", {})
        )


def get_mount_options(protocol: str) -> Dict[str, Any]:
    with _lock:
        return dict(
            _fs_registry.get(normalize_protocol(protocol), {}).get("mount_options", {})
        )


def get_cached_instance(protocol: str) -> Any:
    with _lock:
        return _fs_instances.get(normalize_protocol(protocol))


def set_cached_instance(protocol: str, instance: Any) -> None:
    with _lock:
        _fs_instances[normalize_protocol(protocol)] = instance


def reset() -> None:
    """Clear all configuration and cached clients (mainly for tests)."""
    with _lock:
        _fs_registry.clear()
        _fs_instances.clear()
