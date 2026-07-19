"""FileInfo and MountPointInfo data structures (Fabric-compatible)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class FileInfo:
    """Describes a file system entry, mirroring Fabric's notebookutils.

    Attributes match the Fabric usage pattern::

        for f in notebookutils.fs.ls(path):
            print(f.name, f.isDir, f.isFile, f.path, f.size)
    """

    path: str
    name: str
    size: int
    isDir: bool
    modifyTime: Optional[int] = None

    @property
    def isFile(self) -> bool:
        return not self.isDir

    def __repr__(self) -> str:  # compact, notebook-friendly
        kind = "dir" if self.isDir else "file"
        return f"FileInfo(path={self.path!r}, name={self.name!r}, size={self.size}, {kind})"


@dataclass(frozen=True)
class MountPointInfo:
    """Describes an active mount point, mirroring Fabric's ``mounts()`` output."""

    mountPoint: str
    source: str
    localPath: str
    extraConfigs: Dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:
        return (
            f"MountPointInfo(mountPoint={self.mountPoint!r}, "
            f"source={self.source!r}, localPath={self.localPath!r})"
        )
