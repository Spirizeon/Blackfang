# Blackfang — Rattle proof crate

This crate is the **proved** backend of Blackfang. It compiles a recipe (a
list of `Op`s) into a static x86-64 Linux ELF whose observable behaviour is
stated as a contract and proved against the x86/Linux model.

It mirrors `rattle/examples/exprc`: an interpreter/spec lives in `specs/`, the
compiler is ordinary Rattle with contracts, and the top-level theorem says
"every fair run of the emitted bytes matches the spec."

## Layout

| Path | Contents |
|---|---|
| `src/asm.rt` | Instruction enum and `assemble`, the encoder proved against the model's decoder |
| `src/ops.rt` | Per-op emitters, each with a Hoare-triple contract over the machine model |
| `src/lib.rt` | `Op`, `compile`, `link` — the top-level theorem |
| `src/main.rt` | Unproved CLI driver: writes `compile(OPS)` to a file |
| `src/generated.rt` | Rewritten by `factory build` from the recipe |
| `specs/Twins.antt` | Spec twin: `behaves : List Op → List Syscall` |
| `specs/Process.antt` | `Behaves`: the payload's contract as a `Correct` instance |
| `proofs/Compile.antt` | Proof of `compile-returns` by composing `emit` and `link` |

## Building

Requires a bootstrapped Rattle toolchain and Bazel:

```sh
git clone https://github.com/anthropics/rattle vendor/rattle
(cd vendor/rattle && ./bootstrap.sh)          # 4-6h, 32 GiB, network
cd crates/payload_factory
bazel build //:payload                        # prove and emit the generator
bazel-bin/payload payload.elf                 # run the generator
```

Then from the repo root:

```sh
python3 -m factory build recipes/basic.json -o out   # backend must be "rattle"
```

## Status

The Rattle source here is written against the API shown in
`rattle/examples/exprc` and `rattle/docs/GUIDE.md`. It has **not** been compiled
in this workspace because the Rattle toolchain is not bootstrapped here. The
Python factory treats the Rattle backend as a pluggable process: point it at a
built `bazel`/`rattle` and it reads `payload.status.json` and
`payload.verdict.axioms` from `bazel-bin`. Expect the usual first-build
iteration on generated goal names and library lemma names; the contracts and
the theorem shape are the part that should not change.

## What is proved, and what is not

Proved (assuming the trusted base in `rattle/docs/THREAT_MODEL.md`):

* for every recipe whose ops are in the catalog, the emitted ELF performs the
  syscalls in `twin.behaves ops`, in order, and exits 0;
* no undefined behaviour, no panic, termination for the `#[total]` crate.

Not proved:

* the model matches real hardware/kernel (tested, not proved);
* any foreign function (none in the pure core);
* the CLI driver and the PIC extraction post-pass;
* timing, memory use, or side channels.
