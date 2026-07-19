"""Shared helpers for opt-in integration tests.

Integration tests use the same environment credential chains as the official
cloud SDKs (boto3 default chain, DefaultAzureCredential, GCP Application
Default Credentials). Each module skips itself unless both credentials
resolve and the corresponding NBU_TEST_*_URL environment variable is set:

- ``NBU_TEST_S3_URL``   e.g. s3://my-test-bucket/notebookutils-ci
- ``NBU_TEST_ABFS_URL`` e.g. abfss://container@account.dfs.core.windows.net/ci
- ``NBU_TEST_GCS_URL``  e.g. gs://my-test-bucket/notebookutils-ci

Run with: ``pytest tests/integration -m s3`` (or azure / gcs / fuse).
"""

import os
import shutil
import uuid

import pytest


def require_env_url(var: str) -> str:
    url = os.environ.get(var)
    if not url:
        pytest.skip(f"{var} not set; skipping integration test")
    return url.rstrip("/")


def aws_chain_resolves() -> bool:
    try:
        import boto3

        return boto3.Session().get_credentials() is not None
    except Exception:
        return False


def azure_chain_resolves() -> bool:
    try:
        from azure.identity import DefaultAzureCredential

        DefaultAzureCredential().get_token("https://storage.azure.com/.default")
        return True
    except Exception:
        return False


def gcp_chain_resolves() -> bool:
    try:
        import google.auth

        google.auth.default()
        return True
    except Exception:
        return False


def has_binary(name: str) -> bool:
    return shutil.which(name) is not None


@pytest.fixture
def run_id():
    return uuid.uuid4().hex[:12]
