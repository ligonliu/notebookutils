"""FUSE execution layer for Amazon S3 (and S3-compatible) via mount-s3."""

from __future__ import annotations

import os
import subprocess
from typing import Any, Dict

from notebookutils.fs._mount import DEFAULT_MOUNT_TIMEOUT


def exec_mount_s3(
    source: str,
    mount_point: str,
    config: Dict[str, Any],
    mount_opts: Dict[str, Any],
    extra_configs: Dict[str, Any],
) -> None:
    """Translate registry configuration into a ``mount-s3`` CLI invocation.

    Credential resolution mirrors the AWS default chain: explicit registry
    keys > profile > environment variables > IMDS instance profile (handled
    natively by mount-s3).
    """
    remainder = source.split("://", 1)[1]
    bucket, _, prefix = remainder.partition("/")

    cmd = ["mount-s3", bucket, mount_point]
    env = os.environ.copy()

    if prefix:
        prefix = prefix.rstrip("/") + "/"
        cmd.extend(["--prefix", prefix])

    if "profile" in config:
        cmd.extend(["--profile", str(config["profile"])])
    if config.get("anon", False):
        cmd.append("--no-sign-request")
    if "key" in config and "secret" in config:
        env["AWS_ACCESS_KEY_ID"] = str(config["key"])
        env["AWS_SECRET_ACCESS_KEY"] = str(config["secret"])
        if config.get("token"):
            env["AWS_SESSION_TOKEN"] = str(config["token"])

    # Custom / S3-compatible endpoints (OVH, Hetzner, DigitalOcean, MinIO...)
    endpoint = config.get("endpoint_url") or (
        config.get("client_kwargs", {}) or {}
    ).get("endpoint_url")
    if endpoint:
        cmd.extend(["--endpoint-url", str(endpoint)])
        cmd.append("--force-path-style")

    region = config.get("region") or (config.get("client_kwargs", {}) or {}).get(
        "region_name"
    )
    if region:
        cmd.extend(["--region", str(region)])

    # OS-level mount tuning
    if mount_opts.get("allow_other", True):
        cmd.append("--allow-other")
    if "uid" in mount_opts:
        cmd.extend(["--uid", str(mount_opts["uid"])])
    if "gid" in mount_opts:
        cmd.extend(["--gid", str(mount_opts["gid"])])
    if not mount_opts.get("read_only", False):
        cmd.append("--allow-delete")

    timeout = int(extra_configs.get("timeout", DEFAULT_MOUNT_TIMEOUT))
    subprocess.run(cmd, env=env, check=True, timeout=timeout)
