"""The Settings tab of gui.py: shows all menu settings and collects the changes to apply.

Runs in the GUI thread only; gui.py's worker thread does the reading and writing (settings.py).
"""
import tkinter as tk
from tkinter import messagebox, ttk

CHANGED, PLAIN = "#fff2b3", "#ffffff"


class SettingsTab(tk.Frame):
    def __init__(self, parent, apply, stop):
        """apply([(item, key)]) starts writing, stop() asks it to stop."""
        super().__init__(parent)
        self.on_apply, self.on_stop = apply, stop
        self.items, self.state, self.rows, self.pending = [], [], {}, {}
        self.standby, self.mode, self.problem, self.busy = False, "not connected", None, False
        self.layout = None

        top = tk.Frame(self)
        top.pack(fill="x", padx=4, pady=4)
        self.apply_btn = tk.Button(top, text="Apply", width=16, command=self._apply)
        self.apply_btn.pack(side="left")
        self.undo_btn = tk.Button(top, text="Undo changes", command=self._undo)
        self.undo_btn.pack(side="left", padx=4)
        self.stop_btn = tk.Button(top, text="Stop", width=8, fg="#b00000", command=self.on_stop)
        self.stop_btn.pack(side="left")
        self.all_on = tk.BooleanVar(value=False)
        tk.Checkbutton(top, text="also show settings of other modes", variable=self.all_on,
                       command=self._rebuild).pack(side="left", padx=8)
        self.info = tk.Label(self, anchor="w", justify="left", wraplength=560)
        self.info.pack(fill="x", padx=4)

        box = tk.Frame(self)
        box.pack(fill="both", expand=True, padx=4, pady=4)
        self.canvas = tk.Canvas(box, highlightthickness=0, width=580)
        bar = tk.Scrollbar(box, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas)
        self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        for w in (self.canvas, self.body):
            self._wheel(w)
        self._refresh()

    def _wheel(self, w):
        """The wheel scrolls the list everywhere, so it can't change a value by accident."""
        def scroll(e):
            up = e.num == 4 or e.delta > 0
            self.canvas.yview_scroll(-2 if up else 2, "units")
            return "break"
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            w.bind(ev, scroll)

    # ---- from the worker, by way of gui.py
    def update_data(self, data):
        """data: None (not connected) or {"items", "state", "standby", "mode", "problem"}."""
        if data is None:
            self.items, self.state, self.pending = [], [], {}
            self.standby, self.mode, self.problem = False, "not connected", None
        else:
            if data["items"] is not self.items:
                self.items, self.pending = data["items"], {}
            self.state = data["state"]
            self.standby, self.mode, self.problem = data["standby"], data["mode"], data["problem"]
            for i in [i for i, key in self.pending.items() if self.state[i][1] == key]:
                del self.pending[i]
        self._rebuild()

    def set_busy(self, busy, text=""):
        self.busy, self.message = busy, text
        self._refresh()

    message = ""

    # ---- drawing
    def _rebuild(self):
        """Make the rows again when other rows are shown, else only refresh the values."""
        visible = [i for i, (shown, *_) in enumerate(self.state) if shown or self.all_on.get()]
        layout = (id(self.items), tuple(visible), tuple(self.state[i][0] for i in visible))
        if layout != self.layout:
            self.layout = layout
            for w in self.body.winfo_children():
                w.destroy()
            self.rows = {}
            group = None
            for n, i in enumerate(visible):
                it = self.items[i]
                if it["group"] != group:
                    group = it["group"]
                    head = tk.Label(self.body, text=group, font=("Segoe UI", 10, "bold"), anchor="w")
                    head.grid(row=2 * n, column=0, columnspan=3, sticky="w", pady=(8, 2))
                    self._wheel(head)
                name = tk.Label(self.body, text=it["name"], width=20, anchor="w")
                now = tk.Label(self.body, width=16, anchor="w")
                var = tk.StringVar()
                box = ttk.Combobox(self.body, textvariable=var, width=16, height=16,
                                   values=[t for t, _ in it["choices"]])
                for c, w in enumerate((name, now, box)):
                    w.grid(row=2 * n + 1, column=c, sticky="w", padx=(12 if c == 0 else 4, 4), pady=1)
                    self._wheel(w)
                box.bind("<<ComboboxSelected>>", lambda e, i=i: self._picked(i))
                box.bind("<Return>", lambda e, i=i: self._picked(i))
                box.bind("<FocusOut>", lambda e, i=i: self._picked(i))
                self.rows[i] = (name, now, var, box)
        self._refresh()

    def _label(self, i, key):
        return next((t for t, k in self.items[i]["choices"] if k == key), str(key))

    def _refresh(self):
        unlocked = self.standby and not self.problem and not self.busy
        therapy = self.mode == "therapy"
        for i, (name, now, var, box) in self.rows.items():
            shown, key, editable = self.state[i]
            locked = shown and not editable
            now.configure(text=self._label(i, key) + ("  (locked in therapy)" if locked and therapy else
                                                      "  (locked)" if locked else ""))
            name.configure(fg="black" if shown and editable else "gray",
                           bg=CHANGED if i in self.pending else self.body["bg"])
            box.configure(state="normal" if unlocked and shown and editable else "disabled")
            if self.focus_get() is not box:
                var.set(self._label(i, self.pending.get(i, key)))
        n = len(self.pending)
        self.apply_btn.configure(text=f"Apply {n} change{'s' * (n != 1)}" if n else "Apply",
                                 state="normal" if n and unlocked else "disabled")
        self.undo_btn.configure(state="normal" if n and not self.busy else "disabled")
        self.stop_btn.configure(state="normal" if self.busy else "disabled")
        if self.busy:
            text, color = self.message, "#805000"
        elif self.problem:
            text, color = f"Changes are locked: {self.problem}", "#b00000"
        elif not self.standby:
            text, color = (self.mode if self.mode == "not connected" else
                           f"Changes are locked: the device is not in standby or therapy ({self.mode})"), "#b00000"
        elif self.mode == "therapy":
            text, color = self.message or ("Therapy is running: grey settings can't be changed during therapy, "
                                           "the others can, as on the device."), "#805000"
        else:
            text, color = self.message or "Pick new values, then Apply. The tool works the menu on the device.", "black"
        self.info.configure(text=text, fg=color)

    # ---- the user's changes
    def _picked(self, i):
        if i not in self.rows or str(self.rows[i][3]["state"]) == "disabled":
            return
        var = self.rows[i][2]
        text = var.get().strip()
        key = self._find(i, text)
        if key is None:
            self.message = f"{self.items[i]['name']}: {text!r} is not possible"
        elif key == self.state[i][1]:
            self.pending.pop(i, None)
            self.message = ""
        else:
            self.pending[i] = key
            self.message = ""
        var.set(self._label(i, self.pending.get(i, self.state[i][1])))
        self._refresh()

    def _find(self, i, text):
        """Key of a typed value: the exact text, or the same number without its unit."""
        choices = self.items[i]["choices"]
        for t, k in choices:
            if t.lower() == text.lower():
                return k
        try:
            want = float(text.replace(",", "."))
        except ValueError:
            return None
        for t, k in choices:
            digits = t.rstrip("".join({c for c in t if not c.isdigit()}))
            try:
                if abs(float(digits) - want) < 1e-6:
                    return k
            except ValueError:
                pass
        return None

    def _undo(self):
        self.pending, self.message = {}, ""
        self.focus_set()
        self._refresh()

    def _apply(self):
        self.focus_set()
        self.update_idletasks()
        todo = sorted(self.pending.items())
        if not todo:
            return
        lines = [f"{self.items[i]['group']} - {self.items[i]['name']}:  {self._label(i, self.state[i][1])}  ->  "
                 f"{self._label(i, key)}" for i, key in todo]
        if messagebox.askokcancel("Apply settings", "Change these settings on the device?\n\n" + "\n".join(lines)
                                  + "\n\nDon't touch the device while this runs.", icon="warning"):
            self.on_apply([(self.items[i], key) for i, key in todo])
