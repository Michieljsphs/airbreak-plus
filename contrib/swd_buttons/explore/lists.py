"""Read-only dump of every menu list object (vtable 0x080F5940) in the GUI registry.

Usage: python -I contrib/swd_buttons/explore/lists.py [SECONDS]   (default: one dump; with SECONDS, repeats on change)
For each list: its words (0x60 bytes), and every word that points at a registered object is annotated
with that object's key, vtable and (for rows) var_id from labels.json.
Never halts, writes or presses. Close the button window first.
"""
import socket, subprocess, sys, time, os, json
HERE = os.path.dirname(os.path.abspath(__file__))
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 0
REG, LIST_VT = 0x6800B9C4, 0x080F5940
labels = json.load(open(os.path.join(HERE, "..", "labels.json")))
proc = subprocess.Popen(["wsl.exe", "--cd", HERE, "--exec", "openocd", "-f", "interface/stlink.cfg",
    "-c", "transport select hla_swd", "-f", "target/stm32f4x.cfg", "-c", "adapter speed 1800",
    "-c", "reset_config none", "-f", "ro.tcl"], stdout=open(HERE + "/ro.log", "w"), stderr=subprocess.STDOUT)
s = None
for _ in range(50):
    if proc.poll() is not None: break
    try: s = socket.create_connection(("127.0.0.1", 6667), timeout=10); break
    except OSError: time.sleep(0.3)
if s is None: sys.exit("ST-Link not available (see explore/ro.log). Attach it to WSL and close the button window.")
def tcl(c):
    s.sendall(c.encode() + b"\x1a"); b = b""
    while not b.endswith(b"\x1a"): b += s.recv(1 << 20)
    return b[:-1].decode().strip()
def rd(a, n=1):
    out = tcl(f"read_memory {a:#x} 32 {n}")
    try: return [int(x, 0) for x in out.split()]
    except ValueError: raise RuntimeError(out[:200])
try:
    methods, hsh, cap, count, entries = rd(REG, 5)
    objs = {}
    for p in rd(entries, cap):
        if p:
            e = rd(p, 5)
            if not e[1] & 0xff: objs[e[4]] = (e[2], rd(e[4])[0])
    lists = [o for o, (k, vt) in objs.items() if vt == LIST_VT]
    def note(w):
        if w in objs:
            k, vt = objs[w]; r = f"-> obj {k:#x} vt {vt:#x}"
            if vt in (0x080F3788, 0x080F3714):
                v = (rd(w, 3)[2] >> 16) & 0xffff; l = labels.get(str(v)); r += f" var {v:#x} {l['name'] if l else '?'}"
            return r
        return ""
    last = None; t0 = time.time()
    while True:
        snap = {o: rd(o, 64) for o in sorted(lists)}
        if snap != last:
            print(f"--- t={time.time()-t0:5.1f}s {len(snap)} lists", flush=True)
            for o, w in snap.items():
                print(f" list {objs[o][0]:#x} @ {o:#x}", flush=True)
                for i, x in enumerate(w): print(f"  +{4*i:02x}: {x:08x} {note(x)}", flush=True)
            last = snap
        if time.time() - t0 >= DUR: break
        time.sleep(0.3)
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
