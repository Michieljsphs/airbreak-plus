"""The therapy screen, read from RAM (read-only): page texts, row positions and the graph buffers.

Facts: therapy-view-notes.md. `words(addr, n)` reads n 32-bit words. The therapy pages are rebuilt when
the Therapy screen setting changes, so their objects are read again on every poll; the two graph buffers
live as long as the boot and are found once per connection.
"""
import os
import re
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
STUBS = os.path.join(HERE, "..", "..", "patches")
THERAPY_PAGES = 0x6800BB60        # gui_therapy_pages[2]: bar/graph page, data page (0302..0402)
WM_TABLE, VISIBLE = 0x6800B0F8, 2
RUN_MODE_G8 = 0x200104A0 + 4 * (0x20F - 0x20D)
THERAPY = 4
VT_HEADER, VT_NUMBERS = 0x080F42A4, 0x080F424C
VT_BAR = 0x080F9C70               # pressure bar (graph widget): +0x08 position
VAR_HEADER, G8, G8_VAR = 0x23C, 0x200104A0, 0x20D
G4, G4_VAR = 0x20009688, 0x1E
VAR_HTT, VAR_HPT, VAR_HTB, VAR_HUM = 0x66, 0x64, 0x225, 0x227
# Therapy scr. choices (patches/therapy_screen.h)
AUTO, SIMPLE, BAR, AUTO_GRAPH, SIMPLE_GRAPH, BAR_GRAPH, GRAPH = range(7)
WITH_GRAPH = (AUTO_GRAPH, SIMPLE_GRAPH, BAR_GRAPH, GRAPH)
FLOW_SCALES, PRESSURE_SPANS = (15, 20, 25, 30, 40, 50, 60, 80), (4, 6, 8, 10, 15, 20, 25)
TRACE_SIZE, CLIMATE_SIZE = 512, 788


def _rect(w):
    s = [w[0] & 0xFFFF, w[0] >> 16, w[1] & 0xFFFF, w[1] >> 16]
    return tuple(v - 0x10000 if v & 0x8000 else v for v in s)


def _text(raw):
    return raw.split(b"\0")[0].decode("latin-1").strip()


def _bytes(words, addr, n):
    base = addr & ~3
    ws = words(base, (addr - base + n + 3) // 4)
    return struct.pack(f"<{len(ws)}I", *ws)[addr - base:addr - base + n]


def manager_stub(sid):
    """Address of therapy_manager_get for a software ID like SX567-0401, from the patch stubs."""
    m = re.search(r"SX567-(\d{4})", sid or "")
    if not m:
        return None
    try:
        text = open(os.path.join(STUBS, f"s10_{m.group(1)}_stubs.S"), encoding="utf-8").read()
    except OSError:
        return None
    m = re.search(r"NSTUB\((0x[0-9A-Fa-f]+),\s*therapy_manager_get\)", text)
    return int(m.group(1), 16) & ~1 if m else None


class Therapy:
    def __init__(self):
        self.trace = self.climate = None   # node addresses, found by find()
        self.found = False
        self.note = ""

    # ---- once per connection
    def find(self, words, sid):
        """Find the graph buffers in the therapy-worker list. Read-only; safe outside therapy too."""
        self.found, self.trace, self.climate = True, None, None
        fn = manager_stub(sid)
        if fn is None:
            self.note = "graphs: no stub for this build"
            return
        lo = words(fn, 2)
        ins = (lo[0] & 0xFFFF, lo[0] >> 16)              # ldr.w r0, [pc, #imm]: f8df 0xxx
        if ins[0] != 0xF8DF or ins[1] >> 12:
            self.note = "graphs: therapy_manager_get not recognised"
            return
        manager = words(((fn + 4) & ~3) + (ins[1] & 0xFFF), 1)[0]
        node, seen = words(manager + 0x10, 1)[0], 0      # list group 2
        while node and seen < 200:
            seen += 1
            methods, nxt = words(node, 2)
            if 0x68000000 <= node < 0x68040000 and 0x08000000 <= methods < 0x08100000:
                table = words(methods, 7)
                if len(set(table[:6])) == 1 and table[6] != table[0]:
                    if self._is_trace(_bytes(words, node, TRACE_SIZE)):
                        self.trace = node
                    elif self._is_climate(_bytes(words, node, CLIMATE_SIZE)):
                        self.climate = node
            node = nxt
        self.note = "" if self.trace or self.climate else "graphs: not in this build"

    @staticmethod
    def _is_trace(b):
        return (b[0x1EE] in FLOW_SCALES and b[0x1F0] in PRESSURE_SPANS and all(x <= 1 for x in b[0x1F1:0x1F4])
                and b[0x1EC] < 240)

    @staticmethod
    def _is_climate(b):
        width, cpt = struct.unpack_from("<HH", b, 0x28)
        return b[0x2C] <= 1 and (width == 0 or 10 <= width <= 720) and cpt <= 240 and b[0x40] <= 1

    # ---- every poll
    def snapshot(self, words, sid=None):
        """None when no therapy page is on the screen, else
        {"page": 0 bar/graph page | 1 data page, "choice", "bar", "header": Header setting,
         "rows": [{"kind": "mode"|"numbers"|"other", "rect", "texts", "bar"}],
         "trace": {...} or None, "climate": {...} or None, "climate_values": {...}}"""
        if words(RUN_MODE_G8, 1)[0] >> 16 & 0xFF != THERAPY:
            return None
        pages = words(THERAPY_PAGES, 2)
        wm = words(WM_TABLE, 1)[0]
        rec = lambda h: words(wm + 8 * h + 4, 1)[0] + 8
        shown = None
        for n, p in enumerate(pages):
            if p and words(rec(words(p + 4, 1)[0]) + 0x24, 1)[0] & VISIBLE:
                shown = n
        if shown is None:
            return None
        if not self.found:
            self.find(words, sid)
        page = words(pages[shown], 15)
        out = {"page": shown, "choice": page[14] & 0xFF, "bar": page[14] >> 8 & 0xFF, "rows": [],
               "header": words(G8 + 4 * (VAR_HEADER - G8_VAR), 1)[0] >> 16 & 0xFF,
               "trace": None, "climate": None, "note": self.note}
        g8 = lambda v: words(G8 + 4 * (v - G8_VAR), 1)[0] >> 16 & 0xFF
        g4 = lambda v: words(G4 + 8 * (v - G4_VAR) + 4, 1)[0]
        out["climate_values"] = {"tube": g4(VAR_HTT) / 10 if g8(VAR_HTB) else None,
                                 "plate": g4(VAR_HPT) / 10 if g8(VAR_HUM) else None}
        count = page[3]
        rows = words(page[2], count) if 0 < count < 20 else []
        for r in rows:
            vt, hwin = words(r, 2)
            w = words(rec(hwin), 10)
            if not w[9] & VISIBLE:
                continue
            row = {"kind": "other", "rect": _rect(w), "texts": (), "bar": None, "vt": vt}
            if vt == VT_HEADER:
                b = _bytes(words, r + 0x90, 0x1E)
                row.update(kind="mode", texts=(_text(b[:0x15]), _text(b[0x15:])))
            elif vt == VT_NUMBERS:
                bar, num = words(r + 0x0C, 2)
                b = _bytes(words, num + 0x10, 10)
                row.update(kind="numbers", texts=(_text(b[:5]), _text(b[5:])))
                if words(bar, 1)[0] == VT_BAR:
                    row["bar"] = words(bar + 8, 1)[0]
            out["rows"].append(row)
        if self.trace:
            out["trace"] = self._trace(_bytes(words, self.trace, TRACE_SIZE))
        if self.climate:
            out["climate"] = self._climate(_bytes(words, self.climate, CLIMATE_SIZE))
        return out

    @staticmethod
    def _trace(b):
        head, drawn, scale, low, span, running, rescaled, tall, p0, swept = b[0x1EC:0x1F6]
        top, bottom = struct.unpack_from("<hh", b, 0x1FC)
        return {"flow": struct.unpack_from("<240b", b, 0x0C), "pressure": b[0xFC:0xFC + 240], "head": head,
                "scale": scale, "low": low, "span": span, "tall": tall, "top": top, "bottom": bottom}

    @staticmethod
    def _climate(b):
        column, = struct.unpack_from("<I", b, 0x20)
        top, bottom, width, cpt = struct.unpack_from("<hhHH", b, 0x24)
        return {"column": column, "top": top, "bottom": bottom, "width": width, "cpt": max(cpt, 1),
                "active": b[0x2C], "tube_set": b[0x41], "rh_set": b[0x42], "min_tube": b[0x43],
                "data": [b[0x44 + 240 * i:0x44 + 240 * (i + 1)] for i in range(3)]}

    @staticmethod
    def text(t):
        if t is None:
            return "Therapy screen: not shown (therapy not running or a menu is open)"
        lines = [f"Therapy screen ({'data page' if t['page'] else 'main page'}, choice {t['choice']})"]
        for r in t["rows"]:
            if r["texts"]:
                lines.append("  " + "   ".join(x for x in r["texts"] if x))
        if t["trace"]:
            lines.append(f"  flow trace: column {t['trace']['head']}, scale {t['trace']['scale']} L/min")
        if t["climate"]:
            lines.append(f"  climate chart: column {t['climate']['column']} of 240, {t['climate']['width']} min")
        return "\n".join(lines)
