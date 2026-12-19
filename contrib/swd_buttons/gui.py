#!/usr/bin/env python3
"""Small window for the SWD button injector.

Connect starts press-buttons.sh (OpenOCD) and talks to it on Tcl port 6666.
Runs on Windows (starts OpenOCD through wsl.exe) or inside WSL/Linux.
"""
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PORT = 6666
ON_WINDOWS = sys.platform == "win32"


class Ocd:
    """OpenOCD process plus one Tcl connection, used from the worker thread."""

    def __init__(self, log):
        self.log = log
        self.proc = None
        self.sock = None

    def start(self):
        script = "./contrib/swd_buttons/press-buttons.sh"
        if ON_WINDOWS:
            cmd = ["wsl.exe", "--cd", REPO, "--exec", "bash", script]
            flags = subprocess.CREATE_NO_WINDOW
        else:
            cmd = ["bash", script]
            flags = 0
        self.proc = subprocess.Popen(
            cmd, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, creationflags=flags)
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("OpenOCD exited (see log)")
            try:
                self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=1)
                self.sock.settimeout(30)
                return
            except OSError:
                time.sleep(0.3)
        raise RuntimeError("no Tcl port after 20 s")

    def _pump(self, proc):
        for raw in proc.stdout:
            self.log(raw.decode(errors="replace").rstrip())

    def cmd(self, text):
        if not self.sock:
            raise RuntimeError("not connected")
        self.sock.sendall(text.encode() + b"\x1a")
        buf = b""
        while not buf.endswith(b"\x1a"):
            d = self.sock.recv(4096)
            if not d:
                self.sock = None
                raise RuntimeError("connection closed")
            buf += d
        return buf.rstrip(b"\x1a").decode(errors="replace").strip()

    def stop(self):
        if self.sock:
            try:
                self.cmd("release_all")
            except Exception:
                pass
            try:
                self.sock.sendall(b"shutdown\x1a")
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        if self.proc:
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None


class App:
    def __init__(self, root):
        self.root = root
        root.title("AirSense SWD buttons")
        self.events = queue.Queue()
        self.ocd = Ocd(lambda s: self.events.put(("log", s)))
        self.jobs = queue.Queue()
        self.connected = False
        threading.Thread(target=self._worker, daemon=True).start()

        pad = dict(padx=4, pady=4)
        top = tk.Frame(root)
        top.pack(fill="x", **pad)
        self.conn_btn = tk.Button(top, text="Connect", width=12, command=self.toggle)
        self.conn_btn.pack(side="left")
        self.status = tk.Label(top, text="not connected", fg="gray")
        self.status.pack(side="left", padx=8)
        tk.Button(top, text="Release all", command=lambda: self.send("release_all")).pack(side="right")

        pins = tk.Frame(root)
        pins.pack(fill="x", **pad)
        self.pin_lbl = {}
        for name in ("home", "power", "push", "A", "B"):
            lbl = tk.Label(pins, text=name, width=7, relief="groove", bg="#ddd")
            lbl.pack(side="left", padx=2)
            self.pin_lbl[name] = lbl
        tk.Label(pins, text="(green = pressed / low)").pack(side="left", padx=6)

        hold = tk.Frame(root)
        hold.pack(fill="x", **pad)
        tk.Label(hold, text="Hold (ms):").pack(side="left")
        self.ms = tk.StringVar(value="200")
        tk.Entry(hold, textvariable=self.ms, width=7).pack(side="left")
        for v in (200, 1000, 3000, 5000):
            tk.Button(hold, text=f"{v / 1000:g} s",
                      command=lambda v=v: self.ms.set(str(v))).pack(side="left", padx=2)
        self.allow_power = tk.BooleanVar(value=False)
        tk.Checkbutton(hold, text="Allow Power (starts/stops therapy)",
                       variable=self.allow_power).pack(side="left", padx=10)

        btns = tk.LabelFrame(root, text="Buttons (pressed together, held for the time above)")
        btns.pack(fill="x", **pad)
        combos = [
            ("Home", ["home"]), ("Knob push", ["push"]), ("Power", ["power"]),
            ("Home + Push", ["home", "push"]), ("Home + Power", ["home", "power"]),
            ("Push + Power", ["push", "power"]), ("Home + Push + Power", ["home", "push", "power"]),
        ]
        for i, (label, names) in enumerate(combos):
            red = "power" in names
            b = tk.Button(btns, text=label, width=18, fg="#b00000" if red else "black",
                          command=lambda n=names: self.press(n))
            b.grid(row=i // 3, column=i % 3, padx=3, pady=3)

        knob = tk.LabelFrame(root, text="Knob")
        knob.pack(fill="x", **pad)
        self.steps = tk.StringVar(value="1")
        tk.Button(knob, text="< CCW", width=10, command=lambda: self.knob("ccw")).pack(side="left", padx=3)
        tk.Label(knob, text="steps").pack(side="left")
        tk.Spinbox(knob, from_=1, to=20, width=4, textvariable=self.steps).pack(side="left")
        tk.Button(knob, text="CW >", width=10, command=lambda: self.knob("cw")).pack(side="left", padx=3)
        tk.Label(knob, text="works only from A=1 B=1; else turn one detent by hand",
                 fg="gray").pack(side="left", padx=6)

        self.log = tk.Text(root, height=12, width=90, state="disabled", bg="#111", fg="#ddd")
        self.log.pack(fill="both", expand=True, **pad)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self._drain)
        self.root.after(500, self._poll)

    # --- actions (GUI thread) ------------------------------------------------
    def write(self, s):
        self.log.configure(state="normal")
        self.log.insert("end", s + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def toggle(self):
        self.conn_btn.configure(state="disabled")
        self.jobs.put(("disconnect" if self.connected else "connect", None))

    def send(self, text, show=True):
        if not self.connected:
            self.write("not connected")
            return
        self.jobs.put(("cmd", (text, show)))

    def press(self, names):
        if "power" in names and not self.allow_power.get():
            messagebox.showwarning("Power", "Tick 'Allow Power' first. Power starts/stops therapy.")
            return
        try:
            ms = int(self.ms.get())
        except ValueError:
            self.write("hold must be a number of ms")
            return
        self.send(f"combo {{{' '.join(names)}}} {ms}")

    def knob(self, d):
        try:
            n = int(self.steps.get())
        except ValueError:
            n = 1
        self.send(f"knob {d} {n}")

    def close(self):
        self.jobs.put(("quit", None))

    # --- worker thread: all OpenOCD traffic happens here ----------------------
    def _worker(self):
        while True:
            kind, arg = self.jobs.get()
            try:
                if kind == "connect":
                    self.events.put(("status", "connecting..."))
                    self.ocd.start()
                    self.connected = True
                    self.events.put(("status", "connected"))
                elif kind == "disconnect":
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("status", "not connected"))
                elif kind == "cmd":
                    if not self.connected:
                        continue
                    text, show = arg
                    out = self.ocd.cmd(text)
                    if text == "state":
                        self.events.put(("state", out))
                    if show:
                        self.events.put(("log", f"> {text}\n{out}" if out else f"> {text}"))
                elif kind == "quit":
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("quit", None))
                    return
            except Exception as e:
                self.events.put(("log", f"error: {e}"))
                if kind == "connect" or (kind == "cmd" and not self.ocd.sock):
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("status", "not connected"))

    def _drain(self):
        try:
            while True:
                kind, arg = self.events.get_nowait()
                if kind == "log":
                    self.write(arg)
                elif kind == "status":
                    ok = arg == "connected"
                    self.status.configure(text=arg, fg="green" if ok else "gray")
                    busy = arg.endswith("...")
                    self.conn_btn.configure(state="disabled" if busy else "normal",
                                            text="Disconnect" if ok else "Connect")
                    if not ok:
                        for lbl in self.pin_lbl.values():
                            lbl.configure(bg="#ddd")
                elif kind == "state":
                    for part in arg.split():
                        if "=" in part:
                            k, v = part.split("=", 1)
                            if k in self.pin_lbl:
                                self.pin_lbl[k].configure(bg="#6c6" if v == "0" else "#eee")
                elif kind == "quit":
                    self.root.destroy()
                    return
        except queue.Empty:
            pass
        self.root.after(100, self._drain)

    def _poll(self):
        if self.connected and self.jobs.empty():
            self.jobs.put(("cmd", ("state", False)))
        self.root.after(500, self._poll)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
