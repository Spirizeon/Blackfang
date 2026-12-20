---
name: blackfang
description: Blackfang — build, prove, trace and gate x86-64 Linux payloads from a recipe using the factory CLI. Use when asked to generate a payload, add a payload op, prove a payload contract, or validate a payload's syscall footprint. Composes the rattle and antt skills.
license: Apache-2.0
---

# Blackfang

Blackfang — a contract-gated payload factory for x86-64 Linux. It turns a recipe (a list of ops) into an artifact bundle: an ELF, a
theorem, the predicted syscall list, a trace, and a manifest. The CLI is the
only interface; every harness shells out to it.

## The loop

1. Write or edit `recipes/<name>.json`. Copy `recipes/basic.json` as a template.
   Ops are listed in `factory ops`; each op's syscalls are fixed by the catalog.
2. Validate: `python3 -m factory validate recipes/<name>.json`
3. Build: `python3 -m factory build recipes/<name>.json -o out`
   - `backend: "c"` is the unproved reference path (fast; uses gcc).
   - `backend: "rattle"` is the proved path (needs the bootstrapped toolchain).
4. Read the verdict. Exit codes: `0` ok, `1` proof failed, `2` trace mismatch,
   `3` axiom/policy violation. On failure, read `out/<name>/manifest.json` and
   the `issues` list; fix the recipe or the op, not the gate.
5. Dynamic check (needs a listener for `connect`):
   `python3 ci/listener.py <port> &` then
   `python3 -m factory build recipes/<name>.json --dynamic -o out`
6. Re-verify a bundle: `python3 -m factory verify out/<name>`

## Adding an op

1. `factory/ops.py`: add the `Op` entry with its syscall footprint and args.
2. `factory/backend_c.py`: add the emitter branch (reference path).
3. `factory/backend_rattle.py`: map the op in `render_generated`.
4. `crates/payload_factory/src/ops.rt`: implement `op_<name>` with its
   `ensures { Emits result (twin.syscalls Op::<Name>) }` contract.
5. `crates/payload_factory/specs/Twins.antt`: add the `syscalls` clause.
6. `crates/payload_factory/src/lib.rt`: add the enum variant and match arm.
7. Run `python3 -m factory build` on a recipe that uses it and prove the goal
   with the `rattle`/`antt` skills: `bazel run //:payload.dev`, read open goals,
   add lemmas to `proofs/Compile.antt`, repeat until `bazel build` exits 0.

## Rules

- Never weaken a contract, widen `requires`, or add an axiom to make a build
  pass. If a claim is false, say which goal is open and why.
- Never edit `src/generated.rt`; it is rewritten from the recipe.
- Keep the verified core pure: no FFI inside `crates/payload_factory`.
- A recipe that fails the gate does not ship. Do not bypass `verify`.

## What the theorem means

On a conforming x86-64 Linux system (the model's assumptions: no debugger, no
`/proc/self/mem`, needed syscalls allowed), every run of the ELF performs the
listed syscalls in order and exits 0. It does not prove reachability, EDR
evasion, or anything about the environment; use the trace oracle for those.
