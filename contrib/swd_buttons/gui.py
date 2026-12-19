#!/usr/bin/env python3
"""Small window for the SWD button injector.

Connect starts press-buttons.sh (OpenOCD) and talks to it on Tcl port 6666.
Runs on Windows (starts OpenOCD through wsl.exe) or inside WSL/Linux.
"""
import os
import queue
import re
import struct
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

from screen import Screen
from mock import Mock
from settings import Failed, Settings, Writer
from settings_tab import SettingsTab

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PORT = 6666
ON_WINDOWS = sys.platform == "win32"

# Humid Start live values: the variable table is read from read-humid-start.sh
# so both stay in step; the estimate below mirrors that script's awk code.
HUMID_SCRIPT = os.path.join(REPO, "read-humid-start.sh")
INPUTS_VPTR = 0x20013F60
STOCK_VTABLE = 0x080F43AC
MAGIC = 0x50555754
# Same columns and formats as read-humid-start.sh -o
CSV_HEADER = ("time,HTS,HTT,TPA,HPT,PPA,HPM,AFL,HAT,HAH,RCH,phase,minutes,cap,"
              "setpoint,rh_est,flow,needed_tube")


def load_humid_vars():
    try:
        text = open(HUMID_SCRIPT, encoding="utf-8").read()
    except OSError:
        return []
    m = re.search(r"^VARIABLES='\n(.*?)^'", text, re.S | re.M)
    out = []
    for line in (m.group(1) if m else "").splitlines():
        f = line.split()
        if len(f) >= 5:
            out.append((f[0], int(f[1], 16), float(f[2]), f[3], " ".join(f[4:])))
    return out


def s32(n):
    return n - (1 << 32) if n >= 1 << 31 else n


def f32(n):
    return struct.unpack("<f", struct.pack("<I", n))[0]


def ahsat(t):
    return 4.61 + t * (0.436 + t * (0.00122 + t * 0.000427))


def humid_report(v, st, coupling, min_tube, st_addr=0):
    """Text like read-humid-start.sh prints. v: name -> value; st: 14 state words or None."""
    lines = []
    k0 = k1 = 0.0
    phase = "not active (stock vtable: Humid Start not in this build or not called yet)"
    minutes = 0
    if st:
        minutes, done, capping, capped = st[7], st[8], st[9], st[10]
        k0, k1 = f32(st[12]), f32(st[13])
        if not done and capping:
            phase = "warm-up: tube capped"
        elif not done:
            phase = "warm-up: checking (not capped now)"
        elif capping:
            phase = "hand-off: model aims at the tube setting"
        else:
            phase = "ended: stock"
        lines += ["", f"Humid Start state at {st_addr:#x}",
                  f"  phase      {phase}",
                  f"  minutes    {minutes} of 60",
                  f"  done {done}  capping {capping}  capped {capped}",
                  f"  setpoints  {f32(st[11]):.2f} (tube setting + target RH)",
                  f"  k0 {k0:.4f}  k1 {k1:.6f} (device calibration)"]
    else:
        lines += ["", f"Humid Start: {phase}"]
    g = lambda k: v.get(k, 0.0)
    amb = g("HAT")
    room = g("HAH") / 100 * ahsat(amb)
    plate_bound = ahsat(amb + coupling * (g("HPT") - amb)) - ahsat(amb)
    added, power = plate_bound, -1.0
    if k1 > 0 and g("AFL") >= 8:
        power = (g("PPA") / 100 - k0) / (k1 * g("AFL"))
        added = min(added, power)
    added = max(added, 0.0)
    ah = room + added
    target = g("RCH") / 100
    if target <= 0 or target > 1.25:
        target = 0.85
    lo, hi = max(min_tube, 16), g("HTS")
    for _ in range(16):
        mid = (lo + hi) / 2
        if target * ahsat(mid) < ah:
            lo = mid
        else:
            hi = mid
    cap = (lo + hi) / 2
    setp = cap
    if setp < g("HTT"):
        setp = min(g("HTT"), g("HTS"))
    wah = room + max(plate_bound, 0.0)
    lo, hi = 16, g("HTS")
    for _ in range(16):
        mid = (lo + hi) / 2
        if ahsat(mid) < wah:
            lo = mid
        else:
            hi = mid
    needed = (lo + hi) / 2
    rh = 100 * ah / ahsat(g("HTT")) if ahsat(g("HTT")) else 0
    lines += ["", f"Estimate (coupling {coupling:.2f})",
              f"  plate bound  {plate_bound:6.1f} g/m3",
              f"  power bound  {power:6.1f} g/m3 (PPA)" if power >= 0 else
              "  power bound       - (needs k0/k1 and flow >= 8 L/min)",
              f"  mask air     {ah:6.1f} g/m3, RH at measured tube {rh:.0f}% (target {100 * target:.0f}%)",
              f"  warm-up tube {needed:6.1f} degC needed for 100 % RH (plate bound)",
              f"  cap          {cap:6.1f} degC" + (" (at the setting: no cap)" if cap + 0.01 >= g("HTS") else "")]
    if phase == "warm-up: tube capped":
        lines.append(f"  tube setpoint {setp:5.1f} degC (the cap, or the tube if warmer)")
    capped_now = phase == "warm-up: tube capped"
    csv = ("%s,%.1f,%.1f,%d,%.1f,%d,%d,%.2f,%.1f,%.1f,%d,%s,%d,%.2f,%.2f,%.1f,%.1f,%.1f" % (
        time.strftime("%H:%M:%S"), g("HTS"), g("HTT"), g("TPA"), g("HPT"), g("PPA"), g("HPM"),
        g("AFL"), g("HAT"), g("HAH"), g("RCH"), phase, minutes, cap,
        setp if capped_now else g("HTS"), rh, g("BFF"), needed))
    return "\n".join(lines), csv


class LinkLost(Exception):
    """OpenOCD or the ST-Link is gone; the connection has to be made again."""


PID_FILE = os.path.join(REPO, "tmp", "swd-buttons-openocd.pid")


def wsl(*args):
    """Run a short command in WSL (or here on Linux); returns stdout, never raises."""
    cmd = (["wsl.exe", "--exec"] if ON_WINDOWS else []) + list(args)
    try:
        return subprocess.run(cmd, capture_output=True, timeout=10,
                              creationflags=subprocess.CREATE_NO_WINDOW if ON_WINDOWS else 0
                              ).stdout.decode(errors="replace")
    except Exception:
        return ""


class Ocd:
    """OpenOCD process plus one Tcl connection, used from the worker thread only."""

    def __init__(self, log):
        self.log = log
        self.proc = None
        self.sock = None
        self.exited = False
        self.trouble = None

    def start(self):
        self.kill_stale()
        script = "./contrib/swd_buttons/press-buttons.sh"
        # press-buttons.sh execs openocd, so $$ is OpenOCD's own PID in WSL.
        inner = f"echo OCDPID=$$; exec {script}"
        if ON_WINDOWS:
            cmd = ["wsl.exe", "--cd", REPO, "--exec", "bash", "-c", inner]
            flags = subprocess.CREATE_NO_WINDOW
        else:
            cmd = ["bash", "-c", inner]
            flags = 0
        self.exited = False
        self.trouble = None
        self.proc = subprocess.Popen(
            cmd, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, creationflags=flags)
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()
        deadline = time.time() + 25
        while time.time() < deadline:
            if self.exited or self.proc.poll() is not None:
                raise RuntimeError("OpenOCD stopped (see log; is the ST-Link plugged in?)")
            try:
                self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=1)
                return
            except OSError:
                time.sleep(0.3)
        raise RuntimeError("no Tcl port after 25 s")

    def _pump(self, proc):
        # Always drain OpenOCD's output so it can never block on a full pipe.
        for raw in proc.stdout:
            line = raw.decode(errors="replace").rstrip()
            if line.startswith("OCDPID="):
                os.makedirs(os.path.dirname(PID_FILE), exist_ok=True)
                with open(PID_FILE, "w") as f:
                    f.write(line[7:])
                continue
            low = line.lower()
            if "communication failure" in low or "examination failed" in low:
                self.trouble = line
            self.log(line)
        self.exited = True
        self.log("OpenOCD exited")

    def kill_stale(self):
        """Stop an OpenOCD this window started earlier and that is still running."""
        try:
            pid = open(PID_FILE).read().strip()
        except OSError:
            return
        if pid.isdigit() and wsl("ps", "-p", pid, "-o", "comm=").strip() == "openocd":
            self.log(f"stopping the OpenOCD left from before (pid {pid})")
            wsl("kill", pid)
            time.sleep(1)
        try:
            os.remove(PID_FILE)
        except OSError:
            pass

    def cmd(self, text, timeout=5.0):
        if not self.sock or self.exited:
            raise LinkLost("OpenOCD is not running")
        try:
            self.sock.settimeout(timeout)
            self.sock.sendall(text.encode() + b"\x1a")
            buf = b""
            while not buf.endswith(b"\x1a"):
                d = self.sock.recv(4096)
                if not d:
                    raise LinkLost("OpenOCD closed the connection")
                buf += d
        except (OSError, socket.timeout) as e:
            raise LinkLost(f"no answer from OpenOCD ({e or 'timeout'})")
        return buf.rstrip(b"\x1a").decode(errors="replace").strip()

    def words(self, addr, count=1):
        out = self.cmd(f"read_memory {addr:#x} 32 {count}")
        try:
            return [int(x, 0) for x in out.split()]
        except ValueError:
            raise RuntimeError(out.splitlines()[0] if out else "empty answer")

    def humid(self, hvars, coupling, min_tube):
        out = self.cmd("list " + " ".join(f"[read_memory {a:#x} 32 1]" for _, a, *_ in hvars))
        try:
            raw = [int(x, 0) for x in out.split()]
        except ValueError:
            raise RuntimeError(out.splitlines()[0] if out else "empty answer")
        v, rows = {}, [f"{'Var':<4} {'Value':>9}  {'Unit':<5} Meaning"]
        for (name, _, scale, unit, desc), w in zip(hvars, raw):
            v[name] = s32(w) / scale
            rows.append(f"{name:<4} {v[name]:9.2f}  {unit:<5} {desc}")
        st = None
        vptr = self.words(INPUTS_VPTR)[0]
        if vptr and vptr != STOCK_VTABLE:
            try:
                block = self.words(vptr + 0x48, 14)
            except RuntimeError:
                block = [0]
            if block[0] == MAGIC:
                st = block
        report, csv = humid_report(v, st, coupling, min_tube, vptr)
        return time.strftime("%H:%M:%S") + "\n" + "\n".join(rows) + "\n" + report, csv

    def stop(self):
        if self.sock:
            if not self.exited:
                try:
                    self.cmd("release_all", timeout=2)
                    self.sock.settimeout(2)
                    self.sock.sendall(b"shutdown\x1a")
                except Exception:
                    pass
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None
        if self.proc:
            try:
                self.proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        self.kill_stale()


class MenuDev:
    """What settings.Writer needs (see settings.py), on top of the OpenOCD connection."""

    def __init__(self, app):
        self.app, self.ocd = app, app.ocd
        self.words = self.ocd.words
        self.shown = 0.0

    def _press(self, text, seconds=0.0):
        out = self.ocd.cmd(text, 5 + seconds)
        if self.ocd.trouble:
            raise LinkLost(self.ocd.trouble)
        if out != "ok":
            raise Failed(out.splitlines()[0] if out else "no answer to a button press")

    def knob(self, direction, n):
        self._press(f"knob {direction} {n}", 0.2 * n)

    def push(self):
        self._press("push 150")

    def home(self):
        self._press("home 200")

    def clinical(self):
        self._press("combo {home push} 3300", 3.3)

    def rest(self):
        """After an odd number of detents our own pins still hold both knob lines low."""
        if "A=0 B=0" in self.ocd.cmd("state"):
            self._press("knob cw 1")

    def wait(self, seconds):
        time.sleep(seconds)
        if time.time() - self.shown > 0.4:      # keep the drawing live meanwhile
            self.shown = time.time()
            self.app.show_screen()

    def note(self, text):
        self.app.events.put(("applying", text))
        self.app.events.put(("log", text))

    def stopped(self):
        return self.app.stop_apply.is_set()


class App:
    def __init__(self, root):
        self.root = root
        root.title("AirSense SWD buttons")
        self.events = queue.Queue()
        self.ocd = Ocd(lambda s: self.events.put(("log", s)))
        self.jobs = queue.Queue()
        self.connected = False
        self.screen = Screen()
        self.screen_busy = False
        self.settings = Settings(self.screen)
        self.settings_items = None
        self.settings_busy = False
        self.applying = False
        self.stop_apply = threading.Event()
        threading.Thread(target=self._worker, daemon=True).start()

        pad = dict(padx=4, pady=4)
        left = tk.Frame(root)
        left.pack(side="left", fill="both", expand=True)
        tabs = ttk.Notebook(root)
        tabs.pack(side="right", fill="both", expand=True, padx=4, pady=4)
        self.settings_tab = SettingsTab(tabs, self.apply_settings, self.stop_apply.set)
        tabs.add(self.settings_tab, text="Settings")
        self._build_humid(tabs)
        top = tk.Frame(left)
        top.pack(fill="x", **pad)
        self.conn_btn = tk.Button(top, text="Connect", width=12, command=self.toggle)
        self.conn_btn.pack(side="left")
        self.status = tk.Label(top, text="not connected", fg="gray")
        self.status.pack(side="left", padx=8)
        tk.Button(top, text="Release all", command=lambda: self.send("release_all")).pack(side="right")

        pins = tk.Frame(left)
        pins.pack(fill="x", **pad)
        self.pin_lbl = {}
        for name in ("home", "power", "push", "A", "B"):
            lbl = tk.Label(pins, text=name, width=7, relief="groove", bg="#ddd")
            lbl.pack(side="left", padx=2)
            self.pin_lbl[name] = lbl
        tk.Label(pins, text="(green = pressed / low)").pack(side="left", padx=6)

        hold = tk.Frame(left)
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

        btns = tk.LabelFrame(left, text="Buttons (pressed together, held for the time above)")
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

        knob = tk.LabelFrame(left, text="Knob")
        knob.pack(fill="x", **pad)
        self.steps = tk.StringVar(value="1")
        tk.Button(knob, text="< CCW", width=10, command=lambda: self.knob("ccw")).pack(side="left", padx=3)
        tk.Label(knob, text="steps").pack(side="left")
        tk.Spinbox(knob, from_=1, to=20, width=4, textvariable=self.steps).pack(side="left")
        tk.Button(knob, text="CW >", width=10, command=lambda: self.knob("cw")).pack(side="left", padx=3)
        tk.Label(knob, text="works only from A=1 B=1; else turn one detent by hand",
                 fg="gray").pack(side="left", padx=6)

        sbox = tk.LabelFrame(left, text="Screen (read from the GUI objects)")
        sbox.pack(fill="x", **pad)
        self.mock = Mock(sbox)
        self.mock.canvas.pack(side="right", padx=4, pady=2)
        self.screen_txt = tk.Label(sbox, text="not connected", justify="left", anchor="nw",
                                   font=("Consolas", 10), fg="gray", wraplength=420)
        self.screen_txt.pack(side="left", fill="both", expand=True, padx=4, pady=2)

        self.log = tk.Text(left, height=12, width=90, state="disabled", bg="#111", fg="#ddd")
        self.log.pack(fill="both", expand=True, **pad)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self._drain)
        self.root.after(500, self._poll)
        self.root.after(1000, self._poll_humid)
        self.root.after(1000, self._poll_screen)
        self.root.after(1500, self._poll_settings)

    def _build_humid(self, root):
        self.hvars = load_humid_vars()
        box = tk.Frame(root)
        root.add(box, text="Live values (read-humid-start.sh)")
        row = tk.Frame(box)
        row.pack(fill="x")
        self.humid_on = tk.BooleanVar(value=True)
        tk.Checkbutton(row, text="every 1 s", variable=self.humid_on).pack(side="left")
        tk.Label(row, text="coupling").pack(side="left", padx=(8, 0))
        self.coupling = tk.StringVar(value="0.27")
        tk.Entry(row, textvariable=self.coupling, width=6).pack(side="left")
        tk.Label(row, text="min tube").pack(side="left", padx=(8, 0))
        self.min_tube = tk.StringVar(value="16")
        tk.Entry(row, textvariable=self.min_tube, width=4).pack(side="left")
        self.csv_on = tk.BooleanVar(value=False)
        tk.Checkbutton(row, text="Log to CSV", variable=self.csv_on,
                       command=self._csv_toggled).pack(side="left", padx=(8, 0))
        self.csv_path = None
        self.humid_txt = tk.Text(box, width=82, height=34, font=("Consolas", 9), state="disabled")
        self.humid_txt.pack(fill="both", expand=True)
        if not self.hvars:
            self._set_humid(f"no variable table found in {HUMID_SCRIPT}")
        self.humid_busy = False

    def _csv_toggled(self):
        if self.csv_on.get():
            d = os.path.join(REPO, "tmp")
            os.makedirs(d, exist_ok=True)
            self.csv_path = os.path.join(d, time.strftime("humid-live-%Y%m%d-%H%M%S.csv"))
            with open(self.csv_path, "w", newline="\n") as f:
                f.write(CSV_HEADER + "\n")
            self.write(f"logging to {self.csv_path}")
        else:
            if self.csv_path:
                self.write(f"stopped logging to {self.csv_path}")
            self.csv_path = None

    def _set_humid(self, text):
        if text == getattr(self, "_humid_shown", None):
            return
        self._humid_shown = text
        self.humid_txt.configure(state="normal")
        self.humid_txt.delete("1.0", "end")
        self.humid_txt.insert("end", text)
        self.humid_txt.configure(state="disabled")

    def _poll_humid(self):
        if self.connected and self.humid_on.get() and self.hvars and not self.humid_busy:
            try:
                c, m = float(self.coupling.get()), float(self.min_tube.get())
            except ValueError:
                c, m = 0.27, 16.0
            self.humid_busy = True
            self.jobs.put(("humid", (c, m)))
        self.root.after(1000, self._poll_humid)

    def _poll_screen(self):
        if self.connected and not self.screen_busy:
            self.screen_busy = True
            self.jobs.put(("screen", None))
        self.root.after(500, self._poll_screen)

    def _poll_settings(self):
        if self.connected and not self.settings_busy and not self.applying:
            self.settings_busy = True
            self.jobs.put(("settings", None))
        self.root.after(2000, self._poll_settings)

    def apply_settings(self, changes):
        if self.connected and not self.applying:
            self.applying = True
            self.stop_apply.clear()
            self.settings_tab.set_busy(True, "starting ...")
            self.jobs.put(("apply", changes))

    # --- actions (GUI thread) ------------------------------------------------
    def write(self, s):
        self.log.configure(state="normal")
        self.log.insert("end", s + "\n")
        lines = int(self.log.index("end-1c").split(".")[0])
        if lines > 500:
            self.log.delete("1.0", f"{lines - 500}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def toggle(self):
        self.stop_apply.set()
        self.conn_btn.configure(state="disabled")
        self.jobs.put(("disconnect" if self.connected else "connect", None))

    def send(self, text, show=True):
        if not self.connected:
            self.write("not connected")
            return
        if self.applying:
            self.write("settings are being applied; press Stop first")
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
        self.stop_apply.set()
        self.jobs.put(("quit", None))

    # --- worker thread: all OpenOCD traffic happens here ----------------------
    def _worker(self):
        fails = 0
        while True:
            kind, arg = self.jobs.get()
            try:
                if kind == "connect":
                    self.events.put(("status", "connecting..."))
                    self.ocd.start()
                    self.screen.pages, self.settings_items = [], None
                    self.connected = True
                    fails = 0
                    self.events.put(("status", "connected"))
                elif kind == "disconnect":
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("status", "not connected"))
                elif kind == "cmd":
                    if not self.connected:
                        continue
                    text, show = arg
                    timeout = 5.0
                    m = re.match(r"combo \{.*\} (\d+)$", text)
                    if m:
                        timeout += int(m.group(1)) / 1000
                    m = re.match(r"knob \w+ (\d+)$", text)
                    if m:
                        timeout += int(m.group(1)) * 0.2
                    out = self.ocd.cmd(text, timeout)
                    if text == "state":
                        if out.startswith("home="):
                            fails = 0
                            self.events.put(("state", out))
                        else:
                            raise RuntimeError(out.splitlines()[0] if out else "empty answer")
                    if show:
                        self.events.put(("log", f"> {text}\n{out}" if out else f"> {text}"))
                elif kind == "humid":
                    if self.connected:
                        self.events.put(("humid", self.ocd.humid(self.hvars, *arg)))
                        fails = 0
                    else:
                        self.events.put(("humid", None))
                elif kind == "screen":
                    if self.connected:
                        self.show_screen()
                    else:
                        self.events.put(("screen", None))
                elif kind == "settings":
                    self.events.put(("settings", self._read_settings() if self.connected else None))
                elif kind == "apply":
                    self._apply(arg)
                elif kind == "quit":
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("quit", None))
                    return
                if self.connected and self.ocd.trouble:
                    raise LinkLost(self.ocd.trouble)
            except LinkLost as e:
                self._lost(str(e))
            except Exception as e:
                if kind == "connect":
                    self.events.put(("log", f"error: {e}"))
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("status", "not connected"))
                    continue
                if kind == "screen":
                    self.events.put(("screen", f"read failed: {e}"))
                    fails += 1
                    if fails >= 3:
                        self._lost(f"3 reads in a row failed: {e}")
                    continue
                if kind == "settings":
                    self.events.put(("settings_err", f"reading the settings failed: {e}"))
                    fails += 1
                    if fails >= 3:
                        self._lost(f"3 reads in a row failed: {e}")
                    continue
                if kind in ("humid", "cmd") and arg and (kind == "humid" or not arg[1]):
                    # a background read failed: show it, give up after 3 in a row
                    fails += 1
                    self.events.put(("humid" if kind == "humid" else "state", None))
                    if kind == "humid":
                        self.events.put(("humid_err", f"read failed: {e}"))
                    if fails >= 3:
                        self._lost(f"3 reads in a row failed: {e}")
                else:
                    self.events.put(("log", f"error: {e}"))

    def show_screen(self):
        snap = self.screen.snapshot(self.ocd.words)
        self.events.put(("screen", (self.screen.text(snap), snap)))

    def _read_settings(self):
        words = self.ocd.words
        if self.settings_items is None:
            self.settings_problem = self.settings.firmware_problem(words)
            self.settings_items = self.settings.load(words)
        standby, mode = self.settings.run_mode(words)
        return {"items": self.settings_items, "state": self.settings.read(words, self.settings_items),
                "standby": standby, "mode": mode, "problem": self.settings_problem}

    def _apply(self, changes):
        """Write the changes one by one; the first failure ends it."""
        writer, done, result = Writer(self.screen, MenuDev(self)), 0, None
        try:
            if not self.connected:
                raise Failed("not connected")
            writer.begin()
            problem = None
            for item, key in changes:
                try:
                    writer.set(item, key)
                except Failed as e:
                    problem = f"{item['name']}: {e}"
                    break
                done += 1
                self.events.put(("log", f"{item['name']} = {writer.label(item, key)}: saved"))
            try:
                writer.finish()
            except Failed as e:
                problem = problem or f"could not go back to the home screen: {e}"
            if problem:
                raise Failed(problem)
            result = f"{done} change{'s' * (done != 1)} saved and checked."
        except Failed as e:
            result = f"{done} of {len(changes)} saved, then stopped. {e}"
        except Exception as e:
            result = f"{done} of {len(changes)} saved, then an error: {e}. Check the device."
            raise
        finally:
            self.events.put(("applied", result))
        self.events.put(("settings", self._read_settings()))

    def _lost(self, why):
        self.connected = False
        self.events.put(("log", f"connection lost: {why}"))
        self.ocd.stop()
        self.events.put(("status", "connection lost"))
        self.events.put(("state", None))
        self.events.put(("humid", None))
        self.events.put(("screen", None))
        self.events.put(("settings", None))
        self.events.put(("humid_err", f"connection lost: {why}\n\nCheck the ST-Link, then press Connect."))

    def _drain(self):
        try:
            while True:
                kind, arg = self.events.get_nowait()
                if kind == "log":
                    self.write(arg)
                elif kind == "status":
                    ok = arg == "connected"
                    color = "green" if ok else "red" if arg == "connection lost" else "gray"
                    self.status.configure(text=arg, fg=color)
                    busy = arg.endswith("...")
                    self.conn_btn.configure(state="disabled" if busy else "normal",
                                            text="Disconnect" if ok else "Connect")
                    if not ok:
                        self.settings_tab.update_data(None)
                        for lbl in self.pin_lbl.values():
                            lbl.configure(bg="#ddd")
                elif kind == "state" and arg is None:
                    for lbl in self.pin_lbl.values():
                        lbl.configure(bg="#ddd")
                elif kind == "state":
                    for part in arg.split():
                        if "=" in part:
                            k, v = part.split("=", 1)
                            if k in self.pin_lbl:
                                self.pin_lbl[k].configure(bg="#6c6" if v == "0" else "#eee")
                elif kind == "humid":
                    self.humid_busy = False
                    if isinstance(arg, tuple):
                        text, line = arg
                        self._set_humid(text)
                        if self.csv_path:
                            with open(self.csv_path, "a", newline="\n") as f:
                                f.write(line + "\n")
                    elif arg:
                        self._set_humid(arg)
                elif kind == "screen":
                    self.screen_busy = False
                    text, snap = arg if isinstance(arg, tuple) else (arg, None)
                    self.screen_txt.configure(text=text or "not connected", fg="black" if text else "gray")
                    self.mock.draw(snap)
                elif kind == "humid_err":
                    self._set_humid(arg)
                elif kind == "settings":
                    self.settings_busy = False
                    self.settings_tab.update_data(arg)
                elif kind == "settings_err":
                    self.settings_busy = False
                    self.write(arg)
                elif kind == "applying":
                    self.settings_tab.set_busy(True, arg + " ...")
                elif kind == "applied":
                    self.applying = False
                    self.settings_tab.set_busy(False, arg)
                    self.write(arg)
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
