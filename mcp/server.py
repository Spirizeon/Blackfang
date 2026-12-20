#!/usr/bin/env python3
"""Thin MCP adapter over the factory CLI.

Speaks JSON-RPC 2.0 over stdio (MCP stdio transport). Every tool call shells
out to `python3 -m factory ...` so the CLI remains the single source of truth.
Long builds are synchronous here; a production harness should run them as
background jobs and poll `factory_verify`.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "factory_ops",
        "description": "List the payload op catalog with syscall footprints.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "factory_validate",
        "description": "Validate a recipe file.",
        "inputSchema": {
            "type": "object",
            "properties": {"recipe": {"type": "string"}},
            "required": ["recipe"],
        },
    },
    {
        "name": "factory_build",
        "description": "Build a recipe into an artifact bundle and run the gate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipe": {"type": "string"},
                "out": {"type": "string", "default": "out"},
                "dynamic": {"type": "boolean", "default": False},
            },
            "required": ["recipe"],
        },
    },
    {
        "name": "factory_trace",
        "description": "Trace an ELF's syscalls (static, dynamic, or both).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "elf": {"type": "string"},
                "mode": {"type": "string", "enum": ["static", "dynamic", "both"], "default": "static"},
            },
            "required": ["elf"],
        },
    },
    {
        "name": "factory_verify",
        "description": "Re-run the proof/policy gate on an existing bundle.",
        "inputSchema": {
            "type": "object",
            "properties": {"bundle": {"type": "string"}},
            "required": ["bundle"],
        },
    },
    {
        "name": "factory_diff",
        "description": "Diff the observed syscall footprints of two trace.json files.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "string"}, "b": {"type": "string"}},
            "required": ["a", "b"],
        },
    },
]


def _run(args: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "factory", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    out = proc.stdout + (("\n" + proc.stderr) if proc.stderr else "")
    return proc.returncode, out.strip()


def _call(name: str, args: dict) -> tuple[int, str]:
    if name == "factory_ops":
        return _run(["ops"])
    if name == "factory_validate":
        return _run(["validate", args["recipe"]])
    if name == "factory_build":
        cmd = ["build", args["recipe"], "-o", args.get("out", "out")]
        if args.get("dynamic"):
            cmd.append("--dynamic")
        return _run(cmd)
    if name == "factory_trace":
        return _run(["trace", args["elf"], "--mode", args.get("mode", "static")])
    if name == "factory_verify":
        return _run(["verify", args["bundle"]])
    if name == "factory_diff":
        return _run(["diff", args["a"], args["b"]])
    return 2, f"unknown tool: {name}"


def handle(req: dict) -> dict | None:
    method = req.get("method")
    rid = req.get("id")

    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "blackfang", "version": "0.1.0"},
        }
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = req.get("params", {})
        code, text = _call(params.get("name", ""), params.get("arguments", {}))
        result = {
            "content": [{"type": "text", "text": text or "(no output)"}],
            "isError": code != 0,
        }
    elif method in ("notifications/initialized", "notifications/cancelled"):
        return None
    elif method == "ping":
        result = {}
    else:
        if rid is None:
            return None
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"method not found: {method}"}}

    if rid is None:
        return None
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
