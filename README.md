# Blackfang

**Blackfang — a contract-gated payload factory for x86-64 Linux.**

Blackfang is built to be driven by agents. A harness connects through the skill,
the MCP adapter, the Python SDK, or the CLI; the agent writes a recipe, Blackfang
builds it, traces it, gates it, and returns an artifact bundle with a
machine-checkable verdict. The loop is closed by the exit code, not by the
agent's self-assessment.

## The agent loop

1. Pick an integration (see below). Prefer the skill; use MCP if the harness is
   MCP-only; use the SDK or CLI when embedding directly.
2. Write `recipes/<name>.json` from the schema and the op catalog.
3. Run `build`. It validates, compiles, traces, gates, and writes the bundle.
4. Read the exit code and act on it:

| Exit | Meaning | What the agent does next |
|---|---|---|
| `0` | proved/validated and policy-clean | consume the bundle; do not modify it |
| `1` | proof failed (unproved, open goals, no verdict) | read `manifest.json` issues; fix the recipe or close the proof goal; do not weaken the contract |
| `2` | trace mismatch (predicted vs observed) | read `trace.json`; fix the op/recipe or the missing runtime condition (e.g. no listener) |
| `3` | axiom/policy violation | fix the allowlist, size budget, or tampered bundle; never bypass the gate |

5. To re-check an existing bundle: `python3 -m factory verify out/<name>`.
6. Report the bundle path, the exit code, and the verdict. Never claim
   "verified" unless the manifest says `proved: true` or the verdict is `ok`
   for the backend in use.

## Integration surfaces

| Surface | Path | Use when |
|---|---|---|
| Agent skill | `skill/payload-factory/SKILL.md` | Default. Load it; it composes the `rattle` and `antt` skills. |
| MCP adapter | `mcp/server.py` | Harness speaks MCP stdio JSON-RPC. Tools: `factory_ops`, `factory_validate`, `factory_build`, `factory_trace`, `factory_verify`, `factory_diff`. |
| Python SDK | `sdk/python/factory_sdk.py` | Harness is Python and wants the bundle parsed for it. |
| CLI | `python3 -m factory` | Core interface. Every other surface wraps it. |

MCP example (one JSON object per line on stdin):

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"factory_build","arguments":{"recipe":"recipes/basic.json","out":"out"}}}
```

SDK example:

```python
from sdk.python.factory_sdk import Factory

res = Factory().build("recipes/basic.json", out="out")
if res.ok:
    print(res.manifest()["status"])
else:
    print(res.exit_code, res.stdout, res.stderr)
```

CLI:

```sh
python3 -m factory ops
python3 -m factory validate recipes/basic.json
python3 -m factory build recipes/basic.json -o out
python3 -m factory verify out/basic
python3 -m factory inspect out/basic
```

Dynamic trace needs a listener for `connect`:

```sh
python3 ci/listener.py 4444 &
python3 -m factory build recipes/basic.json -o out --dynamic
```

## Bundle

`out/<name>/` is the agent's return value:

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

`manifest.json` is the authority: `status.proved`, `status.validated`, and
`status.verdict` decide what the agent may claim. The bundle is hashed; editing
any file makes `verify` fail with `bundle-tampered`.

## Recipe

JSON is canonical (YAML only if PyYAML is installed). Schema:
`schemas/recipe.schema.json`. Examples: `recipes/`.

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

Scope is enforced by the schema: `arch=x86_64`, `os=linux`, `libc=none` only.

## Ops

| Op | Syscalls | Args |
|---|---|---|
| `connect` | `socket`, `connect` | `host` (IPv4), `port` |
| `send` | `sendto` | `beacon` |
| `recv` | `recvfrom` | `recv_bytes` |
| `sleep` | `nanosleep` | `sleep_seconds` |
| `exit` | `exit_group` | — |

### Adding an op (agent procedure)

1. `factory/ops.py` — catalog entry (syscalls, args, Rattle fn name).
2. `factory/backend_c.py` — reference emitter branch.
3. `factory/backend_rattle.py` — `render_generated` mapping.
4. `crates/payload_factory/src/ops.rt` — emitter with
   `ensures { Emits result (twin.syscalls Op::<Name>) }`.
5. `crates/payload_factory/specs/Twins.antt` — `syscalls` clause.
6. `crates/payload_factory/src/lib.rt` — enum variant + match arm.
7. Add a test, run `./ci/verify.sh`, then prove the Rattle goal with the
   `rattle`/`antt` skills: `bazel run //:payload.dev`, read open goals, add
   lemmas in `proofs/Compile.antt`, repeat until `bazel build` exits 0.

## Gate rules for agents

- Never weaken a contract, widen `requires`, or add an axiom to make a build
  pass. If a claim is false, report which goal is open and why.
- Never edit `crates/payload_factory/src/generated.rt`; it is rewritten from the
  recipe.
- Never bypass `verify` or edit files inside a finished bundle.
- Keep the verified core pure: no FFI inside `crates/payload_factory`.
- A failing gate is information. Fix the recipe or the op; do not work around
  the gate.
- "Formally verified" is only claimable for `backend: "rattle"` with a
  `proved: true, open_goals: 0` verdict and an allowed axiom set.

## Status

| Part | State |
|---|---|
| CLI, schema, C reference backend, trace oracle, gate, bundle, CI, SDK, MCP, skill | **Working** |
| Rattle proof crate (`crates/payload_factory`) | Source + contracts + proof skeleton written against `rattle/examples/exprc`; **not compiled here** — needs a bootstrapped Rattle toolchain |
| Container image | Dockerfile present; bootstrap layer is 4-6h / 32 GiB |

`backend: "c"` is an unproved reference path so the pipeline is testable
without Rattle; it is recorded as `proved: false`. `backend: "rattle"` is the
proved path; the gate refuses to pass without a real verdict.

## Rattle backend

```sh
git clone https://github.com/anthropics/rattle vendor/rattle
(cd vendor/rattle/rattle && ./bootstrap.sh)     # 4-6h, 32 GiB
# recipe: "backend": "rattle"
python3 -m factory build recipes/rattle_basic.json -o out
```

`factory build` regenerates `src/generated.rt` from the recipe, runs
`bazel build //:payload`, and copies `payload.elf`, `payload.status.json`, and
`payload.verdict.axioms` into the bundle. Proof obligations live in
`crates/payload_factory/proofs/Compile.antt`; goal names depend on the
generated obligations, so expect iteration on the first build. See
`crates/payload_factory/README.md`.

## What the theorem means

For `backend: "rattle"`, on the model of x86-64 Linux and under its stated
assumptions (no debugger, no `/proc/self/mem`, needed syscalls allowed, no
thread starvation): every fair run of the ELF performs the listed syscalls in
order, exits 0, has no undefined behavior, does not panic, and terminates. It
does not prove reachability, EDR evasion, or anything about the target
environment; use the trace oracle for the model-vs-reality check.

## Limits

- x86-64 Linux only, static, libc-free, single process. No Windows, no kernel.
- `payload.bin` is a `.text` extract and is position-dependent; the deployable
  artifact is `payload.elf`.
- The C backend is unproved by design.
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
mcp/                MCP stdio adapter
sdk/python/         Python SDK
ci/                 verify.sh, listener, golden traces
tests/              unittest suite
```
