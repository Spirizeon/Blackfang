"""Recipe schema, loading and validation.

Recipes are the portable, reviewable unit of the factory. JSON is canonical;
YAML is accepted only when PyYAML is installed.
"""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ops import OPS, known_syscalls

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
BACKENDS = ("c", "rattle", "null")


@dataclass
class Target:
    arch: str = "x86_64"
    os: str = "linux"
    libc: str = "none"


@dataclass
class Constraints:
    allowed_syscalls: list[str] | None = None
    max_size: int | None = None
    allow_axioms: list[str] = field(default_factory=list)


@dataclass
class Recipe:
    name: str
    backend: str
    target: Target
    payload: dict[str, Any]
    ops: list[str]
    constraints: Constraints

    @property
    def beacon(self) -> bytes:
        data = self.payload.get("beacon", "")
        if isinstance(data, str):
            return data.encode("utf-8")
        raise ValueError("payload.beacon must be a string")


class RecipeError(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _require(obj: dict, key: str, where: str, errors: list[str]) -> Any:
    if key not in obj:
        errors.append(f"{where}: missing required key '{key}'")
        return None
    return obj[key]


def from_dict(data: dict[str, Any]) -> Recipe:
    errors: list[str] = []
    if not isinstance(data, dict):
        raise RecipeError(["recipe root must be an object"])

    name = _require(data, "name", "recipe", errors)
    if name is not None and (not isinstance(name, str) or not NAME_RE.match(name)):
        errors.append("recipe.name must match ^[a-z0-9][a-z0-9_-]{0,63}$")

    backend = data.get("backend", "c")
    if backend not in BACKENDS:
        errors.append(f"recipe.backend must be one of {BACKENDS}")

    raw_target = data.get("target", {})
    if not isinstance(raw_target, dict):
        errors.append("recipe.target must be an object")
        raw_target = {}
    target = Target(
        arch=raw_target.get("arch", "x86_64"),
        os=raw_target.get("os", "linux"),
        libc=raw_target.get("libc", "none"),
    )
    if target.arch != "x86_64":
        errors.append("target.arch: the factory only targets x86_64")
    if target.os != "linux":
        errors.append("target.os: the factory only targets linux")
    if target.libc != "none":
        errors.append("target.libc: only 'none' (static, libc-free) is supported")

    payload = data.get("payload", {})
    if not isinstance(payload, dict):
        errors.append("recipe.payload must be an object")
        payload = {}

    ops = data.get("ops")
    if not isinstance(ops, list) or not ops:
        errors.append("recipe.ops must be a non-empty list")
        ops = []
    for op in ops:
        if op not in OPS:
            errors.append(f"recipe.ops: unknown op '{op}' (known: {sorted(OPS)})")

    raw_c = data.get("constraints", {})
    if not isinstance(raw_c, dict):
        errors.append("recipe.constraints must be an object")
        raw_c = {}
    allowed = raw_c.get("allowed_syscalls")
    if allowed is not None:
        if not isinstance(allowed, list) or not all(isinstance(s, str) for s in allowed):
            errors.append("constraints.allowed_syscalls must be a list of strings")
            allowed = None
        else:
            unknown = sorted(set(allowed) - known_syscalls())
            if unknown:
                errors.append(f"constraints.allowed_syscalls: unknown syscalls {unknown}")
    max_size = raw_c.get("max_size")
    if max_size is not None and (not isinstance(max_size, int) or max_size <= 0):
        errors.append("constraints.max_size must be a positive integer")
    allow_axioms = raw_c.get("allow_axioms", [])
    if not isinstance(allow_axioms, list) or not all(isinstance(a, str) for a in allow_axioms):
        errors.append("constraints.allow_axioms must be a list of strings")
        allow_axioms = []

    # Payload checks depend on which ops are present.
    if "connect" in ops:
        host = payload.get("host")
        port = payload.get("port")
        if not isinstance(host, str):
            errors.append("payload.host is required for connect (IPv4 string)")
        else:
            try:
                ipaddress.IPv4Address(host)
            except ValueError:
                errors.append(f"payload.host is not a valid IPv4 address: {host!r}")
        if not isinstance(port, int) or not (1 <= port <= 65535):
            errors.append("payload.port is required for connect (1..65535)")
    if "send" in ops and not isinstance(payload.get("beacon", ""), str):
        errors.append("payload.beacon must be a string when send is present")
    if "recv" in ops:
        mx = payload.get("recv_bytes", 64)
        if not isinstance(mx, int) or not (1 <= mx <= 65536):
            errors.append("payload.recv_bytes must be an integer in 1..65536")
    if "sleep" in ops:
        secs = payload.get("sleep_seconds", 0)
        if not isinstance(secs, int) or not (0 <= secs <= 86400):
            errors.append("payload.sleep_seconds must be an integer in 0..86400")

    if errors:
        raise RecipeError(errors)

    return Recipe(
        name=name,
        backend=backend,
        target=target,
        payload=payload,
        ops=list(ops),
        constraints=Constraints(
            allowed_syscalls=allowed,
            max_size=max_size,
            allow_axioms=allow_axioms,
        ),
    )


def load(path: str | Path) -> Recipe:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix == ".json":
        return from_dict(json.loads(text))
    if p.suffix in (".yaml", ".yml"):
        try:
            import yaml  # type: ignore
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise RecipeError(
                ["YAML recipes need PyYAML; use .json or install pyyaml"]
            ) from exc
        return from_dict(yaml.safe_load(text))
    raise RecipeError([f"unsupported recipe extension: {p.suffix}"])
