"""Trace oracle.

Three views of a payload's syscall footprint:

* ``predicted``: what the recipe's ops say the payload must do, in op order.
  This is the spec the theorem is stated against.
* ``static``: what the disassembly actually contains (``mov $N, %eax`` /
  ``syscall``). Confirms the code asks for the predicted calls. Layout order,
  so only the set is meaningful.
* ``observed``: what the process actually did under strace. The model-vs-reality
  check.

Diffing predicted against observed is the cheap validation; diffing static
against predicted catches codegen drift.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .ops import SYSCALL_NUMBERS

_MOV_EAX = re.compile(r"\bmov\s+\$0x([0-9a-fA-F]+),%e?ax\b")
_STRACE_CALL = re.compile(r"^(?:\[pid\s+\d+\]\s+|\d+\s+)?([a-zA-Z_][a-zA-Z0-9_]*)\(")
_HARNESS_CALLS = {"execve", "execveat"}


class TraceError(Exception):
    pass


def _name(num: int) -> str:
    return SYSCALL_NUMBERS.get(num, f"syscall_{num}")


def static_syscalls(elf: Path) -> list[str]:
    objdump = shutil.which("objdump")
    if objdump is None:
        raise TraceError("objdump not found")
    proc = subprocess.run(
        [objdump, "-d", "--no-show-raw-insn", str(elf)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise TraceError(f"objdump failed: {proc.stderr}")
    pending: int | None = None
    calls: list[str] = []
    for line in proc.stdout.splitlines():
        m = _MOV_EAX.search(line)
        if m:
            pending = int(m.group(1), 16)
            continue
        if re.search(r"\bsyscall\b", line) and pending is not None:
            calls.append(_name(pending))
            pending = None
    return calls


def dynamic_syscalls(elf: Path, timeout: int = 15) -> list[str]:
    strace = shutil.which("strace")
    if strace is None:
        raise TraceError("strace not found")
    with tempfile.NamedTemporaryFile(prefix="factory-strace-", delete=False) as tmp:
        log = Path(tmp.name)
    try:
        subprocess.run(
            [strace, "-f", "-qq", "-e", "trace=network,process", "-o", str(log), str(elf)],
            capture_output=True,
            timeout=timeout,
        )
        calls: list[str] = []
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _STRACE_CALL.match(line.strip())
            if m and m.group(1) not in _HARNESS_CALLS:
                calls.append(m.group(1))
        return calls
    except subprocess.TimeoutExpired:
        raise TraceError(f"payload did not exit within {timeout}s")
    finally:
        log.unlink(missing_ok=True)


def normalize(calls: list[str]) -> dict:
    ordered: list[str] = []
    for c in calls:
        if not ordered or ordered[-1] != c:
            ordered.append(c)
    return {"ordered": ordered, "set": sorted(set(calls)), "count": len(calls)}


def diff(predicted: list[str], observed: list[str]) -> dict:
    p = normalize(predicted)
    o = normalize(observed)
    return {
        "predicted": p,
        "observed": o,
        "missing": sorted(set(p["set"]) - set(o["set"])),
        "unexpected": sorted(set(o["set"]) - set(p["set"])),
        "order_match": p["ordered"] == o["ordered"],
        "match": p["set"] == o["set"],
    }


def static_check(predicted: list[str], static: list[str]) -> dict:
    p = set(predicted)
    s = set(static)
    return {
        "missing": sorted(p - s),
        "unexpected": sorted(s - p),
        "match": p == s,
    }


def write_json(
    path: Path,
    predicted: list[str],
    observed: list[str] | None,
    static: list[str] | None = None,
) -> dict:
    payload: dict = {
        "predicted": normalize(predicted),
        "static": normalize(static) if static is not None else None,
        "observed": normalize(observed) if observed is not None else None,
        "diff": diff(predicted, observed) if observed is not None else None,
        "static_check": static_check(predicted, static) if static is not None else None,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload
