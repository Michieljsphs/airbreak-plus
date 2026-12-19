"""Drawn 240x320 copy of the AirSense screen, from Screen.snapshot() (see screen.py).

Row positions come from the device's window records; layout and icon positions were taken from
screenshots of the same firmware in the Renode emulator. The icons are the firmware's own bitmaps
(icons/, written by make_labels.py); without them simple shapes are drawn. Older emulator
versions show red and blue swapped, the colours here are the real ones. Not drawn:
the header's climate values on menu pages and the numeric editor's dial.

The therapy screen (therapy.py) is drawn from the texts the firmware prints and from the graph buffers
of the patches, in the colours of patches/graph.c. Its row positions are the device's own windows.
"""
import os
import time
import tkinter as tk

import icons

W, H, TOP = 240, 320, 33
BG, ROW, HEAD, EDGE, SEL = "#000000", "#626562", "#414041", "#949594", "#0099cd"
POPUP, FG, DIM, GREEN = "#202420", "#ffffff", "#9a9a9a", "#8cc841"
ICONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
FONT, SMALL, BIG = ("Verdana", -17), ("Verdana", -11), ("Verdana", -26, "bold")


class Mock:
    def __init__(self, parent):
        self.canvas = tk.Canvas(parent, width=W, height=H, bg=BG, highlightthickness=1,
                                highlightbackground="#555")
        self.files, self.images = icons.files(ICONS), {}
        self.draw(None)

    def draw(self, snap, climate_rh=None):
        c = self.canvas
        c.delete("all")
        if snap is None:
            return self._middle("not connected")
        page = snap["current"]
        if page is None:
            if snap["message"]:
                return self._message(snap["message"])
            if snap.get("therapy"):
                return self._therapy(snap["therapy"], climate_rh)
            return self._middle("therapy not running" if snap.get("therapy_off") else "no menu on the screen")
        for r in page["rows"]:
            (self._tile if r["kind"] == "tile" else self._row)(r)
        if page["kind"] == "list":
            self._bar(*page["pos"])
        if snap["editor"]:
            self._editor(snap["editor"])
        c.create_rectangle(0, 0, W, TOP - 1, fill=BG, outline="")
        c.create_text(10, 16, text=page["title"], fill=DIM, anchor="w", font=SMALL)
        if snap["clinical"]:
            self._icon(icons.UNLOCKED, 216, 0)
        if snap["message"]:
            self._message(snap["message"])

    def _icon(self, addr, x, y):
        """Draw a bitmap of the firmware; False if it was not exported."""
        if addr not in self.files:
            return False
        if addr not in self.images:
            self.images[addr] = tk.PhotoImage(master=self.canvas, file=self.files[addr])
        self.canvas.create_image(x, y, image=self.images[addr], anchor="nw")
        return True

    def _middle(self, text):
        self.canvas.create_text(W // 2, H // 2, text=text, fill=DIM, font=FONT)

    def _box(self, rect, fill, edge=True):
        x0, y0, x1, y1 = rect
        self.canvas.create_rectangle(x0, y0, x1 + 1, y1 + 1, fill=fill, outline="")
        if edge:
            self.canvas.create_line(x0, y0, x1 + 1, y0, fill=EDGE)

    def _text(self, x, y, text, anchor="w", font=FONT, fill=FG):
        self.canvas.create_text(x, y, text=text, anchor=anchor, font=font, fill=fill)

    def _row(self, r):
        x0, y0, x1, y1 = r["rect"]
        if y1 < TOP or y0 >= H:
            return
        mid = (y0 + y1) // 2 + 1
        if r["here"]:
            self._box((0, y0, x0 - 1, y1), SEL)
        self._box(r["rect"], SEL if r["state"] else HEAD if r["kind"] == "heading" else ROW)
        if r["kind"] == "tall":
            self.canvas.create_text(x0 + 5, mid, text=r["name"].replace(" ", "\n", 1), anchor="w", font=FONT, fill=FG)
            if r["icon"] and self._icon(r["icon"], x1 - 57, y0 + 8):
                return None
            return self._text(x1 - 4, mid, r["text"], "e", BIG)
        if r["kind"] == "back" and self._icon(icons.BACK, x0 + 5, y0 + 12):
            return self._text(x0 + 22, mid, r["name"])
        self._text(x0 + 5, mid, ("< " if r["kind"] == "back" else "") + r["name"])
        if r["kind"] == "link" and self._icon(icons.NEXT, x1 - 16, y0 + 12):
            return None
        if r["state"] == 2:                         # edited in place
            self._box((x1 - 12 - 9 * len(r["text"]), y0, x1, y1), FG, edge=False)
        self._text(x1 - 4, mid, ">" if r["kind"] == "link" else r["text"], "e",
                   fill="#000000" if r["state"] == 2 else FG)

    def _tile(self, r):
        x0, y0, x1, y1 = r["rect"]
        self._box(r["rect"], SEL if r["state"] else ROW)
        self._text((x0 + x1) // 2, y1 - 20, r["name"], "center")
        self._icon(r["icon"], x0 + 59, y0 + (10 if y1 - y0 > 130 else 5))
        if r["state"] and not self._icon(icons.TILE_ARROW, x1 - 28, (y0 + y1) // 2 - 14):
            self._text(x1 - 10, (y0 + y1) // 2, ">", "e", BIG)

    def _bar(self, index, count):
        self.canvas.create_line(235, TOP, 235, H, fill=HEAD)
        y = TOP + (index * (H - TOP - 62) // (count - 1) if count > 1 else 0)
        self.canvas.create_rectangle(233, y, 239, y + 62, fill=EDGE, outline="")

    def _message(self, msg):
        """Title, text and the buttons at the bottom; the selected button has the bar's colour."""
        self._box((0, TOP, W, H), POPUP, edge=False)
        self._box((10, 54, 229, 89), HEAD)
        self._text(W // 2, 72, msg["title"], "center")
        top = 270 - 36 * len(msg["buttons"])
        self._box((10, 90, 229, top - 1), HEAD)
        self.canvas.create_text(W // 2, (90 + top) // 2, text=msg["text"], width=212, justify="center",
                                fill=FG, font=FONT)
        for i, (name, selected) in enumerate(msg["buttons"]):
            y = top + 36 * i
            self._box((10, y, 229, y + 35), SEL if selected else ROW)
            self._text(W // 2, y + 18, name, "center")

    def _editor(self, ed):
        self._box((0, TOP, W, H), POPUP, edge=False)
        for o in ed["options"]:
            x0, y0, x1, y1 = o["rect"]
            mid = (y0 + y1) // 2 + 1
            self._box(o["rect"], SEL if o["here"] else ROW)
            back = o["name"].startswith("< ")
            if back and self._icon(icons.BACK, x0 + 5, y0 + 10):
                self._text(x0 + 22, mid, o["name"][2:])
                continue
            self._text(x0 + 5, mid, o["name"])
            if self._icon(icons.RADIO_RING, 205, y0 + 8) if not back else True:
                if o["chosen"]:
                    self._icon(icons.RADIO_DOT, 205, y0 + 8)
            else:
                self.canvas.create_oval(x1 - 26, mid - 10, x1 - 8, mid + 8, outline=FG, width=2)
                if o["chosen"]:
                    self.canvas.create_oval(x1 - 22, mid - 6, x1 - 12, mid + 4, fill=FG, outline="")
        if ed["options"]:                           # the list scrolls under the popup's edges
            self._box((0, TOP, W, 53), POPUP, edge=False)
            self._box((0, 306, W, H), POPUP, edge=False)
        else:
            self._box((10, 90, 229, 269), HEAD)
            self._text(W // 2, 180, ed["text"], "center", BIG, GREEN)
        self._box((10, 54, 229, 89), HEAD)
        self._text(15, 72, ed["name"])

    # ---- the therapy screen
    def _therapy(self, t, rh):
        c = self.canvas
        if t["page"] == 1:
            self._header(t, rh)
            return self._middle("data page (not drawn)")
        tall = t["choice"] == GRAPH and t["climate"] is not None
        for r in t["rows"]:
            x0, y0, x1, y1 = r["rect"]
            if tall and y0 >= 74 and y1 <= 278:
                continue                    # the Graph screen's chart covers the readouts
            if r["kind"] == "mode":
                left, right = r["texts"]
                self._text(x0 + 2, (y0 + y1) // 2, left, font=BIG)
                self._text(x1 - 2, (y0 + y1) // 2, right, "e", FONT, DIM)
            elif r["kind"] == "numbers":
                if r["bar"] is not None:    # pressure bar: position in pixels from the left
                    c.create_rectangle(x0, y0 + 6, x1, y0 + 18, outline=EDGE)
                    c.create_rectangle(x0 + 1, y0 + 7, x0 + 1 + max(0, min(r["bar"], x1 - x0 - 2)), y0 + 17,
                                       fill=SEL, outline="")
                left, right = r["texts"]
                self._text(x0 + 6, y0 + 35, left, font=BIG)
                self._text(x1 - 6, y0 + 35, right, "e", BIG)
        if t["choice"] in WITH_GRAPH:
            tr, cl = t["trace"], t["climate"]
            if tall and not (tr and tr["tall"]):
                self._climate(cl, 74, 278)
            elif tr and tr["bottom"] > tr["top"]:
                self._trace(tr, 74 if tall else tr["top"], 278 if tall else tr["bottom"])
        c.create_line(0, 278, W, 278, fill=HEAD)
        self._header(t, rh)
        if t["note"]:
            self._text(4, H - 8, t["note"], font=SMALL, fill=DIM)

    def _header(self, t, rh):
        self.canvas.create_rectangle(0, 0, W, TOP - 1, fill=BG, outline="")
        if t["header"] == 2:                # climate readout: tube, plate, RH at the tube
            v = t["climate_values"]
            temp = lambda x: "--" if x is None else f"{x:.1f}"
            text = f"{temp(v['tube'])}\u00b0 {temp(v['plate'])}\u00b0 " + ("--" if rh is None else f"{rh:.0f}") + "%"
        elif t["header"] == 1:
            text = time.strftime("%H:%M")   # the clock: PC time, the device's own is not read
        else:
            text = ""
        self._text(10, 16, text, font=SMALL, fill=DIM)

    def _trace(self, s, top, bottom):
        """Flow trace of patches/graph.c: flow blue with a dark fill, pressure green."""
        c = self.canvas
        mid, quarter, half = (top + bottom) // 2, (bottom - top) // 4, (bottom - top) // 2
        clamp = lambda y: max(top, min(bottom, y))
        fy = lambda x: clamp(top + half - int(s["flow"][x] * half / (s["scale"] * 2)))
        py = lambda x: clamp(top + half - int((s["pressure"][x] - s["low"]) * half / (s["span"] * 10)))
        c.create_rectangle(0, top, W - 1, bottom, fill=BG, outline="")
        for y in (mid - quarter, mid + quarter):
            c.create_line(0, y, W, y, fill=TRACE_GRID, dash=(1, 3))
        gap = {(s["head"] + k) % 240 for k in range(1, 9)}
        drawn = [x for x in range(240) if s["pressure"][x] and x not in gap]
        for x in drawn:
            c.create_line(x, fy(x), x, mid, fill=TRACE_FILL)
        c.create_line(0, mid, W, mid, fill=TRACE_ZERO)
        for curve, colour, width in ((fy, TRACE_FLOW, 3), (py, TRACE_PRESSURE, 2)):
            seg = []
            for x in range(241):
                if x < 240 and x in drawn and (not seg or seg[-2] == x - 1):
                    seg += [x, curve(x)]
                    continue
                if len(seg) >= 4:
                    c.create_line(*seg, fill=colour, width=width)
                seg = [x, curve(x)] if x < 240 and x in drawn else []

    def _climate(self, s, top, bottom):
        """Climate chart of patches/graph.c: plate red, tube orange, RH blue, settings dashed."""
        c = self.canvas
        height = bottom - top
        def y(series, v):
            v = bottom - (v - 20) * height // 90 if series == 2 else bottom - (v - 30) * height // 112
            return max(top, min(bottom, v))
        c.create_rectangle(0, top - 1, W - 1, bottom, fill=BG, outline="")
        for t in range(40, 141, 20):
            c.create_line(0, y(1, t), W, y(1, t), fill=CL_GRID, dash=(1, 3))
        for x in range(0, 240, s["cpt"]):
            c.create_line(x, bottom - 3, x, bottom + 1, fill=CL_GRID)
        for series, v, colour, dash in ((1, s["tube_set"], CL_TUBE_SET, (1, 3)), (1, s["min_tube"], CL_TUBE_SET, (1, 2)),
                                        (2, s["rh_set"], CL_RH_SET, (1, 3))):
            if v:
                c.create_line(0, y(series, v), W, y(series, v), fill=colour, dash=dash)
        for series, colour in ((0, CL_PLATE), (2, CL_RH), (1, CL_TUBE)):
            seg = []
            for x, v in enumerate(list(s["data"][series]) + [0]):
                if v:
                    seg += [x, y(series, v)]
                    continue
                if len(seg) >= 4:
                    c.create_line(*seg, fill=colour, width=2)
                seg = []


GRAPH, WITH_GRAPH = 6, (3, 4, 5, 6)
TRACE_FLOW, TRACE_FILL, TRACE_PRESSURE = "#0088ff", "#002255", "#88ff00"     # graph.c colours, as RGB
TRACE_ZERO, TRACE_GRID = "#404040", "#303030"
CL_PLATE, CL_TUBE, CL_RH = "#ff3030", "#ff9900", "#4099ff"
CL_TUBE_SET, CL_RH_SET, CL_GRID = "#b06a00", "#2c6ab0", "#303030"
