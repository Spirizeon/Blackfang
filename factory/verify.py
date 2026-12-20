"""Proof / policy gate.

The gate is what makes the factory a gate rather than a generator. It fails
closed on:

  * an unknown op or an out-of-scope target (caught earlier by the schema)
  * a syscall footprint outside the recipe's allowlist
  * a size over budget
  * a predicted/observed trace mismatch
  * a Rattle verdict that is unproved, has open goals, or leans on an axiom
    outside the allowlist

Exit codes are the machine contract:
  0 ok · 1 proof failed · 2 trace mismatch · 3 axiom/policy violation
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from .ops import catalog_footprint
from .recipe import Recipe


@dataclass
class Issue:
    level: str  # "proof" | "trace" | "policy"
    code: str
    message: str


@dataclass
class Verdict:
    ok: bool
    exit_code: int
    issues: list[Issue] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "issues": [i.__dict__ for i in self.issues],
        }


_EXIT = {"proof": 1, "policy": 3, "trace": 2}


def _exit_for(issues: list[Issue]) -> int:
    for level in ("proof", "policy", "trace"):
        if any(i.level == level for i in issues):
            return _EXIT[level]
    return 0


def check(
    recipe: Recipe,
    bundle: Path,
    trace: dict | None = None,
    status: dict | None = None,
    axioms: list[str] | None = None,
) -> Verdict:
    issues: list[Issue] = []

    # 1. Declared ops vs allowlist.
    footprint = catalog_footprint(recipe.ops)
    allowed = recipe.constraints.allowed_syscalls
    if allowed is not None:
        extra = sorted(set(footprint) - set(allowed))
        if extra:
            issues.append(
                Issue("policy", "syscall-not-allowed", f"ops need {extra}, not in allowlist")
            )

    # 2. Size budget.
    elf = bundle / "payload.elf"
    if recipe.constraints.max_size is not None:
        if not elf.exists():
            issues.append(Issue("policy", "artifact-missing", "payload.elf is missing"))
        elif elf.stat().st_size > recipe.constraints.max_size:
            issues.append(
                Issue(
                    "policy",
                    "size-over-budget",
                    f"{elf.stat().st_size} > {recipe.constraints.max_size}",
                )
            )

    # 3. Trace agreement.
    if trace is not None:
        d = trace.get("diff")
        if d is not None:
            if d["unexpected"]:
                issues.append(
                    Issue("trace", "unexpected-syscalls", f"observed {d['unexpected']}")
                )
            if d["missing"]:
                issues.append(
                    Issue("trace", "missing-syscalls", f"predicted but not observed {d['missing']}")
                )
        sc = trace.get("static_check")
        if sc is not None:
            if sc["unexpected"]:
                issues.append(
                    Issue("trace", "static-unexpected", f"code contains {sc['unexpected']}")
                )
            if sc["missing"]:
                issues.append(
                    Issue("trace", "static-missing", f"code lacks {sc['missing']}")
                )

    # 4. Rattle verdict.
    if recipe.backend == "rattle":
        if status is None:
            issues.append(Issue("proof", "no-verdict", "rattle backend produced no status.json"))
        else:
            if not status.get("proved", False):
                issues.append(Issue("proof", "unproved", "status.proved is not true"))
            if status.get("open_goals", 0) != 0:
                issues.append(
                    Issue("proof", "open-goals", f"{status.get('open_goals')} goals open")
                )
        if axioms:
            allowed_ax = set(recipe.constraints.allow_axioms)
            bad = sorted(set(axioms) - allowed_ax)
            if bad:
                issues.append(Issue("policy", "axiom-not-allowed", f"axioms {bad}"))

    # 5. Artifact presence (non-size checks).
    if not elf.exists():
        issues.append(Issue("policy", "artifact-missing", "payload.elf is missing"))

    # 6. Bundle integrity, when a manifest is already present (post-build verify).
    manifest_path = bundle / "manifest.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            issues.append(Issue("policy", "manifest-corrupt", "manifest.json is not valid JSON"))
            manifest = {}
        for name, meta in manifest.get("files", {}).items():
            p = bundle / name
            if not p.exists():
                issues.append(Issue("policy", "bundle-missing", f"{name} listed in manifest is gone"))
                continue
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            if h != meta.get("sha256"):
                issues.append(Issue("policy", "bundle-tampered", f"{name} hash differs from manifest"))

    return Verdict(ok=not issues, exit_code=_exit_for(issues), issues=issues)


def load_status(bundle: Path) -> dict | None:
    p = bundle / "status.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def load_axioms(bundle: Path) -> list[str]:
    p = bundle / "verdict.axioms"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out
