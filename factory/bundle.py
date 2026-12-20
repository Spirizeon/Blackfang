"""Artifact bundle writer.

The bundle is the universal output contract. Every adapter (CLI, SDK, MCP,
skill) consumes this directory, so no harness needs to understand Rattle.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .ops import OPS
from .recipe import Recipe
from .verify import Verdict

BUNDLE_VERSION = 1


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_blob(elf: Path, blob: Path) -> bool:
    """Extract .text as a convenience blob. Position-dependent by construction."""
    objcopy = shutil.which("objcopy")
    if objcopy is None:
        return False
    proc = subprocess.run(
        [objcopy, "-O", "binary", "--only-section=.text", str(elf), str(blob)],
        capture_output=True,
        text=True,
    )
    return proc.returncode == 0


def _theorem_text(recipe: Recipe, status: dict | None) -> str:
    footprint = ", ".join(sc for op in recipe.ops for sc in OPS[op].syscalls)
    lines = [
        f"BEHAVES {recipe.name}",
        f"  ops       : {', '.join(recipe.ops)}",
        f"  syscalls  : {footprint}",
        f"  exit      : 0",
    ]
    if recipe.backend == "rattle" and status and status.get("theorem"):
        lines += ["", status["theorem"]]
    else:
        lines += [
            "",
            "NOTE: reference backend. This contract is asserted by the C emitter,",
            "not proved. Build with backend=rattle for a machine-checked theorem.",
        ]
    return "\n".join(lines) + "\n"


def write(
    recipe: Recipe,
    outdir: Path,
    elf: Path,
    trace: dict,
    verdict: Verdict,
    backend_info: dict,
    status: dict | None = None,
    axioms: list[str] | None = None,
    recipe_source: Path | None = None,
) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    dst_elf = outdir / "payload.elf"
    if elf.resolve() != dst_elf.resolve():
        shutil.copy2(elf, dst_elf)

    blob = outdir / "payload.bin"
    blob_ok = extract_blob(dst_elf, blob)

    (outdir / "theorem.txt").write_text(_theorem_text(recipe, status), encoding="utf-8")

    predicted = trace.get("predicted", {}).get("ordered", [])
    (outdir / "syscalls.txt").write_text("\n".join(predicted) + "\n", encoding="utf-8")
    (outdir / "trace.json").write_text(json.dumps(trace, indent=2) + "\n", encoding="utf-8")

    if status is not None:
        (outdir / "status.json").write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")
    if axioms:
        (outdir / "verdict.axioms").write_text("\n".join(axioms) + "\n", encoding="utf-8")

    if recipe_source is not None:
        shutil.copy2(recipe_source, outdir / "recipe.json")
    else:
        (outdir / "recipe.json").write_text(
            json.dumps(
                {
                    "name": recipe.name,
                    "backend": recipe.backend,
                    "target": recipe.target.__dict__,
                    "payload": recipe.payload,
                    "ops": recipe.ops,
                    "constraints": recipe.constraints.__dict__,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    files = {}
    for p in sorted(outdir.iterdir()):
        if p.name == "manifest.json" or not p.is_file():
            continue
        files[p.name] = {"sha256": sha256(p), "size": p.stat().st_size}

    manifest = {
        "bundle_version": BUNDLE_VERSION,
        "name": recipe.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "backend": backend_info,
        "status": {
            "proved": bool(status.get("proved")) if status else False,
            "validated": bool(trace.get("diff") and trace["diff"]["match"]),
            "verdict": verdict.to_dict(),
        },
        "blob": {"file": "payload.bin" if blob_ok else None, "position_dependent": True},
        "files": files,
        "tool": {"python": sys.version.split()[0]},
    }
    (outdir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return outdir
