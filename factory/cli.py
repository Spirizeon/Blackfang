"""factory CLI — the core interface.

Any harness in any language can drive this process. The artifact bundle and the
exit codes are the stable contract.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import backend_c, backend_rattle, bundle, recipe as recipe_mod, trace as trace_mod, verify
from .ops import OPS, catalog_footprint
from .recipe import RecipeError


def _print_verdict(v: verify.Verdict) -> None:
    if v.ok:
        print("verdict: OK")
        return
    print(f"verdict: FAIL (exit {v.exit_code})")
    for issue in v.issues:
        print(f"  [{issue.level}] {issue.code}: {issue.message}")


def cmd_ops(_: argparse.Namespace) -> int:
    for name, op in sorted(OPS.items()):
        print(f"{name:8s} {op.summary}")
        print(f"         syscalls: {', '.join(op.syscalls)}")
        print(f"         args    : {', '.join(f'{k}:{v}' for k, v in op.args.items())}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    try:
        r = recipe_mod.load(args.recipe)
    except RecipeError as exc:
        for e in exc.errors:
            print(f"error: {e}")
        return 1
    print(f"ok: {r.name} backend={r.backend} ops={r.ops}")
    print(f"footprint: {catalog_footprint(r.ops)}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    try:
        r = recipe_mod.load(args.recipe)
    except RecipeError as exc:
        for e in exc.errors:
            print(f"error: {e}")
        return 1

    outdir = Path(args.out) / r.name
    if outdir.exists():
        shutil.rmtree(outdir)
    outdir.mkdir(parents=True)

    status: dict | None = None
    axioms: list[str] = []
    try:
        if r.backend == "c":
            elf = backend_c.build(r, outdir)
            info = backend_c.backend_info()
        elif r.backend == "rattle":
            elf, status, axioms = backend_rattle.build(r, outdir)
            info = backend_rattle.backend_info()
        else:
            print("error: null backend cannot produce a payload", file=sys.stderr)
            return 1
    except (backend_c.BuildError, backend_rattle.BuildError) as exc:
        print(f"build error: {exc}", file=sys.stderr)
        return 1

    predicted = catalog_footprint(r.ops)
    static = trace_mod.static_syscalls(elf)
    observed = trace_mod.dynamic_syscalls(elf) if args.dynamic else None
    t = trace_mod.write_json(outdir / "trace.json", predicted, observed, static=static)

    verdict = verify.check(r, outdir, trace=t, status=status, axioms=axioms)
    bundle.write(
        r,
        outdir,
        elf,
        t,
        verdict,
        info,
        status=status,
        axioms=axioms,
        recipe_source=Path(args.recipe),
    )

    print(f"built: {outdir / 'payload.elf'} ({elf.stat().st_size} bytes)")
    print(f"predicted syscalls: {t['predicted']['ordered']}")
    print(f"static syscalls   : {t['static']['ordered'] if t['static'] else None}")
    if observed is not None:
        print(f"observed syscalls : {t['observed']['ordered']}")
        print(f"trace match       : {t['diff']['match']}")
    _print_verdict(verdict)
    return verdict.exit_code


def cmd_trace(args: argparse.Namespace) -> int:
    elf = Path(args.elf)
    out: dict = {}
    if args.mode in ("static", "both"):
        out["static"] = trace_mod.static_syscalls(elf)
    if args.mode in ("dynamic", "both"):
        out["dynamic"] = trace_mod.dynamic_syscalls(elf)
    if args.mode == "static":
        print(json.dumps(trace_mod.normalize(out["static"]), indent=2))
    elif args.mode == "dynamic":
        print(json.dumps(trace_mod.normalize(out["dynamic"]), indent=2))
    else:
        print(
            json.dumps(
                {
                    "static": trace_mod.normalize(out["static"]),
                    "dynamic": trace_mod.normalize(out["dynamic"]),
                    "static_check": trace_mod.static_check(out["static"], out["dynamic"]),
                },
                indent=2,
            )
        )
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    a = json.loads(Path(args.a).read_text())
    b = json.loads(Path(args.b).read_text())

    def observed(doc: dict) -> list[str]:
        if doc.get("observed"):
            return doc["observed"]["ordered"]
        return doc["predicted"]["ordered"]

    d = trace_mod.diff(observed(a), observed(b))
    print(json.dumps(d, indent=2))
    return 0 if d["match"] else 2


def cmd_verify(args: argparse.Namespace) -> int:
    bdir = Path(args.bundle)
    rpath = bdir / "recipe.json"
    if not rpath.exists():
        print(f"error: {rpath} missing", file=sys.stderr)
        return 1
    r = recipe_mod.from_dict(json.loads(rpath.read_text()))
    tpath = bdir / "trace.json"
    t = json.loads(tpath.read_text()) if tpath.exists() else None
    v = verify.check(
        r,
        bdir,
        trace=t,
        status=verify.load_status(bdir),
        axioms=verify.load_axioms(bdir),
    )
    _print_verdict(v)
    return v.exit_code


def cmd_inspect(args: argparse.Namespace) -> int:
    m = Path(args.bundle) / "manifest.json"
    if not m.exists():
        print(f"error: {m} missing", file=sys.stderr)
        return 1
    print(m.read_text())
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="factory", description="Blackfang — contract-gated payload factory")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ops", help="list the op catalog")
    s.set_defaults(func=cmd_ops)

    s = sub.add_parser("validate", help="validate a recipe")
    s.add_argument("recipe")
    s.set_defaults(func=cmd_validate)

    s = sub.add_parser("build", help="build a recipe into an artifact bundle")
    s.add_argument("recipe")
    s.add_argument("-o", "--out", default="out")
    s.add_argument("--dynamic", action="store_true", help="also trace under strace")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("trace", help="trace an ELF's syscalls")
    s.add_argument("elf")
    s.add_argument("--mode", choices=("static", "dynamic", "both"), default="static")
    s.set_defaults(func=cmd_trace)

    s = sub.add_parser("diff", help="diff two trace.json files")
    s.add_argument("a")
    s.add_argument("b")
    s.set_defaults(func=cmd_diff)

    s = sub.add_parser("verify", help="re-run the gate on a bundle")
    s.add_argument("bundle")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("inspect", help="print a bundle manifest")
    s.add_argument("bundle")
    s.set_defaults(func=cmd_inspect)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
