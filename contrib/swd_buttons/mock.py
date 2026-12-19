"""Drawn 240x320 copy of the AirSense screen, from Screen.snapshot() (see screen.py).

Row positions come from the device's window records; layout and icon positions were taken from
screenshots of the same firmware in the Renode emulator. The icons are the firmware's own bitmaps
(icons/, written by make_labels.py); without them simple shapes are drawn. Older emulator
versions show red and blue swapped, the colours here are the real ones. Not drawn:
the header's climate values, the numeric editor's dial and the therapy screen.
"""
import os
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

    def draw(self, snap):
        c = self.canvas
        c.delete("all")
        if snap is None:
            return self._middle("not connected")
        page = snap["current"]
        if page is None:
            return self._message(snap["message"]) if snap["message"] else self._middle("no menu on the screen")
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
