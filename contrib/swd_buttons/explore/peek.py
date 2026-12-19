"""Read-only word dump: python -I peek.py ADDR [WORDS] ... (own OpenOCD, port 6667). Never writes/halts."""
import socket, subprocess, sys, time, os
HERE = os.path.dirname(os.path.abspath(__file__))
proc = subprocess.Popen(["wsl.exe", "--cd", HERE, "--exec", "openocd", "-f", "interface/stlink.cfg",
    "-c", "transport select hla_swd", "-f", "target/stm32f4x.cfg", "-c", "adapter speed 1800",
    "-c", "reset_config none", "-f", "ro.tcl"], stdout=open(HERE + "/ro.log", "w"), stderr=subprocess.STDOUT)
s = None
for _ in range(50):
    if proc.poll() is not None: break
    try: s = socket.create_connection(("127.0.0.1", 6667), timeout=10); break
    except OSError: time.sleep(0.3)
if s is None: sys.exit("ST-Link not available (see explore/ro.log)")
def tcl(c):
    s.sendall(c.encode() + b"\x1a"); b = b""
    while not b.endswith(b"\x1a"): b += s.recv(1 << 20)
    return b[:-1].decode().strip()
try:
    a = sys.argv[1:]
    for i in range(0, len(a), 2):
        addr = int(a[i], 0); n = int(a[i+1]) if i+1 < len(a) else 16
        w = [int(x, 0) for x in tcl(f"read_memory {addr:#x} 32 {n}").split()]
        for j in range(0, n, 4): print(f"{addr+4*j:#x}: " + " ".join(f"{x:08x}" for x in w[j:j+4]))
        print()
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
