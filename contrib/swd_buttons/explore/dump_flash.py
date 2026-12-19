"""Read-only dump of the internal flash (0x08000000, 1 MiB) of the running device (no halt).

Usage: python -I contrib/swd_buttons/explore/dump_flash.py OUT.bin   (button window must be disconnected)
Feed the result to ../make_labels.py to get labels that match the running (patched) firmware.
"""
import socket, subprocess, sys, time, os
HERE = os.path.dirname(os.path.abspath(__file__))
out = sys.argv[1]
proc = subprocess.Popen(["wsl.exe", "--cd", HERE, "--exec", "openocd", "-f", "interface/stlink.cfg",
    "-c", "transport select hla_swd", "-f", "target/stm32f4x.cfg", "-c", "adapter speed 1800",
    "-c", "reset_config none", "-f", "ro.tcl"], stdout=open(HERE + "/ro.log", "w"), stderr=subprocess.STDOUT)
s = None
for _ in range(50):
    if proc.poll() is not None: break
    try: s = socket.create_connection(("127.0.0.1", 6667), timeout=10); break
    except OSError: time.sleep(0.3)
if s is None: sys.exit("ST-Link not available (see explore/ro.log)")
s.settimeout(60)
def tcl(c):
    s.sendall(c.encode() + b"\x1a"); b = b""
    while not b.endswith(b"\x1a"): b += s.recv(1 << 20)
    return b[:-1].decode().strip()
try:
    data = bytearray(); n = 0x100000 // 4; step = 2048; t0 = time.time()
    for i in range(0, n, step):
        ws = [int(x, 0) for x in tcl(f"read_memory {0x08000000 + 4*i:#x} 32 {step}").split()]
        assert len(ws) == step, f"short read at {i}"
        for w in ws: data += w.to_bytes(4, "little")
    open(out, "wb").write(data)
    print(f"{len(data)} bytes in {time.time()-t0:.0f}s -> {out}")
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
