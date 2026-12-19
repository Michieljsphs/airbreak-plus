"""View of the AirSense screen, rebuilt from the GUI objects and window records (read-only).

Layout facts: see gui-registry-notes.md (run 9 for the window records). `words(addr, n)` reads
n 32-bit words.
"""
import datetime
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY = 0x6800B9C4
WM_TABLE = 0x6800B0F8     # pointer to the window handle table: 8 bytes per handle, +4 = memory block
WIN_WORDS = 10            # window record (block + 8): +0x00 rect, +0x18 parent, +0x24 status
VISIBLE = 2               # status bit
G8_BASE, G8_VAR = 0x08008584, 0x20D   # enum descriptor table (0x14 bytes each) and its first var_id

VT_LIST, VT_TABS, VT_TILE = 0x080F5940, 0x080F5900, 0x080F40EC
VT_ENUM, VT_BUTTON, VT_HEADING = 0x080F3714, 0x080F4094, 0x080F41F4
VT_LINK = 0x080F3A90      # opens a sub-page; its variable has no value to show
VT_ACTION = 0x080F3B58    # starts something (Warm Up)
VT_COMBINED = (0x080F3788, 0x080F2B1C)   # number with an Off/On/Auto variable behind it (Ramp Time)
VT_USAGE, VT_AHI, VT_SEAL = 0x080F345C, 0x080F33E8, 0x080F34D0   # tall rows of the Sleep Report
REPORT_VTS = (VT_USAGE, VT_AHI, VT_SEAL, 0x080F35B8, 0x080F362C, 0x080F3218)
COMBINED_VARS = (0x240, 0x226, 0x224, 0x218)   # Ramp Time, Tube Temp., Humidity Level, Rise Time
NO_DATA = 0x10            # variable flag: nothing measured yet
G4_RAM, G4_VAR, G8_RAM = 0x20009688, 0x1E, 0x200104A0   # {flags, value} of numbers; of options
MESSAGE = 0x6800BA24      # message box that is up (0 = none); the next word's low byte: on the display
MSG_TITLE, MSG_TEXT = (0x6800B7FC, 32), (0x6800B004, 192)    # its texts as drawn: address, bytes
VT_MSG_OK, VT_MSG_YESNO, VT_MSG_PLAIN = 0x080F5408, 0x080F5450, 0x080F53C0
PATIENT, CLINICAL = (0x4, 0x9, 0x3E), (0x62, 0x68, 0x10A, 0xC1)   # pages without and with the open lock
NOT_SELECTED, SELECTED, EDITING = 0, 1, 2
STATES = {SELECTED: "selected", EDITING: "editing"}
H = 320
TITLES = {0x9: "My Options", 0x3E: "Sleep Report", 0x68: "Clinical menu", 0xC1: "Sleep Report",
          0xF6: "About", 0x10A: "LCD"}  # by window handle of the list (fixed for SX567-0401)


def load_labels(path=os.path.join(HERE, "labels.json")):
    """(variables by var_id, strings by string ID, {"sid", "addr"} of the build they came from)"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}, {}, {}
    strings = {int(k): v for k, v in d.pop("strings", {}).items()}
    firmware = d.pop("firmware", {})
    return {int(k): v for k, v in d.items()}, strings, firmware


def _rect(w):
    s = [w[0] & 0xFFFF, w[0] >> 16, w[1] & 0xFFFF, w[1] >> 16]
    return tuple(v - 0x10000 if v & 0x8000 else v for v in s)


class Screen:
    def __init__(self, labels=None):
        self.labels, self.strings, self.firmware = load_labels() if labels is None else labels
        self.clinical = False     # stays as it was on pages both menus share (About)
        self.pages = []   # lists and tab bars: {"key", "addr", "rec", "kind", "kids": [(addr, vt, rec)]}

    # ---- once after connecting: the windows exist from boot and stay where they are
    def discover(self, words):
        _, _, cap, _, entries = words(REGISTRY, 5)
        objs = {}                                   # window handle -> object
        for p in words(entries, cap):
            if p:
                e = words(p, 5)
                if not e[1] & 0xFF:
                    objs[e[2]] = e[4]
        table = words(words(WM_TABLE, 1)[0], 2 * (max(objs) + 1))
        rec = {h: table[2 * h + 1] + 8 for h in objs}
        vt = {h: words(a, 1)[0] for h, a in objs.items()}
        by_addr = {a: h for h, a in objs.items()}
        parent = {h: words(rec[h] + 0x18, 1)[0] for h in objs if vt[h] in (VT_BUTTON, VT_TILE)}
        self.pages = []
        for h in sorted(objs):
            if vt[h] == VT_LIST:
                n = words(objs[h] + 0x0C, 1)[0]
                kids = [by_addr[a] for a in words(objs[h] + 0x48, n) if a in by_addr] if 0 < n < 200 else []
                kind = "list"
            elif vt[h] == VT_TABS:
                kids = sorted(k for k, p in parent.items() if p == h)
                kind = "home"
            else:
                continue
            page = {"key": h, "addr": objs[h], "rec": rec[h], "kind": kind,
                    "kids": [(objs[k], vt[k], rec[k]) for k in kids]}
            page["title"] = "Home" if kind == "home" else TITLES.get(h) or self._first_name(words, page) or f"Page {h:#x}"
            self.pages.append(page)
        return f"{len(objs)} objects, {len(self.pages)} pages"

    def _first_name(self, words, page):
        for a, vt, _ in page["kids"][1:]:
            name = self._row(words, a, vt, NOT_SELECTED)["name"]
            if name:
                return name
        return None

    # ---- every poll
    def snapshot(self, words):
        """{"current": page or None, "editor": popup or None, "clinical": open lock in the header,
            "message": box over the page or None, see message()}

        page   = {"title", "key", "kind": "list" | "home", "rows", "pos": (index, count)}
        row    = {"name", "text", "state", "here", "kind", "rect", "icon": bitmap address or 0}; only rows the firmware shows.
                 "here": the knob is on this row; headings and report rows have no other sign of it.
        editor = {"name", "text", "options": [{"name", "here", "chosen", "rect"}]}
        """
        if not self.pages:
            self.discover(words)
        snap = {"current": None, "editor": None, "clinical": False, "message": self.message(words)}
        page = None
        for p in self.pages:
            if words(p["rec"] + 0x24, 1)[0] & VISIBLE:
                page = p                            # a later one lies on top
        if page is None or not page["kids"]:
            return snap
        wins = self._windows(words, [k[2] for k in page["kids"]])
        here = words(page["addr"] + 0x14, 1)[0]
        shown = [i for i, w in enumerate(wins) if w[9] & VISIBLE]
        report = any(vt in REPORT_VTS for _, vt, _ in page["kids"])
        rows = []
        for i in shown:
            rect = _rect(wins[i])
            if not report and (rect[3] < 0 or rect[1] >= H):
                continue                            # scrolled away, not needed
            a, vt, _ = page["kids"][i]
            row = self._row(words, a, vt, i)
            row["rect"] = rect
            row["here"] = i == here if page["kind"] == "list" else row["state"] != NOT_SELECTED
            rows.append(row)
            if row["state"] == EDITING and (vt == VT_ENUM or vt == VT_COMBINED[0]):
                snap["editor"] = self._editor(words, a, vt, row)
        if page["key"] in PATIENT + CLINICAL:
            self.clinical = page["key"] in CLINICAL
        snap["clinical"] = self.clinical
        snap["current"] = {"title": page["title"], "key": page["key"], "kind": page["kind"], "rows": rows,
                           "pos": (shown.index(here) if here in shown else 0, len(shown))}
        return snap

    def message(self, words):
        """The message box that takes the buttons and the knob, or None.

        {"title", "text", "buttons": [(text, selected)], "push": what pushing the knob does}
        """
        box, shown = words(MESSAGE, 2)
        if not box or not shown & 0xFF:
            return None
        w = words(box, 9)
        msg = {"title": self._string(words, MSG_TITLE), "text": self._string(words, MSG_TEXT), "buttons": [], "push": ""}
        if w[0] == VT_MSG_OK:
            name = self.strings.get(w[7] & 0xFFFF, "OK")
            msg.update(buttons=[(name, True)], push=name)
        elif w[0] == VT_MSG_YESNO:
            no = bool(w[8] & 0xFF)                  # No is on top and selected first
            names = [self.strings.get(0x147, "No"), self.strings.get(0x148, "Yes")]
            msg.update(buttons=[(names[0], no), (names[1], not no)], push=names[not no])
        elif w[0] == VT_MSG_PLAIN:
            msg["push"] = "close"
        return msg

    @staticmethod
    def _string(words, where):
        raw = b"".join(w.to_bytes(4, "little") for w in words(where[0], where[1] // 4))
        return raw.split(b"\0")[0].decode("utf-8", "replace").strip()

    @staticmethod
    def _windows(words, recs):
        lo, hi = min(recs), max(recs)
        if hi - lo > 0x2000:
            return [words(r, WIN_WORDS) for r in recs]
        block = words(lo, (hi - lo) // 4 + WIN_WORDS)
        return [block[(r - lo) // 4:(r - lo) // 4 + WIN_WORDS] for r in recs]

    def _row(self, words, addr, vt, index):
        """Name, value and state of one row or tile."""
        w = words(addr + 8, 5)                      # header, value, flags, +0x14, +0x18
        ident, raw, flags = w[0] >> 16, w[1], w[2]
        row = {"name": "", "text": "", "state": w[0] & 0xFF, "kind": "row", "icon": 0}
        text = lambda i: self.strings.get(i, "")
        lab = self.labels.get(ident, {})
        if vt == VT_HEADING:
            row.update(name=text(ident), kind="heading", state=NOT_SELECTED)
        elif vt == VT_BUTTON:
            row.update(name=text(ident), kind="link" if index else "back")
        elif vt == VT_TILE:
            row.update(name=text(w[4] & 0xFFFF), kind="tile", icon=flags)
        elif vt == VT_LINK:
            row.update(name=text(flags >> 16) or lab.get("name") or "", kind="link")
        elif vt == VT_ACTION:
            row.update(name=lab.get("name") or "", kind="link")
        elif vt in (VT_USAGE, VT_AHI, VT_SEAL):
            second = w[3] & 0xFFFF
            row.update(name=f"{text(flags >> 16)} {text(second)}".strip(), kind="tall",
                       text=f"{raw // 60}:{raw % 60:02d}" if vt == VT_USAGE else self._value(ident, vt, raw, 0))
            if vt != VT_USAGE:
                var_flags, value = self._variable(words, ident)
                if vt == VT_SEAL:                   # two bitmaps: good (also without data) and bad
                    good = var_flags & NO_DATA or value
                    row["icon"] = w[4] if good else words(addr + 0x1C, 1)[0]
                elif var_flags & NO_DATA:
                    row["text"] = "--"
        else:
            if row["state"] == EDITING and w[3] >> 20 == 0x080:
                raw = w[4]                          # the number while it is being edited
            row.update(name=lab.get("name") or lab.get("tag") or "", text=self._value(ident, vt, raw, flags))
            if vt in VT_COMBINED:
                row["text"] = self._combined(words, w[4], ident, vt, flags, row["state"]) or row["text"]
        return row

    @staticmethod
    def _variable(words, var):
        """(flags, stored value)"""
        if var >= G8_VAR:
            w = words(G8_RAM + 4 * (var - G8_VAR), 1)[0]
            return w & 0xFFFF, w >> 16 & 0xFF
        flags, value = words(G4_RAM + 8 * (var - G4_VAR), 2)
        return flags & 0xFFFF, value

    def _combined(self, words, model, ident, vt, flags, state):
        """Text of a number with an Off/On/Auto variable. The row's own copy of the number goes
        stale when the setting changes; the model has the stored and the edited state of both."""
        m = words(model + 0x14, 19)
        var = (m[0] - G8_BASE) // 0x14 + G8_VAR
        if var not in COMBINED_VARS:
            return None
        options = [o["label"] for o in self.labels.get(var, {}).get("options", [])]
        mode, value = (m[17], m[18]) if state == EDITING else (m[1] >> 8 & 0xFF, m[14])
        if mode < len(options) and options[mode] != "On":
            return options[mode]
        return self._value(ident, vt, value, flags)

    def _value(self, var, vt, raw, flags):
        lab = self.labels.get(var, {})
        signed = raw - 0x100000000 if raw & 0x80000000 else raw
        if lab.get("options"):
            return lab["options"][raw]["label"] if raw < len(lab["options"]) else str(raw)
        if var == 0xEF:                             # I:E ratio, raw 63 = 1:1.63
            return f"1:{1 + raw / 100:.1f}"
        if var == 0x1F6:                            # date, days since 1970
            d = datetime.date(1970, 1, 1) + datetime.timedelta(days=raw & 0xFFFF)
            return f"{d.day} {d:%b %Y}"
        if var == 0x1FA:                            # time of day, 0xHHMMSS
            return f"{raw >> 16 & 0xFF:02d}:{raw >> 8 & 0xFF:02d}"
        if vt >> 24 == 0x68:                        # Airbreak rows with their own formatter
            if var == 0x1F3:                        # Warm-up Timer: quarter hours around 48 = Off
                q = raw + 48 if raw < 48 else raw - 49
                return "Off" if raw == 48 else f"{q // 4:02d}:{q % 4 * 15:02d}"
            if var == 0x1F2:                        # Start PS: 0 = Off, one step up is 0.0
                return "Off" if raw == 0 else f"{max(raw - 10, 0) / 50:.1f}"
        if not lab.get("scale"):
            return ""
        v = signed / lab["scale"]
        unit = lab.get("unit", "") if flags & 1 else ""
        return (f"{v:.{lab['dp']}f}" if lab["dp"] else f"{v:g}") + unit

    def _editor(self, words, addr, vt, row):
        ed = {"name": row["name"], "text": row["text"], "options": []}
        if vt != VT_ENUM:
            return ed
        editor = words(addr + 0x14, 1)[0]
        if not editor >> 24 == 0x68:
            return ed
        e = words(editor, 11)
        items, at, count = e[6], e[7], e[8]
        lab = self.labels.get(words(addr + 8, 1)[0] >> 16, {})
        table = words(WM_TABLE, 1)[0]
        objs = words(items, count + 1) if count < 64 else []
        chosen = words(addr + 0x0C, 1)[0]
        for i, o in enumerate(objs):
            w = words(o, 5)
            rect = _rect(words(words(table + 8 * w[1] + 4, 1)[0] + 8, 2))
            if rect[3] < 90 or rect[1] >= 306:      # outside the popup's list area
                continue
            if i == count:
                name = "< " + self.strings.get(w[2] >> 16, "Cancel")
            else:
                opts = lab.get("options", [])
                name = opts[w[4]]["label"] if w[4] < len(opts) else str(w[4])
            ed["options"].append({"name": name, "here": i == at, "rect": rect,
                                  "chosen": i < count and w[4] == chosen})
        return ed

    # ---- text for the box next to the drawing
    def read(self, words):
        return self.text(self.snapshot(words))

    @staticmethod
    def message_text(msg):
        """One line: title, text and what to do."""
        text = " ".join(msg["text"].split())
        if not msg["push"]:
            return f"{msg['title']}: {text}"
        does = "closes it" if len(msg["buttons"]) < 2 else f"= {msg['push']}, the knob changes the choice"
        return f"{msg['title']}: {text} (Push {does})"

    def text(self, snap):
        if snap["message"]:
            return "Message on the device\n" + self.message_text(snap["message"])
        page = snap["current"]
        if page is None:
            return "No menu on the screen (therapy or message screen)"
        on = [r for r in page["rows"] if r["here"]]
        out = [f"{page['title']}: " + ("; ".join(self._fmt(r) for r in on) or "-")]
        ed = snap["editor"]
        if ed and ed["options"]:
            out.append("Choice: " + "; ".join(o["name"] for o in ed["options"] if o["here"]))
        if page["key"] in (0x3E, 0xC1):
            out.append(" | ".join(f"{r['name']} {r['text']}" for r in page["rows"] if r["text"]))
        return "\n".join(out)

    @staticmethod
    def _fmt(r):
        return (f"[{r['name']}]" + (f" = {r['text']}" if r["text"] else "")
                + f" ({STATES.get(r['state'], 'knob is here')})")
