# Changelog

## 0.1.0 (2026-07-17)

Initial release.

- `notebookutils.fs` memory-space API backed by fsspec, with Fabric/mssparkutils-compatible signatures:
  `ls` (returns `FileInfo`), `mkdirs`, `cp` (streaming cross-cloud, no temp files), `fastcp` (azcopy with `cp` fallback),
  `mv`, `put` (write UTF-8 string), `head`, `append`, `rm`, `exists`, `getProperties`, `help`.
- POSIX mount layer: `mount`, `unmount`, `mounts` (returns `MountPointInfo`), `getMountPath`.
  - Process-safe via POSIX `fcntl` file locks with SHA-256-hashed lock names.
  - Idempotent: concurrent mounts of the same target launch exactly one FUSE daemon.
  - Persistent per-host mount registry (credentials are never persisted).
  - Fabric-compatible `extraConfigs`: `accountKey`, `sasToken`, `fileCacheTimeout`, `timeout`.
- FUSE backends: `mount-s3` (S3 & S3-compatible endpoints), `blobfuse2` (ADLS Gen2/Blob with
  DefaultAzureCredential chain unrolling to spn/azcli/msi/key/sas), `gcsfuse` (GCS with ADC).
- `configure(protocol, **kwargs)` to override environment credential discovery per protocol.
- Optional extras: `[s3]`, `[azure]`, `[gcs]`, `[all]`, `[dev]`.