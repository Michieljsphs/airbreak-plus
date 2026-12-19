"""Print what screen.py makes of RAM dumps from emu_probe.sh; compare with the PNG of the same name.
Usage: python contrib/swd_buttons/explore/emu_check.py DUMP.ram ..."""
import os
import struct
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from screen import Screen  # noqa: E402

for path in sys.argv[1:]:
    with open(path, "rb") as f:
        ram = f.read()
    words = lambda a, n=1: list(struct.unpack_from(f"<{n}I", ram, a - 0x68000000))
    screen = Screen()
    snap = screen.snapshot(words)
    print("==", path)
    print(screen.text(snap))
    for r in snap["current"]["rows"] if snap["current"] else []:
        print(f"   {r['name']:24} {r['text']:12} {r['rect']}{' <' if r['here'] else ''}")
