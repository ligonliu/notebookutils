"""Protocol parsing and fsspec client resolution."""

from __future__ import annotations

from typing import Any, Tuple

from notebookutils.fs import _registry

# Maps canonical protocol -> (pip extra, backend package) for error messages.
_BACKEND_HINTS = {
    "s3": ("s3", "s3fs"),
    "abfs": ("azure", "adlfs"),
    "az": ("azure", "adlfs"),
    "gcs": ("gcs", "gcsfs"),
}


def get_protocol(path: str) -> str:
    """Extract the raw protocol scheme from a path (without normalizing)."""
    if "://" in path:
        return path.split("://", 1)[0]
    if path.startswith("file:"):
        return "file"
    return "file"


def get_canonical_protocol(path: str) -> str:
    return _registry.normalize_protocol(get_protocol(path))


def strip_protocol_for_local(path: str) -> str:
    """For ``file:`` URLs return the plain OS path; otherwise return as-is."""
    if path.startswith("file://"):
        return path[len("file://") :] or "/"
    if path.startswith("file:"):
        return path[len("file:") :]
    return path


def get_fs_client(path: str) -> Any:
    """Resolve and instantiate the proper fsspec storage client wrapper."""
    import fsspec

    protocol = get_canonical_protocol(path)
    cached = _registry.get_cached_instance(protocol)
    if cached is not None:
        return cached

    config = _registry.get_fsspec_options(protocol)
    try:
        instance = fsspec.filesystem(protocol, **config)
    except ImportError as exc:
        extra, pkg = _BACKEND_HINTS.get(protocol, (None, None))
        if extra:
            raise ImportError(
                f"The '{protocol}' protocol requires the '{pkg}' package. "
                f"Install it with: pip install notebookutils[{extra}]"
            ) from exc
        raise
    _registry.set_cached_instance(protocol, instance)
    return instance


def get_fs_and_path(path: str) -> Tuple[Any, str]:
    """Return ``(fsspec_filesystem, backend_native_path)`` for a user path."""
    fs = get_fs_client(path)
    if get_canonical_protocol(path) == "file":
        return fs, strip_protocol_for_local(path)
    return fs, path
