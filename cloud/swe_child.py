"""Run inside a disposable Linux HF worker. Fail closed before executing the model command."""

import ctypes
import os
import resource
import sys
from pathlib import Path


def main() -> None:
    root, command = sys.argv[1:]
    if not Path(root, "work").is_dir():
        raise ValueError("Missing task filesystem")
    sec = ctypes.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = ctypes.c_void_p
    ctx = ctypes.c_void_p(sec.seccomp_init(0x7FFF0000))
    if not ctx.value:
        raise RuntimeError("Cannot initialize syscall filter")
    for name in (
        b"socket",
        b"socketpair",
        b"connect",
        b"ptrace",
        b"process_vm_readv",
        b"process_vm_writev",
        b"io_uring_setup",
        b"setsid",
        b"setpgid",
        b"unshare",
        b"setns",
        b"mount",
        b"kill",
        b"pidfd_open",
    ):
        nr = sec.seccomp_syscall_resolve_name(name)
        if nr < 0 or sec.seccomp_rule_add(ctx, 0x50001, nr, 0):
            raise RuntimeError("Cannot install syscall rule")
    for key, value in [
        (resource.RLIMIT_NPROC, 64),
        (resource.RLIMIT_FSIZE, 32 << 20),
        (resource.RLIMIT_AS, 2 << 30),
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_CPU, 25),
    ]:
        resource.setrlimit(key, (value, value))
    os.chroot(root)
    os.chdir("/work")
    os.setgroups([])
    os.setgid(65534)
    os.setuid(65534)
    if os.getuid() != 65534 or sec.seccomp_load(ctx):
        raise RuntimeError("Cannot isolate worker")
    os.execve(
        "/bin/bash",
        ["bash", "-c", command],
        dict(
            PATH="/usr/local/bin:/usr/bin:/bin",
            HOME="/work",
            PYTHONPATH="/packages:/extras",
            LD_LIBRARY_PATH="/usr/local/lib",
            LANG="C.UTF-8",
            OPENBLAS_NUM_THREADS="1",
        ),
    )


if __name__ == "__main__":
    main()
