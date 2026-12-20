#!/usr/bin/env python3
"""One-shot TCP listener for dynamic trace tests.

Usage: listener.py [port] [reply]
Accepts one connection, reads one chunk, replies, closes.
"""
import socket
import sys

port = int(sys.argv[1]) if len(sys.argv) > 1 else 4444
reply = (sys.argv[2] if len(sys.argv) > 2 else "OK\n").encode()

s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", port))
s.listen(1)
c, _ = s.accept()
c.settimeout(2)
try:
    data = c.recv(4096)
    print(f"recv: {data!r}", flush=True)
    c.sendall(reply)
except Exception as exc:  # noqa: BLE001
    print(f"err: {exc}", flush=True)
finally:
    c.close()
    s.close()
