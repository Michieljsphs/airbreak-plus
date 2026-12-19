"""Build labels.json (var_id -> name + enum option labels) for the live screen.

Usage: python contrib/swd_buttons/make_labels.py [firmware.bin] [out.json]
Parses `as10_descriptors.py -v firmware var <all ids>`; offline, no hardware.
Option labels come from the descriptor's base string ID; 'allowed' is the
permission-mask bit (the editor hides options that are not allowed, e.g. Pediatric mask).
"""
import json, os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
fw = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "stm32.bin")
out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "labels.json")
tool = [sys.executable, "-I", os.path.join(ROOT, "python", "as10_descriptors.py")]
tsv = subprocess.run(tool + [fw, "dump-tsv", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
ids = sorted({l.split("\t")[1] for l in tsv.splitlines() if l.startswith("0x") and "\t" in l})
txt = subprocess.run(tool + ["-v", fw, "var"] + ids, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
res = {}
for blk in re.split(r"(?m)^  \[\d+\] idx=", txt)[1:]:
    m = re.search(r"var_id=0x([0-9A-Fa-f]{4}):(\w+)", blk)
    if not m: continue
    name = re.search(r'name_str\s*=\s*0x[0-9A-Fa-f]+ = "([^"]*)"', blk)
    n = re.search(r"num_options=(\d+)", blk)
    opts = [{"label": o[1], "allowed": o[0] == "Y"}
            for o in re.findall(r'\[\s*\d+\] perm=([YN])\s+"([^"]*)"', blk)]
    e = {"tag": m.group(2), "name": name.group(1) if name else None,
         "num_options": int(n.group(1)) if n else 0}
    if opts: e["options"] = opts
    sc = re.search(r"scale\s*=\s*(\d+) \(/\d+\)\s+dp=(\d+)", blk)
    if sc and not opts:
        e["scale"], e["dp"] = int(sc.group(1)), int(sc.group(2))
        un = re.search(r'units_str\s*=\s*0x[0-9A-Fa-f]+ = "([^"]*)"', blk)
        if un: e["unit"] = un.group(1)
        lim = {k: re.search(rf"(?m)^\s+{k}\s+= (-?\d+)", blk) for k in ("min", "max", "step")}
        if all(lim.values()):
            e.update({k: int(m2.group(1)) for k, m2 in lim.items()})
            if "|RAW" in blk.split("callback")[0]: e["step"] = 1   # knob steps by one raw unit
    res[int(m.group(1), 16)] = e
# rows whose descriptor has no name string (buttons): names as the menu shows them
for vid, nm in {0x236: "Mask Fit", 0x25F: "Warm Up"}.items():
    if vid in res and not res[vid].get("name"): res[vid]["name"] = nm
# menu strings (English) by string ID: headings, buttons and home tiles carry these, not a variable
code = """import argparse, contextlib, io, json, sys
sys.path.insert(0, sys.argv[1])
import as10_descriptors as d
with contextlib.redirect_stdout(io.StringIO()):
    t = d.load_db(argparse.Namespace(firmware=sys.argv[2], globals=None)).strtab
print(json.dumps({i: s for i in range(t.count) if (s := t.get(i))}))"""
strings = json.loads(subprocess.run([sys.executable, "-c", code, os.path.join(ROOT, "python"), fw],
                                    capture_output=True, text=True, check=True).stdout)
res["strings"] = strings
sys.path.insert(0, HERE)
import icons  # noqa: E402
with open(fw, "rb") as f:
    print(icons.export(f.read(), os.path.join(HERE, "icons")), "icons -> icons/")
# software ID of this build and where it is in flash: the settings writer compares it with the device
info = subprocess.run(tool + [fw, "info"], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True, env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
sid = re.search(r"(?m)^\s*SID\s+(\S+)", info).group(1)
with open(fw, "rb") as f:
    at = f.read().find(sid.encode() + b"\0")
    f.seek(0); image = f.read()
# the last words of both blocks hold their checksums, so any other build differs there
ends = {str(0x08000000 + e - 4): int.from_bytes(image[e - 4:e], "little") for e in (0x40000, 0x100000)}
if at >= 0: res["firmware"] = {"sid": sid, "addr": 0x08000000 + at, "ends": ends}
json.dump(res, open(out, "w", encoding="utf-8"), indent=1)
print(f"{sum(isinstance(k, int) for k in res)} variables, {len(strings)} strings, {sum('options' in e for e in res.values())} with option labels -> {out}")
