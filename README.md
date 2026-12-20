# Blackfang

**Blackfang — a contract-gated payload factory for x86-64 Linux.**

A recipe (a list of ops)
goes in; an artifact bundle comes out: an ELF, a theorem, the predicted syscall
footprint, a trace, and a manifest. A proof/policy gate fails closed on anything
that doesn't match.

The factory is a **toolchain**, not an MCP tool: the CLI + recipe schema +
artifact bundle are the stable contract, and the skill / SDK / MCP adapter are
thin wrappers over it.

## Status

| Part | State |
|---|---|
| CLI, recipe schema, C reference backend, trace oracle, gate, bundle, CI | **Working** (run it now) |
| Rattle proof crate (`crates/payload_factory`) | Source + contracts + proof skeleton written against `rattle/examples/exprc`; **not compiled here** — needs a bootstrapped Rattle toolchain |
| Container image | Dockerfile present; bootstrap layer is 4-6h / 32 GiB |
| Skill, MCP adapter, Python SDK | Working |

`backend: "c"` is a reference path so the whole pipeline is runnable without
Rattle. It is explicitly unproved. `backend: "rattle"` is the proved path and
the gate refuses to pass without a `proved: true`, `open_goals: 0` verdict and
an axiom allowlist check.

## Quickstart

```sh
python3 -m factory ops
python3 -m factory validate recipes/basic.json
python3 -m factory build recipes/basic.json -o out
python3 -m factory verify out/basic
python3 -m factory inspect out/basic
```

Dynamic trace (needs a listener for `connect`):

```sh
python3 ci/listener.py 4444 &
python3 -m factory build recipes/basic.json -o out --dynamic
```

Tests and the full CI gate:

```sh
python3 -m unittest discover -s tests -v
./ci/verify.sh
```

## Commands

| Command | What it does |
|---|---|
| `factory ops` | List the op catalog and syscall footprints |
| `factory validate <recipe>` | Schema + op + target checks |
| `factory build <recipe> [-o out] [--dynamic]` | Build, trace, gate, write bundle |
| `factory trace <elf> [--mode static\|dynamic\|both]` | Syscall oracle |
| `factory diff <a.json> <b.json>` | Diff two `trace.json` footprints |
| `factory verify <bundle>` | Re-run the gate, including manifest hash checks |
| `factory inspect <bundle>` | Print the manifest |

## Exit codes

| Code | Meaning |
|---|---|
| `0` | proved/validated and policy-clean |
| `1` | proof failed (unproved, open goals, no verdict) |
| `2` | trace mismatch (predicted vs observed) |
| `3` | axiom/policy violation (syscall allowlist, size budget, tampered bundle) |

## Bundle

`out/<name>/`:

| File | Contents |
|---|---|
| `payload.elf` | Static, libc-free x86-64 Linux ELF |
| `payload.bin` | `.text` extract (position-dependent; convenience only) |
| `payload.c` | Reference backend source (C backend only) |
| `theorem.txt` | The contract; for Rattle, the proved statement |
| `syscalls.txt` | Predicted syscall footprint, in op order |
| `trace.json` | predicted / static / observed views + diffs |
| `status.json` | Rattle verdict (Rattle backend only) |
| `verdict.axioms` | Axioms the proof relies on (Rattle backend only) |
| `recipe.json` | Copy of the recipe used |
| `manifest.json` | Hashes, backend, status, tool versions |

## Recipe

See `schemas/recipe.schema.json` and `recipes/`. JSON is canonical; YAML works
only if PyYAML is installed.

```json
{
  "name": "basic",
  "backend": "c",
  "target": { "arch": "x86_64", "os": "linux", "libc": "none" },
  "payload": { "host": "127.0.0.1", "port": 4444, "beacon": "BEACON\n", "recv_bytes": 64 },
  "ops": ["connect", "send", "recv", "exit"],
  "constraints": {
    "allowed_syscalls": ["socket", "connect", "sendto", "recvfrom", "exit_group"],
    "max_size": 65536
  }
}
```

## Architecture

```
recipe.json
   │  factory.recipe (schema, scope: x86_64/linux/libc-free only)
   ▼
op catalog (factory/ops.py) ──► footprint + arg schema
   │
   ├─ backend=c      factory/backend_c.py      gcc, static, no libc (reference, unproved)
   └─ backend=rattle factory/backend_rattle.py  generated.rt → bazel build → verdict files
   │
   ▼
trace oracle (factory/trace.py)
   predicted = catalog footprint (op order)
   static    = mov $N,%eax / syscall in disassembly
   observed  = strace (network, process; execve filtered)
   │
   ▼
gate (factory/verify.py)  exit 0 / 1 / 2 / 3
   │
   ▼
bundle (factory/bundle.py) → out/<name>/
   │
   ├─ CLI             python3 -m factory
   ├─ Python SDK      sdk/python/factory_sdk.py
   ├─ Agent skill     skill/payload-factory/SKILL.md  (composes rattle + antt)
   └─ MCP adapter     mcp/server.py  (thin stdio JSON-RPC over the CLI)
```

## Rattle backend

```sh
git clone https://github.com/anthropics/rattle vendor/rattle
(cd vendor/rattle/rattle && ./bootstrap.sh)     # 4-6h, 32 GiB
# recipe: "backend": "rattle"
python3 -m factory build recipes/rattle_basic.json -o out
```

The crate lives in `crates/payload_factory/`. `factory build` regenerates
`src/generated.rt` from the recipe, runs `bazel build //:payload`, and copies
`payload.elf`, `payload.status.json` and `payload.verdict.axioms` into the
bundle. The proof obligations are in `crates/payload_factory/proofs/Compile.antt`;
the goal names depend on the generated obligations, so expect iteration on the
first build. See `crates/payload_factory/README.md`.

## Adding an op

1. `factory/ops.py` — catalog entry (syscalls, args, rattle fn).
2. `factory/backend_c.py` — reference emitter.
3. `factory/backend_rattle.py` — `render_generated` mapping.
4. `crates/payload_factory/src/ops.rt` — emitter + `ensures`.
5. `crates/payload_factory/specs/Twins.antt` — `syscalls` clause.
6. `crates/payload_factory/src/lib.rt` — enum variant + match arm.
7. Add a test, run `./ci/verify.sh`, prove the Rattle goal.

## Scope and limits

- x86-64 Linux only, static, libc-free, single process. No Windows, no kernel.
- `payload.bin` is a `.text` extract and is position-dependent; the deployable
  artifact is `payload.elf`.
- The theorem (Rattle backend) is about the model of x86/Linux under stated
  assumptions: no debugger, no `/proc/self/mem`, needed syscalls allowed, no
  thread starvation. It does not prove reachability, EDR evasion, or anything
  about the target environment.
- The C backend is unproved by design; the manifest records `proved: false`.
- The gate is fail-closed: an unproved Rattle build or a tampered bundle does
  not pass.

## Layout

```
factory/            CLI + core (ops, recipe, backends, trace, verify, bundle)
recipes/            example recipes
schemas/            recipe JSON Schema
crates/payload_factory/   Rattle proof crate
container/          pinned toolchain image
skill/              agent skill
mcp/                thin MCP stdio adapter
sdk/python/         Python SDK
ci/                 verify.sh, listener, golden traces
tests/              unittest suite
```
