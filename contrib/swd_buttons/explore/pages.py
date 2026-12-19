"""Read-only logger: which list pages look open. Prints a line whenever any of these change:
per list (key): page model state byte (+0x08 low), list +0x14, +0x98 low byte, first row var, tab bar index.
Usage: python -I contrib/swd_buttons/explore/pages.py SECONDS   (button window must be disconnected)"""
import socket, subprocess, sys, time, os
HERE = os.path.dirname(os.path.abspath(__file__))
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 90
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
def rd(a, n=1):
    return [int(x, 0) for x in tcl(f"read_memory {a:#x} 32 {n}").split()]
try:
    _, _, cap, _, ent = rd(0x6800B9C4, 5); objs = {}; keys = {}
    for p in rd(ent, cap):
        if p:
            e = rd(p, 5)
            if not e[1] & 0xFF: objs[e[4]] = rd(e[4])[0]; keys[e[4]] = e[2]
    lists = sorted(a for a, v in objs.items() if v == 0x080F5940)
    tabs = [a for a, v in objs.items() if v == 0x080F5900]
    kids = {}
    for a in lists:
        ks = []
        for w in rd(a + 0x48, 40):
            if w not in objs: break
            ks.append(w)
        kids[a] = ks
    print("lists:", " ".join(f"{keys[a]:#x}" for a in lists), "| tab bars:", " ".join(f"{keys[a]:#x}" for a in tabs), flush=True)
    last = None; t0 = time.time()
    while time.time() - t0 < DUR:
        cur = []
        for a in lists:
            m = rd(kids[a][0], 3); l = rd(a, 0x28)
            fv = (rd(kids[a][1] + 8)[0] >> 16) & 0xFFFF if len(kids[a]) > 1 else 0
            cur.append(f"{keys[a]:#x}:m{m[2]&0xff}/{l[5]}/{rd(a+0x98)[0]&0xff}/v{fv:x}")
        cur.append("tabs " + ",".join(str(rd(t + 0x14)[0]) for t in tabs))
        if cur != last:
            print(f"t={time.time()-t0:5.1f}  " + "  ".join(cur), flush=True); last = cur
        time.sleep(0.25)
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
