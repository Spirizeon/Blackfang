#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== unit tests =="
python3 -m unittest discover -s tests -v

echo "== build + dynamic trace + gate =="
PORT=4444
python3 ci/listener.py "$PORT" >/tmp/factory-listener.log 2>&1 &
LPID=$!
trap 'kill "$LPID" 2>/dev/null || true' EXIT
sleep 0.3

python3 -m factory build recipes/basic.json -o out --dynamic
python3 -m factory verify out/basic
diff -u ci/golden/basic.syscalls.txt out/basic/syscalls.txt

echo "== MCP smoke =="
printf '%s\n%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
  | python3 mcp/server.py | grep -q '"factory_build"'

echo "CI OK"
