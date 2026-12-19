"""Read-only dump of the open enum editor (Windows Python, own OpenOCD on Tcl port 6667).

Usage: python -I contrib/swd_buttons/explore/enum_editor.py SECONDS
Polls every enum row (vtable 0x080F3714) for a non-zero editor pointer (+0x14); while one is open,
dumps the editor (0x60 bytes, fields per struct gui_enum_editor), its items array and the first words
of each item, and prints again whenever any of it changes (knob moves -> selected changes).
Never halts, writes or presses. Close the button window first.
"""
import socket, subprocess, sys, time, os
HERE = os.path.dirname(os.path.abspath(__file__))
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60
REG, ENUM_VT = 0x6800B9C4, 0x080F3714
proc = subprocess.Popen(["wsl.exe", "--cd", HERE, "--exec", "openocd", "-f", "interface/stlink.cfg",
    "-c", "transport select hla_swd", "-f", "target/stm32f4x.cfg", "-c", "adapter speed 1800",
    "-c", "reset_config none", "-f", "ro.tcl"], stdout=open(HERE + "/ro.log", "w"), stderr=subprocess.STDOUT)
s = None
for _ in range(50):
    if proc.poll() is not None: break
    try: s = socket.create_connection(("127.0.0.1", 6667), timeout=10); break
    except OSError: time.sleep(0.3)
if s is None:
    try: proc.kill()
    except Exception: pass
    sys.exit("ST-Link not available (see explore/ro.log). Attach it to WSL and close the button window.")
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
    rows = []
    for p in rd(entries, cap):
        if p:
            e = rd(p, 5)
            if not e[1] & 0xff and rd(e[4])[0] == ENUM_VT: rows.append((e[2], e[4]))
    print(f"{len(rows)} enum rows", flush=True)
    last = None; t0 = time.time()
    print("READY - open the enum setting and hold it open", flush=True)
    while time.time() - t0 < DUR:
        time.sleep(0.2)
        snap = []
        for key, obj in rows:
            r = rd(obj, 8)
            if r[5]:
                ed = rd(r[5], 24)
                items = rd(ed[6], 12) if 0x68000000 <= ed[6] < 0x68100000 else []
                snap.append((key, obj, r, r[5], ed, ed[6], items))
        if snap != last:
            print(f"--- t={time.time()-t0:5.1f}s open editors: {len(snap)}", flush=True)
            for key, obj, r, ep, ed, ip, items in snap:
                print(f" row key {key:#x} obj {obj:#x}: " + " ".join(f"{w:08x}" for w in r), flush=True)
                print(f" editor {ep:#x}:", flush=True)
                for i in range(0, 24, 4): print(f"  +{4*i:02x}: " + " ".join(f"{w:08x}" for w in ed[i:i+4]), flush=True)
                print(f" items array {ip:#x}: " + " ".join(f"{w:08x}" for w in items), flush=True)
                for w in items:
                    if 0x68000000 <= w < 0x68100000:
                        print(f"  item {w:#x}: " + " ".join(f"{x:08x}" for x in rd(w, 16)), flush=True)
                for nm, a in (("model", ed[3]), ("header", ed[4])):
                    if 0x68000000 <= a < 0x68100000:
                        d = rd(a, 24)
                        print(f" {nm} {a:#x}:", flush=True)
                        for i in range(0, 24, 4): print(f"  +{4*i:02x}: " + " ".join(f"{x:08x}" for x in d[i:i+4]), flush=True)
            last = snap
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
