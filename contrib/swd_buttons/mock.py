"""Drawn 240x320 mock of the AirSense screen, from Screen.snapshot() (see screen.py).

Not pixel-exact: it shows the open page's rows (name left, value right), the selected row
highlighted, the Reports values, and the home tab. Hidden rows (e.g. Pressure Relief while
the firmware hides it) are not detected and are drawn too.
"""
import tkinter as tk

W, H = 240, 320
BG, BAR, FG, DIM = "#0b1f2e", "#1b6e8c", "#e8f1f5", "#8aa5b3"
SEL_BG, EDIT_BG, EDIT_FG = "#e8f1f5", "#f0a030", "#0b1f2e"


class Mock:
    def __init__(self, parent):
        self.canvas = tk.Canvas(parent, width=W, height=H, bg=BG, highlightthickness=1,
                                highlightbackground="#555")
        self.snap = None
        self.draw(None)

    def pick_page(self, snap):
        pages = snap["pages"]
        for p in reversed(pages):
            if any(r["state"] in (1, 2) for r in p["rows"]):
                return p
        return pages[-1] if pages else None

    def draw(self, snap):
        c = self.canvas
        c.delete("all")
        if snap is None:
            c.create_text(W // 2, H // 2, text="not connected", fill=DIM, font=("Segoe UI", 11))
            return
        if snap["reports"] is not None:
            self._bar("Reports")
            self._reports(snap["reports"])
            return
        page = self.pick_page(snap)
        tab = snap["tab"]
        if page is None or not any(r["state"] in (1, 2) for r in page["rows"]):
            self._bar(f"Home  (tab {tab})")
            c.create_text(W // 2, H // 2, text="no menu open", fill=DIM, font=("Segoe UI", 11))
            return
        self._bar(page["title"].replace("Page with ", "").replace(", ...", ""))
        self._list(page["rows"])

    def _bar(self, title):
        self.canvas.create_rectangle(0, 0, W, 28, fill=BAR, outline="")
        self.canvas.create_text(8, 14, text=title, fill=FG, anchor="w", font=("Segoe UI", 11, "bold"))

    def _list(self, rows):
        rh, top = 30, 32
        vis = (H - top) // rh
        sel = next((i for i, r in enumerate(rows) if r["state"] in (1, 2)), 0)
        first = max(0, min(sel - vis // 2, len(rows) - vis))
        for n, r in enumerate(rows[first:first + vis]):
            y = top + n * rh
            state = r["state"]
            fg = FG
            if state == 1:
                self.canvas.create_rectangle(2, y, W - 2, y + rh - 2, fill=SEL_BG, outline="")
                fg = BG
            self.canvas.create_text(8, y + rh // 2 - 1, text=r["name"], fill=fg, anchor="w", font=("Segoe UI", 10))
            if r["text"]:
                if state == 2:
                    self.canvas.create_rectangle(W // 2 - 4, y + 2, W - 4, y + rh - 4, fill=EDIT_BG, outline="")
                    fg = EDIT_FG
                self.canvas.create_text(W - 8, y + rh // 2 - 1, text=r["text"], fill=fg, anchor="e",
                                        font=("Segoe UI", 10, "bold"))
        if first > 0:
            self.canvas.create_text(W - 8, 38, text="^", fill=DIM)
        if first + vis < len(rows):
            self.canvas.create_text(W - 8, H - 8, text="v", fill=DIM)

    def _reports(self, items):
        rh, top = 13, 32
        for n, it in enumerate(items[: (H - top) // rh]):
            name, _, val = it.partition(" ")
            self.canvas.create_text(8, top + n * rh + 6, text=name, fill=DIM, anchor="w", font=("Segoe UI", 8))
            self.canvas.create_text(W - 8, top + n * rh + 6, text=val, fill=FG, anchor="e", font=("Segoe UI", 8, "bold"))
