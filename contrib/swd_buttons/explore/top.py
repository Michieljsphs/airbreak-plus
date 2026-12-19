"""Read-only: log the first three children of the Clinical menu list (key 0x68) when they change.
Usage: python -I contrib/swd_buttons/explore/top.py SECONDS   (button window disconnected)"""
import socket, subprocess, sys, time, os
HERE = os.path.dirname(os.path.abspath(__file__))
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60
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
def rd(a, n=1): return [int(x, 0) for x in tcl(f"read_memory {a:#x} 32 {n}").split()]
try:
    lst = 0x68033248
    kids = rd(lst + 0x48, 4)
    print("children:", " ".join(f"{k:#x}" for k in kids), flush=True)
    last = None; t0 = time.time()
    while time.time() - t0 < DUR:
        cur = [rd(k, 12) for k in kids[:3]] + [rd(lst, 0x28)[5:6], rd(kids[3], 4)[2:3]]
        if cur != last:
            print(f"--- t={time.time()-t0:5.1f}", flush=True)
            for k, w in zip(kids, cur[:3]): print(f"  {k:#x}: " + " ".join(f"{x:08x}" for x in w), flush=True)
            print(f"  list +0x14 {cur[3][0]:#x}  4th child +8 {cur[4][0]:08x}", flush=True)
            last = cur
        time.sleep(0.2)
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
