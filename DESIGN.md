# Software Design Document: `notebookutils.fs` Implementation Blueprint

This design document establishes the technical specifications, architectural patterns, and execution blueprints for implementing a platform-agnostic `notebookutils.fs` library. This library emulates cloud native notebook utilities (such as Microsoft Fabric's `mssparkutils.fs` and Databricks' `dbutils.fs`) for arbitrary local, virtual machine (VM), and distributed Spark/Kubernetes (K8s) environments.

---

## 1. System Architecture & Component Mapping

The library relies on **Inversion of Control** and stateless execution backed by a stateful private context manager. It splits operations into two major runtime layers:

1. **Memory-Space Application Layer (Python Engine):** Implemented using `fsspec` (`s3fs`, `adlfs`, `gcsfs`) for standard Python data manipulations (`ls`, `cp`, `rm`, `put`, `get`). This layout ensures absolute compatibility with non-Spark environments such as pure Python environments, DuckDB, Polars, and StarRocks.
2. **Kernel-Space Operating System Layer (FUSE Mounting Engine):** Interacts natively with the host operating system via managed `subprocess` daemons using system binaries (`blobfuse2`, `mount-s3`, `gcsfuse`) to expose cloud objects as raw POSIX filesystems.

```
       +--------------------------------------------------------+
       |                  notebookutils.fs API                  |
       +--------------------------------------------------------+
                                   |
                  +----------------+----------------+
                  |                                 |
                  v                                 v
    +---------------------------+     +---------------------------+
    |    Python Memory Layer    |     |     POSIX Mount Layer     |
    +---------------------------+     +---------------------------+
    |   Uses fsspec Engine      |     |   Process-Safe Context    |
    |  (adlfs, s3fs, gcsfs)     |     |  (fcntl POSIX File Lock)  |
    +---------------------------+     +---------------------------+
                  |                                 |
                  v                                 v
     Cloud Storage (S3, ADLS, GS)      FUSE Binaries (mount-s3, etc.)

```

---

## 2. Core Data Structures & The Global Registry

To adhere to a strict **"no new arguments allowed"** constraint on standard public signatures (e.g., `ls(path: str)`), the library relies on an internal, thread-safe, session-level state engine called the **Global Registry**.

### Registry State Schema

The registry tracks two groups of parameters per protocol: `fsspec_options` (consumed by memory-space client wrappers) and `mount_options` (consumed during shell string generation).

```python
_fs_registry = {
    "s3": {
        "fsspec_options": {}, # Dictionary of direct kwargs passed to fsspec
        "mount_options": {}   # Extracted OS-specific tuning parameters (uid, gid, cache)
    },
    "abfs": {
        "fsspec_options": {},
        "mount_options": {}
    }
}
_fs_instances = {}  # Tracks active, instantiated fsspec filesystem cache objects

```

---

## 3. Credential Resolution & Chain Unrolling

The core paradigm is zero-configuration deployment: if a cloud vendor’s SDK can resolve credentials on the local host machine, `notebookutils.fs` must discover and adapt to them.

Because system-level FUSE binaries cannot consume abstract Python authentication classes, the internal resolution layer unrolls the native SDK credential chains before triggering a mount.

### Credential Translation Matrix

| Protocol | Resolved Python Class | Target FUSE Auth-Type | Source Data Extraction Mechanism |
| --- | --- | --- | --- |
| `abfs` / `abfss` | `EnvironmentCredential` | `spn` | Parses `AZURE_CLIENT_SECRET`, `CLIENT_ID`, `TENANT_ID` |
| `abfs` / `abfss` | `ManagedIdentityCredential` | `msi` | Verified via Token Request loop; uses system metadata endpoint |
| `abfs` / `abfss` | `AzureCliCredential` | `azcli` | Reads local file paths generated via `az login` |
| `s3` / `s3a` | Environment Variables | `env` | Captures `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` |
| `s3` / `s3a` | Shared Credentials File | `profile` | Extracts targeted `--profile` configuration strings |
| `s3` / `s3a` | Instance Profiles (IMDS) | `iam-role` | Queries local AWS link-local address `169.254.169.254` |
| `gcs` / `gs` | `ServiceAccountCredentials` | `key-file` | Resolves path from `GOOGLE_APPLICATION_CREDENTIALS` |
| `gcs` / `gs` | `ComputeEngineCredentials` | `metadata` | Handed directly to `gcsfuse` to look up via GCP metadata server |

---

## 4. Process-Safe POSIX Mounting Architecture

When executing within a multi-tenant, distributed Spark ecosystem, multiple tasks or executors may be co-scheduled on a single, shared OS machine. This architecture introduces race conditions and namespace collisions.

To enforce concurrency safety without altering user code or leaking Spark dependencies into the core package, `notebookutils.fs.mount` leverages a **POSIX File Locking (`fcntl`) protocol pattern**:

1. **Lock Acquisition:** A deterministic file handle (e.g., `/tmp/lock_mnt_target.lock`) is bound to the desired destination. The thread issues an exclusive `flock(fd, LOCK_EX)`.
2. **Idempotency Check:** Once inside the critical section, the process evaluates `os.path.ismount(mount_point)`.
3. **Execution Branch:** If the destination evaluates to `False`, the system translates the current Global Registry token payload into an explicit CLI command and executes it. If `True`, the execution cleanly steps over the FUSE shell initialization, avoiding a `mountpoint is not empty` crash.

```
[Executor 1] ----> Acquires fcntl Lock ----> ismount? No  ----> Launches FUSE Daemon ----> Releases Lock
[Executor 2] ----> Blocks on fcntl Lock --> (Waits...) ---> ismount? Yes ---> Skip Mount ----> Proceeds

```

---

## 5. Implementation Verification Plan

To verify correctness before deploying the library across clusters, ensure the code satisfies the following validation vectors:

### Test Case Verification Hierarchy

1. **Memory-Space Parity Test:** Assert that calling `fs.ls("s3://public-bucket")` returns identical outputs compared directly to an raw initialized `s3fs.S3FileSystem().ls()` object instance.
2. **Race Condition Emulation Test:** Spawn 10 concurrent OS processes using Python's `multiprocessing` package to execute `fs.mount()` on the *exact same local directory target simultaneously*. Verify that exactly 1 child process sets up the system FUSE daemon while the remaining 9 threads complete without errors.
3. **Cross-Cloud File Pipeline Bridge Test:** Assert that executing `fs.cp("s3://aws-source/file.csv", "abfss://azure-dest/file.csv")` cleanly pipelines data across cloud networks using local operational memory buffers without leaving lingering tracking files on disk.

---
