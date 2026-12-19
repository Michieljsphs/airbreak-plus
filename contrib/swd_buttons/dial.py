"""The knob drawn as a dial: click the middle to push it, scroll over it to turn it."""
import math
import tkinter as tk

SIZE, MID = 150, 75
RIM, CAP = 66, 40               # radius of the dial and of the push button in the middle
STEP = 15                       # degrees the mark moves per detent


class Dial(tk.Canvas):
    def __init__(self, parent, push, turn):
        super().__init__(parent, width=SIZE, height=SIZE, highlightthickness=0)
        self.turn, self.angle, self.notches, self.timer = turn, 0, 0, None
        for i in range(360 // STEP):
            self.create_line(*self._at(RIM + 3, i * STEP), *self._at(RIM + 7, i * STEP), fill="#a0a0a0")
        self._circle(RIM, fill="#4a4d52", outline="#85888c", width=2)
        self.mark = self.create_line(0, 0, 0, 0, fill="#ffffff", width=5, capstyle="round")
        self.cap = self._circle(CAP, fill="#e6e6e6", outline="#2d2f32", width=2, tags="push")
        self.create_text(MID, MID, text="Push", font=("Segoe UI", 11, "bold"), tags="push")
        self.tag_bind("push", "<Button-1>", lambda e: push())
        self.tag_bind("push", "<Enter>", lambda e: self.configure(cursor="hand2"))
        self.tag_bind("push", "<Leave>", lambda e: self.configure(cursor=""))
        self.bind("<MouseWheel>", lambda e: self._wheel(-1 if e.delta > 0 else 1))
        self.bind("<Button-4>", lambda e: self._wheel(-1))      # Linux
        self.bind("<Button-5>", lambda e: self._wheel(1))
        self.turned(0)

    @staticmethod
    def _at(r, deg):
        a = math.radians(deg)
        return MID + r * math.sin(a), MID - r * math.cos(a)

    def _circle(self, r, **kw):
        return self.create_oval(MID - r, MID - r, MID + r, MID + r, **kw)

    def _wheel(self, n):
        """Scrolling down turns right. Notches close together go out as one turn."""
        self.notches += n
        if self.timer is None:
            self.timer = self.after(150, self._send)

    def _send(self):
        n, self.notches, self.timer = self.notches, 0, None
        if n:
            self.turn(n)

    def turned(self, n):
        """The device got n detents (right is positive): move the mark along."""
        self.angle = (self.angle + n * STEP) % 360
        self.coords(self.mark, *self._at(CAP + 8, self.angle), *self._at(RIM - 7, self.angle))

    def pushed(self, on):
        self.itemconfigure(self.cap, fill="#66cc66" if on else "#e6e6e6")
