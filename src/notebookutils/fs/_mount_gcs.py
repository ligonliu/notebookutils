"""FUSE execution layer for Google Cloud Storage via gcsfuse."""

from __future__ import annotations

import os
import subprocess
from typing import Any, Dict

from notebookutils.fs._mount import DEFAULT_MOUNT_TIMEOUT


def exec_gcsfuse(
    source: str,
    mount_point: str,
    config: Dict[str, Any],
    mount_opts: Dict[str, Any],
    extra_configs: Dict[str, Any],
) -> None:
    """Translate registry configuration into a ``gcsfuse`` CLI invocation.

    Credential resolution follows GCP Application Default Credentials:
    explicit key file (registry ``token`` or ``GOOGLE_APPLICATION_CREDENTIALS``)
    else the GCE metadata server, handled natively by gcsfuse.
    """
    remainder = source.split("://", 1)[1]
    bucket, _, prefix = remainder.partition("/")

    cmd = ["gcsfuse"]

    key_file = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or config.get("token")
    if key_file and isinstance(key_file, str) and os.path.exists(key_file):
        cmd.extend(["--key-file", key_file])

    if prefix:
        cmd.extend(["--only-dir", prefix.rstrip("/")])

    if mount_opts.get("allow_other", True):
        cmd.extend(["-o", "allow_other"])
    if "uid" in mount_opts:
        cmd.extend(["--uid", str(mount_opts["uid"])])
    if "gid" in mount_opts:
        cmd.extend(["--gid", str(mount_opts["gid"])])

    if "fileCacheTimeout" in extra_configs:
        ttl = int(extra_configs["fileCacheTimeout"])
        cmd.extend(["--stat-cache-ttl", f"{ttl}s", "--type-cache-ttl", f"{ttl}s"])

    cmd.extend([bucket, mount_point])

    timeout = int(extra_configs.get("timeout", DEFAULT_MOUNT_TIMEOUT))
    subprocess.run(cmd, check=True, timeout=timeout)
