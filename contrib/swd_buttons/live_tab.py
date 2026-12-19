"""The Live values tab of gui.py: a table of the values with a chart tick box each, and the chart.

Runs in the GUI thread. Every reading is kept (up to 12 hours), ticked or not, so ticking a value also
shows its past. Each unit has its own panel, because one y axis can't serve degrees and percent.
"""
import bisect
import collections
import time
import tkinter as tk
from tkinter import ttk

KEEP_S, GAP_S = 12 * 3600, 5
COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
SURFACE, INK, MUTED, GRID = "#ffffff", "#191919", "#666666", "#e6e6e6"
UNITS = {"degC": "°C", "g/m3": "g/m³"}
# key: (group, label, unit, decimals, colour within its unit's panel). Plate = orange, tube = blue.
SERIES = {
    "HTT": ("Tube", "Tube temperature", "°C", 1, 0),
    "HTM": ("Tube", "Tube temp. median", "°C", 1, 6),
    "HTS": ("Tube", "Tube setting", "°C", 1, 2),
    "TPA": ("Tube", "Tube heater", "%", 0, 0),
    "TPM": ("Tube", "Tube heater median", "%", 0, 5),
    "HPT": ("Plate", "Plate temperature", "°C", 1, 1),
    "PPA": ("Plate", "Plate heater", "%", 0, 1),
    "HPM": ("Plate", "Plate heater median", "%", 0, 6),
    "sum_power": ("Both heaters", "Total power", "%", 0, 7),
    "HAT": ("Air", "Room temperature", "°C", 1, 3),
    "HAH": ("Air", "Room humidity", "%", 0, 3),
    "BFF": ("Air", "Blower flow", "L/min", 1, 0),
    "AFL": ("Air", "Average flow", "L/min", 1, 1),
    "RCH": ("Air", "Target RH", "%", 0, 4),
    "est_rh": ("Estimate", "RH in the tube", "%", 0, 2),
    "est_mask": ("Estimate", "Water in mask air", "g/m³", 1, 0),
    "est_plate": ("Estimate", "Plate can add", "g/m³", 1, 1),
    "est_power": ("Estimate", "Power allows", "g/m³", 1, 2),
    "est_needed": ("Estimate", "Tube for 100 % RH", "°C", 1, 5),
    "est_cap": ("Estimate", "Tube cap", "°C", 1, 4),
}
ON_AT_START = ("HTT", "HPT", "HTS", "TPA", "PPA", "sum_power", "BFF")
PANELS = ("°C", "%", "L/min", "g/m³")
MIN_SPAN = {"°C": 2, "%": 10, "L/min": 5, "g/m³": 2}


def nice_step(span, count):
    raw = span / count
    power = 1
    while power * 10 <= raw:
        power *= 10
    while power > raw:
        power /= 10
    return next(m * power for m in (1, 2, 5, 10) if m * power >= raw)


class LiveTab(tk.Frame):
    def __init__(self, parent, hvars, csv_toggled):
        super().__init__(parent)
        self.times, self.data = collections.deque(), collections.deque()
        self.series = dict(SERIES)
        extra = 0
        for name, _, _, unit, desc in hvars:            # variables added to the script later
            if name not in self.series:
                self.series[name] = ("Other", desc[:24], UNITS.get(unit, unit), 1, extra % len(COLORS))
                extra += 1
        known = {name for name, *_ in hvars}
        self.series = {k: s for k, s in self.series.items() if k in known or k.startswith(("est_", "sum_"))}

        top = tk.Frame(self)
        top.pack(fill="x", padx=4, pady=4)
        self.on = tk.BooleanVar(value=True)
        tk.Checkbutton(top, text="Update", variable=self.on).pack(side="left")
        self.csv_on = tk.BooleanVar(value=False)
        tk.Checkbutton(top, text="Log to CSV", variable=self.csv_on,
                       command=csv_toggled).pack(side="left", padx=(4, 12))
        self.coupling, self.min_tube = tk.StringVar(value="0.27"), tk.StringVar(value="16")
        for label, var, width in (("Coupling", self.coupling, 6), ("Min tube °C", self.min_tube, 4)):
            tk.Label(top, text=label).pack(side="left")
            tk.Entry(top, textvariable=var, width=width).pack(side="left", padx=(2, 10))

        table = tk.Frame(self)
        table.pack(fill="x", padx=4)
        self.ticks, self.value_lbl = {}, {}
        rows, seen = [0, 0], {}
        for key, (group, label, unit, _, color) in self.series.items():
            side = 0 if group in ("Tube", "Plate", "Both heaters") else 1
            col = side * 5
            if group not in seen:
                seen[group] = True
                tk.Label(table, text=group, font=("Segoe UI", 9, "bold"), anchor="w").grid(
                    row=rows[side], column=col, columnspan=4, sticky="w", pady=(4 if rows[side] else 0, 0))
                rows[side] += 1
            self.ticks[key] = tk.BooleanVar(value=key in ON_AT_START)
            mark = tk.Canvas(table, width=16, height=10, highlightthickness=0)
            mark.create_line(1, 5, 15, 5, fill=COLORS[color], width=3)
            mark.grid(row=rows[side], column=col, padx=(6, 0))
            tk.Checkbutton(table, text=label, variable=self.ticks[key], command=self.draw, pady=0, bd=0).grid(
                row=rows[side], column=col + 1, sticky="w")
            value = tk.Label(table, text="–", width=7, anchor="e", font=("Segoe UI", 10, "bold"))
            value.grid(row=rows[side], column=col + 2, sticky="e")
            tk.Label(table, text=unit, fg=MUTED, anchor="w", width=6).grid(row=rows[side], column=col + 3, sticky="w")
            self.value_lbl[key] = value
            rows[side] += 1
        table.columnconfigure(4, minsize=16)
        self.state_lbl = tk.Label(self, anchor="w", justify="left", fg=MUTED)
        self.state_lbl.pack(fill="x", padx=4, pady=(4, 2))

        bar = tk.Frame(self)
        bar.pack(fill="x", padx=4)
        tk.Label(bar, text="Chart: last").pack(side="left")
        self.minutes = tk.StringVar(value="5")
        self.span = 300.0
        self.span_box = ttk.Combobox(bar, textvariable=self.minutes, width=5,
                                     values=("1", "2", "5", "10", "15", "30", "60", "120", "240", "480", "720"))
        self.span_box.pack(side="left", padx=4)
        for ev in ("<<ComboboxSelected>>", "<Return>", "<FocusOut>"):
            self.span_box.bind(ev, self._span_changed)
        tk.Label(bar, text="minutes").pack(side="left")
        tk.Button(bar, text="Clear chart", command=self.clear).pack(side="right")
        self.chart = tk.Canvas(self, bg=SURFACE, height=400, width=600, highlightthickness=1,
                               highlightbackground="#cccccc")
        self.chart.pack(fill="both", expand=True, padx=4, pady=4)
        self.chart.bind("<Configure>", lambda e: self.draw())
        self.chart.bind("<Motion>", lambda e: self._hover(e.x, e.y))
        self.chart.bind("<Leave>", lambda e: self._hover(None, None))
        self.mouse, self.frame, self.drawn = (None, None), None, 0.0

    # ---- data
    def add(self, values, state_text):
        """One reading: {key: number or None}."""
        now = time.time()
        self.times.append(now)
        self.data.append(values)
        while now - self.times[0] > KEEP_S:
            self.times.popleft()
            self.data.popleft()
        for key, lbl in self.value_lbl.items():
            lbl.configure(text=self._text(key, values.get(key)), fg=INK)
        self.state_lbl.configure(text=state_text, fg=MUTED)
        if now - self.drawn >= self.span / 600:         # long spans move less than a pixel per second
            self.draw()

    def offline(self, text):
        """Not connected or a failed read: grey the old values, keep the chart."""
        for lbl in self.value_lbl.values():
            lbl.configure(fg="#aaaaaa")
        self.state_lbl.configure(text=text, fg="#b00000")

    def clear(self):
        self.times.clear()
        self.data.clear()
        self.draw()

    def _text(self, key, v):
        return "–" if v is None else f"{v:.{self.series[key][3]}f}"

    def _span_changed(self, _event=None):
        try:
            m = float(self.minutes.get().replace(",", "."))
        except ValueError:
            m = 0
        if 0.5 <= m <= KEEP_S / 60:
            self.span = m * 60
        self.minutes.set(f"{self.span / 60:g}")
        self.draw()

    # ---- drawing
    def draw(self):
        c = self.chart
        c.delete("all")
        self.drawn = time.time()
        self.frame = None
        w, h = c.winfo_width(), c.winfo_height()
        on = [k for k in self.series if self.ticks[k].get()]
        units = [u for u in PANELS if any(self.series[k][2] == u for k in on)]
        units += sorted({self.series[k][2] for k in on} - set(units))
        if not on or not self.times or w < 250 or h < 80:
            c.create_text(w // 2, h // 2, fill=MUTED, font=("Segoe UI", 10),
                          text="Tick a value to see it here" if not on else "No readings yet")
            return
        left, right, bottom, head, gap = 44, w - 128, h - 22, 18, 6
        need = [head + 13 * max(2, sum(self.series[k][2] == u for k in on)) for u in units]   # room for the names
        spare = (bottom - gap * (len(units) - 1) - sum(need)) / len(units)
        top = 0
        end = self.times[-1]
        start = end - self.span
        first = max(bisect.bisect_left(self.times, start) - 1, 0)
        n = len(self.times)
        times = [self.times[i] for i in range(first, n)] if first < n // 2 else list(self.times)[first:]
        data = list(self.data)[first:]
        x_of = lambda t: left + (t - start) / self.span * (right - left)
        self._time_axis(start, end, x_of, left, right, bottom)
        panels = []
        for i, unit in enumerate(units):
            y0, y1 = top + head, top + max(need[i] + spare, head + 10)
            top = y1 + gap
            keys = [k for k in on if self.series[k][2] == unit]
            panels.append((keys, *self._panel(unit, keys, times, data, x_of, left, right, y0, y1)))
        self.frame = (times, data, x_of, start, left, right, bottom, panels)
        self._hover(*self.mouse)

    def _time_axis(self, start, end, x_of, left, right, bottom):
        step = next((s for s in (10, 20, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800)
                     if self.span / s <= (right - left) / 62), 21600)
        zone = round(time.mktime(time.gmtime(end)) - int(end))      # so that ticks fall on round local times
        t = ((start - zone) // step + 1) * step + zone
        while t <= end:
            x = x_of(t)
            self.chart.create_line(x, 0, x, bottom, fill=GRID)
            self.chart.create_text(x, bottom + 11, text=time.strftime("%H:%M:%S" if step < 60 else "%H:%M",
                                   time.localtime(t)), fill=MUTED, font=("Segoe UI", 8))
            t += step

    def _panel(self, unit, keys, times, data, x_of, left, right, y0, y1):
        c = self.chart
        start = times[-1] - self.span
        seen = [d[k] for t, d in zip(times, data) if t >= start for k in keys if d.get(k) is not None]
        lo, hi = (min(seen), max(seen)) if seen else (0, 1)
        short = MIN_SPAN.get(unit, 1) - (hi - lo)
        if short > 0:
            lo, hi = lo - short / 2, hi + short / 2
            if seen and min(seen) >= 0 > lo:
                lo, hi = 0, hi - lo
        pad = (hi - lo) * 0.06
        lo, hi = lo - pad, hi + pad
        y_of = lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)
        step = nice_step(hi - lo, max(2, (y1 - y0) / 22))
        v = (lo // step + 1) * step
        while v <= hi:
            y = y_of(v)
            c.create_line(left, y, right, y, fill=GRID)
            c.create_text(left - 5, y, text=f"{v:.1f}" if step < 1 else f"{v:.0f}", anchor="e", fill=MUTED,
                          font=("Segoe UI", 8))
            v += step
        c.create_text(4, y0 - 9, text=unit, anchor="w", fill=MUTED, font=("Segoe UI", 8, "bold"))
        c.create_line(left, y1, right, y1, fill="#bbbbbb")
        ends = []
        for k in keys:
            color = COLORS[self.series[k][4]]
            for line in self._lines(k, times, data, x_of, y_of, left):
                if len(line) == 1:
                    line = [line[0], (line[0][0] + 1, line[0][1])]
                c.create_line(*[v for p in line for v in p], fill=color, width=2)
            if data[-1].get(k) is not None:
                ends.append([y_of(data[-1][k]), k])
        ends.sort()
        for a, b in zip(ends, ends[1:]):                # names next to the line ends, kept apart
            b[0] = max(b[0], a[0] + 13)
        over = ends[-1][0] - (y1 - 5) if ends else 0
        for e in reversed(ends):
            if over <= 0:
                break
            e[0] -= over
            i = ends.index(e)
            over = 13 - (e[0] - ends[i - 1][0]) if i else 0
        for y, k in ends:
            c.create_line(right + 5, y, right + 13, y, fill=COLORS[self.series[k][4]], width=3)
            c.create_text(right + 17, y, text=self.series[k][1], anchor="w", fill=INK, font=("Segoe UI", 8))
        return y_of, y0, y1

    def _lines(self, key, times, data, x_of, y_of, left):
        """Polylines for one value: broken at pauses, at most a low and a high point per pixel."""
        out, line, last = [], [], None
        column, lo, hi = None, None, None

        def flush():
            if column is not None:
                line.extend([lo, hi] if lo[0] <= hi[0] else [hi, lo])
        for t, d in zip(times, data):
            v = d.get(key)
            if v is None or (last is not None and t - last > GAP_S):
                flush()
                if line:
                    out.append(line)
                line, column = [], None
            last = t
            if v is None:
                continue
            p = (max(x_of(t), left), y_of(v))
            if int(p[0]) != column:
                flush()
                column, lo, hi = int(p[0]), p, p
            else:
                lo, hi = (p if p[1] < lo[1] else lo), (p if p[1] >= hi[1] else hi)
        flush()
        if line:
            out.append(line)
        return out

    def _hover(self, mx, my):
        """Crosshair on the nearest reading, with all values of that moment."""
        c = self.chart
        c.delete("hover")
        self.mouse = (mx, my)
        if mx is None or not self.frame:
            return
        times, data, x_of, start, left, right, bottom, panels = self.frame
        if not left <= mx <= right:
            return
        t = start + (mx - left) / (right - left) * self.span
        i = bisect.bisect_left(times, t)
        i = min((j for j in (i - 1, i) if 0 <= j < len(times)), key=lambda j: abs(times[j] - t))
        if abs(times[i] - t) > max(GAP_S, self.span / 100) or times[i] < start:
            return
        x = x_of(times[i])
        c.create_line(x, 0, x, bottom, fill="#888888", tags="hover")
        rows = []
        for keys, y_of, _, _ in panels:
            for k in keys:
                v = data[i].get(k)
                if v is None:
                    continue
                color = COLORS[self.series[k][4]]
                y = y_of(v)
                c.create_oval(x - 4, y - 4, x + 4, y + 4, fill=color, outline=SURFACE, width=2, tags="hover")
                rows.append((color, f"{self._text(k, v)} {self.series[k][2]}", self.series[k][1]))
        wide, high = 206, 22 + 15 * len(rows)
        bx = x + 12 if x + 12 + wide < right else x - 12 - wide
        by = max(2, min(my - high // 2, bottom - high))
        c.create_rectangle(bx, by, bx + wide, by + high, fill=SURFACE, outline="#bbbbbb", tags="hover")
        c.create_text(bx + 8, by + 11, text=time.strftime("%H:%M:%S", time.localtime(times[i])), anchor="w",
                      fill=MUTED, font=("Segoe UI", 8), tags="hover")
        for n, (color, value, name) in enumerate(rows):
            y = by + 26 + 15 * n
            c.create_line(bx + 8, y, bx + 18, y, fill=color, width=3, tags="hover")
            c.create_text(bx + 84, y, text=value, anchor="e", fill=INK, font=("Segoe UI", 9, "bold"), tags="hover")
            c.create_text(bx + 92, y, text=name, anchor="w", fill=MUTED, font=("Segoe UI", 8), tags="hover")
