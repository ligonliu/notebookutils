"""notebookutils: platform-agnostic notebook utilities.

Provides :mod:`notebookutils.fs`, a Fabric/Synapse-compatible file system
utility module backed by ``fsspec`` (memory-space operations) and FUSE
binaries (POSIX mounting), usable on any local, VM, or Spark/K8s environment.
"""

import sys as _sys

from notebookutils import fs

__all__ = ["fs"]
__version__ = "0.1.0"

# Best-effort compatibility shim: after `import notebookutils`, legacy code
# using `import mssparkutils` / `mssparkutils.fs` also works within the same
# interpreter session.
_sys.modules.setdefault("mssparkutils", _sys.modules[__name__])
_sys.modules.setdefault("mssparkutils.fs", fs)
