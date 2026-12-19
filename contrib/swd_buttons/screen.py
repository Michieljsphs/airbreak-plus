"""Text view of the AirSense screen, rebuilt from the GUI object registry (read-only).

Layout facts: see gui-registry-notes.md. `words(addr, n)` reads n 32-bit words.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY = 0x6800B9C4
VT_LIST, VT_ENUM, VT_TABS, VT_MODEL = 0x080F5940, 0x080F3714, 0x080F5900, 0x080F4094
# Every list child except the page model starts like a row: +0x08 state byte, var_id in bytes 2..3.
# Numeric rows seen: 0x080F3788, 0x080F2BB8, 0x080F2B1C; enum rows: 0x080F3714; buttons: 0x080F41F4, ...
STATES = {1: "selected", 2: "editing"}


def load_labels(path=os.path.join(HERE, "labels.json")):
    try:
        with open(path, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except (OSError, ValueError):
        return {}


class Screen:
    def __init__(self, labels=None):
        self.labels = load_labels() if labels is None else labels
        self.lists = []   # [(list_addr, [row addrs in display order], [row vtables])]
        self.tabs = None  # address of the home tab bar object

    def discover(self, words):
        """Walk the window registry once; objects stay at fixed addresses."""
        _, _, cap, _, entries = words(REGISTRY, 5)
        objs = {}
        for p in words(entries, cap):
            if p:
                e = words(p, 5)
                if not e[1] & 0xFF:
                    objs[e[4]] = words(e[4], 1)[0]
        self.tabs = next((a for a, vt in objs.items() if vt == VT_TABS), None)
        self.lists = []
        for a in sorted(a for a, vt in objs.items() if vt == VT_LIST):
            kids = []
            for w in words(a + 0x48, 40):
                if w not in objs:
                    break
                kids.append(w)
            rows = [k for k in kids if objs[k] != VT_MODEL]
            if rows:
                self.lists.append((a, rows, [objs[k] for k in rows]))
        return f"{len(objs)} objects, {len(self.lists)} lists with rows"

    def read(self, words):
        """One poll. Returns the text to show."""
        if not self.lists:
            self.discover(words)
        out = []
        if self.tabs:
            out.append(f"Home tab {words(self.tabs + 0x14, 1)[0]}")
        for a, rows, vts in self.lists:
            sel = []
            for r, vt in zip(rows, vts):
                w = words(r + 8, 2)
                state = w[0] & 0xFF
                if state in STATES:
                    var = (w[0] >> 16) & 0xFFFF
                    sel.append((state, var, w[1], vt))
            if sel:
                out.append(f"Page {a:#x}: " + "; ".join(self._row(*s) for s in sel))
        return "\n".join(out) if out else "no row selected (home screen or a non-list page)"

    def _row(self, state, var, value, vt):
        lab = self.labels.get(var)
        name = lab["name"] if lab and lab.get("name") else f"var {var:#x}"
        if lab and lab.get("options") and value < len(lab["options"]):
            val = " = " + lab["options"][value]["label"]
        elif lab and lab.get("scale"):
            v = (value if value < 0x80000000 else value - 0x100000000) / lab["scale"]
            val = " = " + (f"{v:.{lab['dp']}f}" if lab["dp"] else f"{v:g}") + (" " + lab["unit"] if lab.get("unit") else "")
        else:
            val = ""   # button or row without a value we can interpret
        return f"[{name}]{val} ({STATES[state]})"
