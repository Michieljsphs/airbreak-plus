#!/usr/bin/env python3
import socket, sys
cmd = " ".join(sys.argv[1:]) or "state"
s = socket.create_connection(("127.0.0.1", 6666), timeout=10)
s.sendall(cmd.encode() + b"\x1a")
buf = b""
while not buf.endswith(b"\x1a"):
    d = s.recv(4096)
    if not d: break
    buf += d
print(buf.rstrip(b"\x1a").decode().strip())
