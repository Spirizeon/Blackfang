"""Blackfang op catalog: the contract surface of the payload factory.

Every recipe verb maps to one op. An op declares the syscalls it is allowed to
emit (the footprint the theorem must cover), its argument schema, the Rattle
function that implements it, and a one-line summary.

Adding an op means: add it here, implement it in
``crates/payload_factory/src/ops.rt`` with a Hoare-triple contract, prove it,
and add the C reference emitter in ``backend_c.py``. The catalog is the single
source of truth shared by the CLI, the verifier and the agent skill.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Op:
    name: str
    syscalls: tuple[str, ...]
    args: dict[str, str]
    rattle: str
    summary: str


OPS: dict[str, Op] = {
    "connect": Op(
        name="connect",
        syscalls=("socket", "connect"),
        args={"host": "ipv4", "port": "u16"},
        rattle="op_connect",
        summary="Open a TCP socket and connect to host:port.",
    ),
    "send": Op(
        name="send",
        syscalls=("sendto",),
        args={"data": "bytes"},
        rattle="op_send",
        summary="Send the beacon bytes on the connected socket.",
    ),
    "recv": Op(
        name="recv",
        syscalls=("recvfrom",),
        args={"max": "u32"},
        rattle="op_recv",
        summary="Read up to max bytes from the connected socket.",
    ),
    "sleep": Op(
        name="sleep",
        syscalls=("nanosleep",),
        args={"seconds": "u32"},
        rattle="op_sleep",
        summary="Sleep for the given number of seconds.",
    ),
    "exit": Op(
        name="exit",
        syscalls=("exit_group",),
        args={"code": "u8"},
        rattle="op_exit",
        summary="Terminate the process with the given status.",
    ),
}


# x86-64 Linux syscall numbers used by the catalog. Kept here so the static
# trace extractor and the Rattle spec agree on one table.
SYSCALL_NUMBERS: dict[int, str] = {
    0: "read",
    1: "write",
    2: "open",
    3: "close",
    9: "mmap",
    10: "mprotect",
    11: "munmap",
    35: "nanosleep",
    39: "getpid",
    41: "socket",
    42: "connect",
    43: "accept",
    44: "sendto",
    45: "recvfrom",
    46: "sendmsg",
    47: "recvmsg",
    48: "shutdown",
    49: "bind",
    50: "listen",
    56: "clone",
    57: "fork",
    58: "vfork",
    59: "execve",
    60: "exit",
    62: "kill",
    101: "ptrace",
    230: "clock_nanosleep",
    231: "exit_group",
}


def known_syscalls() -> set[str]:
    return set(SYSCALL_NUMBERS.values())


def catalog_footprint(ops: list[str]) -> list[str]:
    """Ordered, de-duplicated syscall footprint implied by a recipe's ops."""
    seen: list[str] = []
    for name in ops:
        op = OPS.get(name)
        if op is None:
            continue
        for sc in op.syscalls:
            if sc not in seen:
                seen.append(sc)
    return seen
