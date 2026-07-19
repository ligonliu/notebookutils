"""Design verification 6.2: race condition emulation.

Spawn 10 concurrent OS processes executing ``fs.mount()`` on the exact same
local directory target simultaneously. Exactly 1 process must launch the FUSE
daemon; the remaining 9 must complete without errors.

A fake ``mount-s3`` binary logs each invocation and drops a marker file; a
patched ``os.path.ismount`` treats the marker as "mounted", emulating a real
FUSE mount becoming visible to all processes on the host.
"""

import multiprocessing
import os
import stat
import sys
import textwrap

MOUNT_TARGET = "/race_target"


def _worker(state_dir, mount_base, fake_bin_dir, marker_path, results, idx, barrier):
    os.environ["NOTEBOOKUTILS_STATE_DIR"] = state_dir
    os.environ["NOTEBOOKUTILS_MOUNT_BASE"] = mount_base
    os.environ["PATH"] = fake_bin_dir + os.pathsep + os.environ["PATH"]
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "src"))

    import os.path as osp

    real_ismount = osp.ismount

    def fake_ismount(path):
        if os.path.exists(marker_path):
            return True
        return real_ismount(path)

    osp.ismount = fake_ismount

    from notebookutils import fs

    try:
        barrier.wait(timeout=30)  # maximize contention
        ok = fs.mount(f"s3://race-bucket", MOUNT_TARGET)
        results[idx] = "ok" if ok else "returned-false"
    except Exception as exc:  # pragma: no cover
        results[idx] = f"error: {exc!r}"


def test_ten_process_mount_race(tmp_path):
    state_dir = str(tmp_path / "state")
    mount_base = str(tmp_path / "mnt")
    invocation_log = tmp_path / "invocations.log"
    marker_path = tmp_path / "mounted.marker"

    # Fake mount-s3 binary: logs its pid (O_APPEND atomic), creates marker.
    fake_bin_dir = tmp_path / "bin"
    fake_bin_dir.mkdir()
    fake_bin = fake_bin_dir / "mount-s3"
    fake_bin.write_text(
        textwrap.dedent(
            f"""\
            #!/bin/sh
            echo "invoked $$" >> "{invocation_log}"
            sleep 0.2
            touch "{marker_path}"
            exit 0
            """
        )
    )
    fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)

    ctx = multiprocessing.get_context("fork")
    n = 10
    manager = ctx.Manager()
    results = manager.dict()
    barrier = ctx.Barrier(n)

    procs = [
        ctx.Process(
            target=_worker,
            args=(
                state_dir,
                mount_base,
                str(fake_bin_dir),
                str(marker_path),
                results,
                i,
                barrier,
            ),
        )
        for i in range(n)
    ]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)
        assert not p.is_alive(), "worker deadlocked"

    # All 10 workers completed without errors
    assert len(results) == n
    assert all(v == "ok" for v in results.values()), dict(results)

    # Exactly 1 FUSE daemon launch occurred
    invocations = invocation_log.read_text().strip().splitlines()
    assert len(invocations) == 1, invocations
