"""Blackfang Python SDK for the factory CLI.

Thin wrapper: every method shells out to ``python3 -m factory`` so the CLI
stays the single source of truth. Use it to embed the factory in a harness
without reimplementing the bundle contract.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Result:
    exit_code: int
    stdout: str
    stderr: str
    bundle: Path | None = None

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def manifest(self) -> dict:
        if self.bundle is None:
            raise RuntimeError("no bundle")
        return json.loads((self.bundle / "manifest.json").read_text(encoding="utf-8"))

    def trace(self) -> dict:
        if self.bundle is None:
            raise RuntimeError("no bundle")
        return json.loads((self.bundle / "trace.json").read_text(encoding="utf-8"))


class Factory:
    def __init__(self, root: Path | str = ROOT):
        self.root = Path(root)

    def _run(self, args: list[str], bundle: Path | None = None) -> Result:
        proc = subprocess.run(
            [sys.executable, "-m", "factory", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        return Result(proc.returncode, proc.stdout, proc.stderr, bundle)

    def ops(self) -> str:
        return self._run(["ops"]).stdout

    def validate(self, recipe: str | Path) -> Result:
        return self._run(["validate", str(recipe)])

    def build(self, recipe: str | Path, out: str | Path = "out", dynamic: bool = False) -> Result:
        cmd = ["build", str(recipe), "-o", str(out)]
        if dynamic:
            cmd.append("--dynamic")
        name = json.loads(Path(recipe).read_text(encoding="utf-8"))["name"]
        bundle = Path(out) / name
        return self._run(cmd, bundle=bundle)

    def trace(self, elf: str | Path, mode: str = "static") -> Result:
        return self._run(["trace", str(elf), "--mode", mode])

    def verify(self, bundle: str | Path) -> Result:
        return self._run(["verify", str(bundle)], bundle=Path(bundle))

    def diff(self, a: str | Path, b: str | Path) -> Result:
        return self._run(["diff", str(a), str(b)])

    def manifest(self, bundle: str | Path) -> dict:
        return json.loads((Path(bundle) / "manifest.json").read_text(encoding="utf-8"))


if __name__ == "__main__":
    f = Factory()
    print(f.ops())
