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
VT_HEADING = 0x080F41F4   # unnamed heading row at the top of a page (e.g. "Therapy")
VT_LINK = 0x080F3A90   # row that opens a sub-page (e.g. SpO2): its var has no setting value
# Read-only value rows of the report pages (Usage, AHI, Days Used, Pressure, Leak, ...):
# +0x08 header as for other rows, +0x0C raw value (scaled by the variable descriptor).
REPORTS_TAB = 1   # home tab bar index while the Reports page is shown (the test device, run 8)
REPORT_VTS = (0x080F345C, 0x080F33E8, 0x080F34D0, 0x080F35B8, 0x080F362C, 0x080F3218)
# Page titles known so far, by registry key of the list (fixed for SX567-0401).
# The title string is not stored in the page objects (see gui-registry-notes.md, run 7);
# other pages are named after their first row.
TITLES = {0x9: "My Options", 0x68: "Clinical menu"}
HEADERS = {0x68: "Therapy"}   # heading rows have no readable text; names given by hand


def load_labels(path=os.path.join(HERE, "labels.json")):
    try:
        with open(path, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except (OSError, ValueError):
        return {}


class Screen:
    def __init__(self, labels=None):
        self.labels = load_labels() if labels is None else labels
        self.lists = []   # [(list_addr, rows, row vtables, key, model, first var)]
        self.tabs = None  # address of the home tab bar object

    def discover(self, words):
        """Walk the window registry once; objects stay at fixed addresses."""
        _, _, cap, _, entries = words(REGISTRY, 5)
        objs, keys = {}, {}
        for p in words(entries, cap):
            if p:
                e = words(p, 5)
                if not e[1] & 0xFF:
                    objs[e[4]] = words(e[4], 1)[0]
                    keys[e[4]] = e[2]
        self.tabs = next((a for a, vt in objs.items() if vt == VT_TABS), None)
        self.lists = []
        for a in sorted(a for a, vt in objs.items() if vt == VT_LIST):
            kids = []
            for w in words(a + 0x48, 40):
                if w not in objs:
                    break
                kids.append(w)
            rows = [k for k in kids if objs[k] != VT_MODEL]
            model = kids[0] if kids and objs[kids[0]] == VT_MODEL else None
            if rows:
                self.lists.append((a, rows, [objs[k] for k in rows], keys[a], model, self._first_named(words, rows)))
        return f"{len(objs)} objects, {len(self.lists)} lists with rows"

    def read(self, words):
        """One poll. Returns the text to show."""
        return self.text(self.snapshot(words))

    def text(self, snap):
        out = []
        tab = snap["tab"]
        if tab is not None:
            out.append(f"Home tab {tab}" + (" (Reports)" if snap["reports"] is not None else ""))
        if snap["reports"] is not None:
            out.append("Reports: " + " | ".join(snap["reports"]))
        page = snap["current"]
        if page is not None:
            sel = [r for r in page["rows"] if r["state"] in STATES]
            out.append(f"{page['title']}: " + ("; ".join(self._fmt(r) for r in sel) or "-"))
        return "\n".join(out)

    @staticmethod
    def _fmt(r):
        return f"[{r['name']}]" + (f" = {r['text']}" if r["text"] else "") + f" ({STATES[r['state']]})"

    def _first_named(self, words, rows):
        for r in rows[:8]:
            var = (words(r + 8, 1)[0] >> 16) & 0xFFFF
            if self.labels.get(var, {}).get("name"):
                return var
        return 0

    def _title(self, key, first):
        if key in TITLES:
            return TITLES[key]
        lab = self.labels.get(first)
        return f"Page with {lab['name']}, ..." if lab and lab.get("name") else f"Page {key:#x}"

    def _rowval(self, words, row):
        w = words(row + 8, 2)
        return (w[0] >> 16) & 0xFFFF, w[1]

    def _value(self, var, value):
        lab = self.labels.get(var)
        if not lab or not lab.get("name"):
            return ""
        if var == 0xEF:   # I:E ratio, raw 63 = 1:1.63
            return f"{lab['name']} 1:{1 + value / 100:.1f}"
        return f"{lab['name']} {self._num(lab, value)}".rstrip()

    def _num(self, lab, value):
        if lab.get("options") and value < len(lab["options"]):
            return lab["options"][value]["label"]
        v = value if value < 0x80000000 else value - 0x100000000
        if lab.get("scale"):
            v /= lab["scale"]
            return (f"{v:.{lab['dp']}f}" if lab["dp"] else f"{v:g}") + (" " + lab["unit"] if lab.get("unit") else "")
        return str(v)

    def _row(self, state, var, value, vt):
        lab = self.labels.get(var)
        name = lab["name"] if lab and lab.get("name") else f"var {var:#x}"
        has_value = vt != VT_LINK and lab and (lab.get("options") or lab.get("scale"))
        val = " = " + self._num(lab, value) if has_value else ""   # buttons have no value
        return f"[{name}]{val} ({STATES[state]})"


def _snapshot(self, words):
    """Structured view of the screen, what text() and the mock draw.

    {"tab", "reports": [text] | None, "current": page | None,
     "pages": [page]}; page = {"title", "key", "idx", "rows": [{"name", "text", "state"}]}
    The first two rows of a page are the back button and, if present, the header (state 1 = highlighted).
    Open-page logic: the page model's +0x08 low byte is the highlight of the back button (not an
    open flag) and list +0x14 is the selected index (0 back, 1 header, 2.. rows). A page with a
    selected row is the current one; while only the back button or header is highlighted the
    previously current page stays current (nothing in the objects tells a closed page apart then).
    """
    if not self.lists:
        self.discover(words)
    tab = words(self.tabs + 0x14, 1)[0] if self.tabs else None
    snap = {"tab": tab, "reports": None, "current": None, "pages": []}
    for a, rows, vts, key, model, first in self.lists:
        is_report = sum(vt in REPORT_VTS for vt in vts) >= 5
        if is_report:
            if tab == REPORTS_TAB and snap["reports"] is None:
                snap["reports"] = [
                    v for v in (self._value(*self._rowval(words, r)) for r, vt in zip(rows, vts) if vt in REPORT_VTS) if v]
            continue
        idx = words(a + 0x14, 1)[0]
        page = {"title": self._title(key, first), "key": key, "idx": idx, "rows": []}
        if model is not None:
            page["rows"].append({"name": "< Home", "text": "", "state": 1 if idx == 0 else 0, "pseudo": True})
        if vts and vts[0] == VT_HEADING:
            page["rows"].append({"name": HEADERS.get(key, "Header"), "text": "", "state": 1 if idx == 1 else 0, "pseudo": True})
            body = zip(rows[1:], vts[1:])
        else:
            body = zip(rows, vts)
        for r, vt in body:
            w = words(r + 8, 2)
            var = (w[0] >> 16) & 0xFFFF
            lab = self.labels.get(var)
            if not lab or not lab.get("name"):
                continue
            has_value = vt != VT_LINK and (lab.get("options") or lab.get("scale"))
            page["rows"].append({"name": lab["name"], "text": self._num(lab, w[1]) if has_value else "",
                                 "state": w[0] & 0xFF})
        snap["pages"].append(page)
    chosen = [p for p in snap["pages"] if any(r["state"] in STATES for r in p["rows"] if not r.get("pseudo"))]
    if chosen:
        self._cur = chosen[-1]["key"]
    cur = next((p for p in snap["pages"] if p["key"] == getattr(self, "_cur", None)), None)
    snap["current"] = cur
    return snap


Screen.snapshot = _snapshot
