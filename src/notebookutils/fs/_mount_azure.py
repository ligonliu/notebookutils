"""FUSE execution layer for Azure Blob Storage / ADLS Gen2 via blobfuse2.

Because blobfuse2 cannot consume abstract Python credential classes, this
module unrolls the ``DefaultAzureCredential`` chain to discover which concrete
mechanism succeeds locally, then maps it onto an explicit blobfuse2 auth-type
(``spn``, ``azcli``, ``msi``, ``key``, ``sas``).
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from typing import Any, Dict, Optional, Tuple

from notebookutils.fs._mount import DEFAULT_MOUNT_TIMEOUT

logging.getLogger("azure.identity").setLevel(logging.ERROR)


def _parse_azure_source(source: str, config: Dict[str, Any]) -> Tuple[str, str, str]:
    """Return ``(account, container, prefix)`` from an abfs(s):// URL.

    Supports both ``abfss://container@account.dfs.core.windows.net/path`` and
    ``abfs://container/path`` (account from registry ``account_name``).
    """
    clean = source.split("://", 1)[1]
    if "@" in clean:
        container, _, host_and_path = clean.partition("@")
        host, _, prefix = host_and_path.partition("/")
        account = host.split(".", 1)[0]
    else:
        container, _, prefix = clean.partition("/")
        account = config.get("account_name", "")
    account = config.get("account_name") or account
    if not account:
        raise ValueError(
            "Cannot determine the Azure storage account name. Use the "
            "abfss://container@account.dfs.core.windows.net form or call "
            "configure('abfs', account_name=...)."
        )
    return account, container, prefix


def _resolve_auth(
    account: str, config: Dict[str, Any], extra_configs: Dict[str, Any]
) -> Tuple[str, Dict[str, str]]:
    """Resolve blobfuse2 auth mode + parameters.

    Priority: explicit extraConfigs (accountKey/sasToken) > explicit registry
    keys > DefaultAzureCredential chain unrolling.
    """
    if extra_configs.get("accountKey"):
        return "key", {"account-key": str(extra_configs["accountKey"])}
    if extra_configs.get("sasToken"):
        return "sas", {"sas": str(extra_configs["sasToken"])}
    if config.get("account_key"):
        return "key", {"account-key": str(config["account_key"])}
    if config.get("sas_token"):
        return "sas", {"sas": str(config["sas_token"])}

    auth_type = _unroll_credential_chain(account)
    params: Dict[str, str] = {}
    if auth_type == "spn":
        params = {
            "clientid": os.environ.get("AZURE_CLIENT_ID", ""),
            "clientsecret": os.environ.get("AZURE_CLIENT_SECRET", ""),
            "tenantid": os.environ.get("AZURE_TENANT_ID", ""),
        }
    return auth_type, params


def _unroll_credential_chain(account: str) -> str:
    """Probe the DefaultAzureCredential chain and map the first working
    sub-credential onto a blobfuse2 auth-type."""
    try:
        from azure.identity import DefaultAzureCredential
    except ImportError:
        return "msi"  # fallback guess without the SDK

    scope = f"https://{account}.dfs.core.windows.net/.default"
    try:
        cred = DefaultAzureCredential()
        for sub_cred in getattr(cred, "credentials", []):
            try:
                sub_cred.get_token(scope)
            except Exception:
                continue
            class_name = type(sub_cred).__name__
            if class_name == "EnvironmentCredential":
                return "spn"
            if class_name in ("AzureCliCredential", "AzureDeveloperCliCredential"):
                return "azcli"
            if class_name in ("ManagedIdentityCredential",):
                return "msi"
            return "msi"
    except Exception:
        pass
    return "msi"


def _build_yaml_config(
    account: str,
    container: str,
    prefix: str,
    mount_point: str,
    cache_dir: str,
    auth_type: str,
    auth_params: Dict[str, str],
    mount_opts: Dict[str, Any],
    extra_configs: Dict[str, Any],
) -> str:
    file_cache_timeout = int(
        extra_configs.get(
            "fileCacheTimeout", mount_opts.get("fileCacheTimeout", 120)
        )
    )
    allow_other = str(bool(mount_opts.get("allow_other", True))).lower()

    lines = [
        f"allow-other: {allow_other}",
        "components:",
        "  - libfuse",
        "  - file_cache",
        "  - attr_cache",
        "  - azstorage",
        "libfuse:",
        f"  mount-path: {mount_point}",
        "file_cache:",
        f"  path: {cache_dir}",
        f"  timeout-sec: {file_cache_timeout}",
        "azstorage:",
        "  type: adls",
        f"  account-name: {account}",
        f"  container: {container}",
        f"  mode: {auth_type}",
    ]
    if prefix:
        lines.append(f"  subdirectory: {prefix.rstrip('/')}")
    for key, value in auth_params.items():
        if value:
            lines.append(f"  {key}: {value}")
    return "\n".join(lines) + "\n"


def exec_blobfuse2(
    source: str,
    mount_point: str,
    config: Dict[str, Any],
    mount_opts: Dict[str, Any],
    extra_configs: Dict[str, Any],
    cache_dir: Optional[str] = None,
) -> None:
    account, container, prefix = _parse_azure_source(source, config)
    auth_type, auth_params = _resolve_auth(account, config, extra_configs)

    cache_dir = cache_dir or mount_opts.get("cache_path") or tempfile.mkdtemp(
        prefix=f"blobfuse_cache_{container}_"
    )
    os.makedirs(cache_dir, exist_ok=True)

    yaml_config = _build_yaml_config(
        account,
        container,
        prefix,
        mount_point,
        cache_dir,
        auth_type,
        auth_params,
        mount_opts,
        extra_configs,
    )

    fd, cfg_name = tempfile.mkstemp(suffix=".yaml", prefix="blobfuse2_cfg_")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as tmp:
            tmp.write(yaml_config)
        timeout = int(extra_configs.get("timeout", DEFAULT_MOUNT_TIMEOUT))
        subprocess.run(
            ["blobfuse2", "mount", mount_point, f"--config-file={cfg_name}"],
            check=True,
            timeout=timeout,
        )
    finally:
        if os.path.exists(cfg_name):
            os.remove(cfg_name)
