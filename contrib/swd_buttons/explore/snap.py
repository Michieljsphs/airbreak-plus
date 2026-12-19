"""Read-only GUI-state logger (Windows Python; starts its own OpenOCD in WSL on Tcl port 6667).

Usage: python contrib/swd_buttons/explore/snap.py SECONDS   (log goes to stdout)
Reads the GUI objects of the window registry every 0.3 s, learns idle noise first,
then prints every changed word with its object key, vtable and offset.
Never halts, writes or presses. Close the button window first (ST-Link is shared).
"""
import socket, subprocess, sys, time, re, json
import os
HERE = os.path.dirname(os.path.abspath(__file__))
DUR = float(sys.argv[1]) if len(sys.argv) > 1 else 60
REG = 0x6800B9C4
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
    sys.exit("ST-Link not available: OpenOCD did not open it (see explore/ro.log). "
             "Attach it to WSL first (./usbattach.sh 'ST-?Link') and close the button window.")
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
    lo = min(objs) & ~0xff; hi = max(objs) + 0x200
    spans = []
    for o in sorted(objs):
        a, b = o, o + 0x80
        if spans and a <= spans[-1][1] + 0x40: spans[-1][1] = max(spans[-1][1], b)
        else: spans.append([a, b])
    regions = [(0x68000000, 0x200)] + [(a, b - a) for a, b in spans]
    print(f"{len(regions)} regions, {sum(r[1] for r in regions)} bytes", flush=True)
    print(f"{len(objs)} objects, heap {lo:#x}-{hi:#x}", flush=True)
    keys = sorted(objs)
    import bisect
    def owner(a):
        i = bisect.bisect_right(keys, a) - 1
        if i >= 0 and a - keys[i] < 0x100:
            k, vt = objs[keys[i]]; return f"obj{k:#x}(vt {vt:#x})+{a-keys[i]:#x}"
        return ""
    def snap():
        d = {}
        for base, size in regions:
            n = size // 4; ws = []
            for off in range(0, n, 4096):
                ws += rd(base + off * 4, min(4096, n - off))
            for i, w in enumerate(ws): d[base + 4 * i] = w
        return d
    t0 = time.time(); prev = snap(); print(f"snapshot took {time.time()-t0:.2f}s", flush=True)
    noisy = set()
    for _ in range(12):
        cur = snap(); noisy |= {a for a in cur if cur[a] != prev[a]}; prev = cur
    print(f"{len(noisy)} noisy words ignored; READY - go", flush=True)
    t0 = time.time()
    while time.time() - t0 < DUR:
        time.sleep(0.3)
        cur = snap()
        ch = [a for a in cur if cur[a] != prev[a] and a not in noisy and owner(a)]
        seen = {}
        for a in [a for a in cur if cur[a] != prev[a]]: seen[a] = seen.get(a, 0)
        if ch:
            print(f"--- t={time.time()-t0:5.1f}s {len(ch)} changes", flush=True)
            for a in ch[:40]:
                print(f"  {a:#x}: {prev[a]:08x} -> {cur[a]:08x}  {owner(a)}", flush=True)
        prev = cur
finally:
    try: s.sendall(b"shutdown\x1a")
    except Exception: pass
    try: proc.wait(5)
    except Exception: proc.kill()
