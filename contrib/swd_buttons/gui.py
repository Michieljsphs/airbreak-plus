#!/usr/bin/env python3
"""Small window for the SWD button injector.

Connect starts press-buttons.sh (OpenOCD) and talks to it on Tcl port 6666.
Runs on Windows (starts OpenOCD through wsl.exe) or inside WSL/Linux.
"""
import collections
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

from dial import Dial
import icons
from screen import Screen, load_labels
from live_tab import LiveTab
from mock import ICONS, Mock
from settings import Failed, Settings, Writer
from settings_tab import SettingsTab
from therapy import Therapy
from macros import Macros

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
COUPLING, MIN_TUBE = 0.27, 16.0         # for the estimate, the defaults of read-humid-start.sh
CSV_HEADER = ("time,HTS,HTT,TPA,HPT,PPA,HPM,AFL,HAT,HAH,RCH,phase,minutes,cap,"
              "setpoint,rh_est,flow,needed_tube,mask,mask_min,mask_max,TIA,TIB")
# Mask pressure: therapy float F[01] (docs/therapy_fvars.md), cmH2O. Read 5 times a second so the
# breaths show; the Live values take the last reading and the lowest and highest of the last 10 s.
FVARS = {"0402": 0x2000E954}       # other SX567 builds: 0x2000E948
MASK_S, MASK_KEEP = 0.2, 10.0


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


def humid_report(v, st, coupling, min_tube):
    """(estimates, Humid Start text, CSV line), computed as read-humid-start.sh does.

    v: name -> value; st: 16 state words or None."""
    k0 = k1 = peak = 0.0
    phase = "not active (stock vtable: Humid Start not in this build or not called yet)"
    text = "Humid Start: not active (not in this build, or not called yet)"
    minutes = 0
    if st:
        minutes, done, capping, capped = st[7], st[8], st[9], st[10]
        # peak: the highest cap this check reached; the payload never goes below it.
        peak, k0, k1 = f32(st[12]), f32(st[13]), f32(st[14])
        if not done and capping:
            phase = "warm-up: tube capped"
        elif not done:
            phase = "warm-up: checking (not capped now)"
        elif capping:
            phase = "hand-off: model aims at the tube setting"
        else:
            phase = "ended: stock"
        text = (f"Humid Start: {phase}, minute {minutes} of 60\n"
                f"k0 {k0:.4f}, k1 {k1:.6f} (device calibration), setpoints {f32(st[11]):.2f}")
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
    if target <= 0 or target > 1:
        target = 0.85
    lo, hi = max(min_tube, 16), g("HTS")
    for _ in range(16):
        mid = (lo + hi) / 2
        if target * ahsat(mid) < ah:
            lo = mid
        else:
            hi = mid
    cap = (lo + hi) / 2
    if phase == "warm-up: tube capped" and peak > cap:
        cap = min(peak, g("HTS"))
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
    if phase == "warm-up: tube capped":
        text += f", tube setpoint {setp:.1f} °C"
    est = {"est_plate": plate_bound, "est_power": power if power >= 0 else None, "est_mask": ah,
           "est_rh": rh, "est_needed": needed,
           # Only while the payload holds the tube at the cap; otherwise the tube follows its setting.
           "est_cap": cap if phase == "warm-up: tube capped" else None,
           "sum_power": g("TPA") + g("PPA")}     # shares of one budget, at most 97 %
    capped_now = phase == "warm-up: tube capped"
    csv = ("%s,%.1f,%.1f,%d,%.1f,%d,%d,%.2f,%.1f,%.1f,%d,%s,%d,%.2f,%.2f,%.1f,%.1f,%.1f" % (
        time.strftime("%H:%M:%S"), g("HTS"), g("HTT"), g("TPA"), g("HPT"), g("PPA"), g("HPM"),
        g("AFL"), g("HAT"), g("HAH"), g("RCH"), phase, minutes, cap,
        setp if capped_now else g("HTS"), rh, g("BFF"), needed))
    return est, text, csv


class LinkLost(Exception):
    """OpenOCD or the ST-Link is gone; the connection has to be made again."""


LOG_FILE = os.path.join(REPO, "tmp", "swd-buttons.log")
TMP = os.path.join(REPO, "tmp")
# Labels for the build on the device: when labels.json is for another build, the window reads the
# flash (read-only, in chunks between the other jobs) and makes tmp/labels-<checksums>.json.
FW_BASE, FW_SIZE, FW_CHUNK = 0x08000000, 0x100000, 8192      # chunk in words (32 KB)
FW_ENDS = (0x0803FFFC, 0x080FFFFC)     # last words of both flash blocks: their checksums
READ_RESULT = re.compile(r"\s*(0x[0-9a-f]+(\s+0x[0-9a-f]+)*|home=.*|(Info : )?(accepting|dropped) .tcl.*)?\s*$")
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
                raise RuntimeError("OpenOCD stopped (is the ST-Link plugged in? Details in tmp/swd-buttons.log)")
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
            if not READ_RESULT.match(line):         # OpenOCD echoes every value that is read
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
        v = {name: (f32(w) if scale == 0 else s32(w) / scale) for (name, _, scale, *_), w in zip(hvars, raw)}
        st = None
        vptr = self.words(INPUTS_VPTR)[0]
        if vptr and vptr != STOCK_VTABLE:
            try:
                block = self.words(vptr + 0x48, 16)
            except RuntimeError:
                block = [0]
            if block[0] == MAGIC:
                st = block
        est, text, csv = humid_report(v, st, coupling, min_tube)
        return {**v, **est}, text, csv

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
        """Nothing to do: `knob` lets go of the lines after every turn."""

    def answer(self):
        """A message is on the device: pass on one press or turn the user made in the window for it."""
        try:
            text = self.app.answers.get_nowait()
        except queue.Empty:
            return
        self._press(text, 5.0)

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
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 1_000_000:
            os.remove(LOG_FILE)
        self.ocd = Ocd(lambda s: self.events.put(("log", s)))
        self.jobs = queue.Queue()
        self.connected = False
        self.screen = Screen()
        self.therapy = Therapy()       # graph buffers are found again on every Connect
        self.last_rh = None            # RH estimate of the Live values, for the therapy header
        self.mask, self.mask_busy = collections.deque(), False     # (time, cmH2O), GUI thread
        self.screen_busy = False
        self.settings = Settings(self.screen)
        self.settings_items = None
        self.labels_note = self.labels_error = None
        self.settings_busy = False
        self.applying = False
        self.stop_apply = threading.Event()
        self.message, self.answers = None, queue.Queue()    # message box on the device; presses for it during Apply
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

        box = tk.LabelFrame(left, text="Buttons and knob")
        box.pack(fill="x", **pad)
        main = tk.Frame(box)
        main.pack(pady=(4, 2))
        big = dict(width=9, height=2, font=("Segoe UI", 10, "bold"))
        tk.Button(main, text="Home", command=lambda: self.press(["home"]), **big).grid(
            row=0, column=0, padx=(4, 14))
        self.dial = Dial(main, lambda: self.press(["push"]), self.knob)
        self.dial.grid(row=0, column=2)
        for col, title, label, sign in ((1, "Turn left", "\u25c0  {}", -1), (3, "Turn right", "{}  \u25b6", 1)):
            side = tk.Frame(main)
            side.grid(row=0, column=col, padx=8)
            tk.Label(side, text=title).pack()
            for n in (1, 8):
                tk.Button(side, text=label.format("1 step" if n == 1 else f"{n} steps"), width=10, font=("Segoe UI", 10),
                          command=lambda n=sign * n: self.knob(n)).pack(pady=3)
        pcol = tk.Frame(main)
        pcol.grid(row=0, column=4, padx=(14, 4))
        power = tk.Button(pcol, text="Power", command=lambda: self.press(["power"]), **big)
        power.pack()
        self.power_btns = [power]
        self.allow_power = tk.BooleanVar(value=False)
        tk.Checkbutton(pcol, text="Allow Power", font=("Segoe UI", 9, "bold"), variable=self.allow_power,
                       command=self._power_toggled).pack(pady=(4, 0))
        self.power_hint = tk.Label(pcol, font=("Segoe UI", 8), fg="#808080")
        self.power_hint.pack()

        both = tk.Frame(box)
        both.pack(fill="x", padx=4, pady=2)
        tk.Label(both, text="Together:", width=9, anchor="w").pack(side="left")
        for label, names in (("Home + Push", ["home", "push"]), ("Home + Power", ["home", "power"]),
                             ("Push + Power", ["push", "power"]), ("All three", ["home", "push", "power"])):
            b = tk.Button(both, text=label, command=lambda n=names: self.press(n))
            b.pack(side="left", padx=2)
            if "power" in names:
                self.power_btns.append(b)

        quick = tk.Frame(box)
        quick.pack(fill="x", padx=4, pady=2)
        tk.Label(quick, text="Shortcut:", width=9, anchor="w").pack(side="left")
        self.macro_btns = []
        for label, name in (("Start warm-up", "warm_up"), ("Stop warm-up", "stop_warm_up"),
                            ("Sleep Report", "sleep_report")):
            b = tk.Button(quick, text=label, command=lambda n=name: self.macro(n))
            b.pack(side="left", padx=2)
            self.macro_btns.append(b)
        self.macro_stop = tk.Button(quick, text="Cancel", fg="#b00000", state="disabled", command=self.stop_apply.set)
        self.macro_stop.pack(side="left", padx=6)

        hold = tk.Frame(box)
        hold.pack(fill="x", padx=4, pady=2)
        tk.Label(hold, text="Press for:", width=9, anchor="w").pack(side="left")
        self.ms = tk.StringVar(value="200")
        for v in (200, 1000, 3000, 5000):
            tk.Radiobutton(hold, text=f"{v / 1000:g} s", variable=self.ms, value=str(v), indicatoron=False,
                           width=5, pady=3, selectcolor="#bcdcf5").pack(side="left", padx=2)
        tk.Entry(hold, textvariable=self.ms, width=6).pack(side="left", padx=(8, 2))
        tk.Label(hold, text="ms").pack(side="left")
        self._power_toggled()

        pins = tk.Frame(box)
        pins.pack(fill="x", padx=4, pady=(2, 5))
        tk.Label(pins, text="Live:", width=9, anchor="w").pack(side="left")
        self.pin_lbl = {}
        for name, label in (("home", "Home"), ("push", "Push"), ("power", "Power"),
                            ("A", "Knob A"), ("B", "Knob B")):
            lbl = tk.Label(pins, text=label, width=7, relief="groove", bg="#ddd")
            lbl.pack(side="left", padx=2)
            self.pin_lbl[name] = lbl
        tk.Label(pins, text="green = pressed", fg="gray").pack(side="left", padx=6)

        sbox = tk.LabelFrame(left, text="Screen (read from the GUI objects)")
        sbox.pack(fill="x", **pad)
        self.mock = Mock(sbox)
        self.mock.canvas.pack(side="right", padx=4, pady=2)
        self.screen_txt = tk.Label(sbox, text="not connected", justify="left", anchor="nw",
                                   font=("Consolas", 10), fg="gray", wraplength=420)
        self.screen_txt.pack(side="left", fill="both", expand=True, padx=4, pady=2)

        self.msg = tk.Label(left, anchor="nw", justify="left", wraplength=700)
        self.msg.pack(fill="x", **pad)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(100, self._drain)
        self.root.after(500, self._poll)
        self.root.after(1000, self._poll_humid)
        self.root.after(1000, self._poll_mask)
        self.root.after(1000, self._poll_screen)
        self.root.after(1500, self._poll_settings)

    def _build_humid(self, root):
        self.hvars = load_humid_vars()
        self.live = LiveTab(root, self.hvars, self._csv_toggled)
        root.add(self.live, text="Live values")
        self.csv_path, self.csv_wait = None, []
        if not self.hvars:
            self.live.offline(f"no variable table found in {HUMID_SCRIPT}")
        self.humid_busy = False

    def _csv_toggled(self):
        """Off ends the file; on starts a new one at the next reading."""
        if not self.live.csv_on.get():
            if self.csv_path:
                self.write(f"stopped logging to {self.csv_path}")
            self.csv_path, self.csv_wait = None, []

    def _csv_add(self, line):
        if not self.csv_path:
            d = os.path.join(REPO, "tmp")
            os.makedirs(d, exist_ok=True)
            self.csv_path = os.path.join(d, time.strftime("humid-live-%Y%m%d-%H%M%S.csv"))
            self.csv_wait = [CSV_HEADER]
            self.write(f"logging to {self.csv_path}")
        self.csv_wait.append(line)
        try:
            with open(self.csv_path, "a", newline="\n") as f:
                f.write("\n".join(self.csv_wait) + "\n")
            self.csv_wait = []
        except OSError:         # locked, for instance open in Excel: the lines wait for the next try
            pass

    def _poll_mask(self):
        if self.connected and self.live.on.get() and not self.mask_busy and not self.applying:
            self.mask_busy = True
            self.jobs.put(("mask", None))
        self.root.after(int(MASK_S * 1000), self._poll_mask)

    def _mask_values(self):
        now = time.time()
        while self.mask and now - self.mask[0][0] > MASK_KEEP:
            self.mask.popleft()
        if not self.mask:
            return {"mask": None, "mask_min": None, "mask_max": None}
        v = [x for _, x in self.mask]
        return {"mask": v[-1], "mask_min": min(v), "mask_max": max(v)}

    def _poll_humid(self):
        if self.connected and self.live.on.get() and self.hvars and not self.humid_busy:
            self.humid_busy = True
            self.jobs.put(("humid", (COUPLING, MIN_TUBE)))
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

    def macro(self, name):
        """Run a shortcut (macros.py) in the worker; it uses the same lock and Stop as Apply."""
        if not self.connected:
            self.write("not connected")
        elif self.applying:
            self.write("busy; press Stop first")
        else:
            self.applying = True
            self.stop_apply.clear()
            self.macro_stop.configure(state="normal")
            self.jobs.put(("macro", name))

    # --- actions (GUI thread) ------------------------------------------------
    def write(self, s):
        """Show one message under the screen; the log file keeps all of them."""
        self.msg.configure(text=s)
        if s:
            self.log(s)

    def log(self, s):
        """OpenOCD's output, button presses and messages, for when something goes wrong."""
        try:
            os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + s.replace("\n", "\n         ") + "\n")
        except OSError:
            pass

    def toggle(self):
        self.allow_power.set(False)         # Power is off again on every Connect and Disconnect
        self._power_toggled()
        self.stop_apply.set()
        self.conn_btn.configure(state="disabled")
        self.jobs.put(("disconnect" if self.connected else "connect", None))

    def send(self, text, show=True):
        if not self.connected:
            self.write("not connected")
            return
        if self.applying:
            if self.message and re.match(r"combo \{push\} |knob ", text):
                self.answers.put(text)
            else:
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

    def knob(self, n):
        """Turn n detents, right when positive."""
        self.send(f"knob {'cw' if n > 0 else 'ccw'} {abs(n)}")

    def _power_toggled(self):
        on = self.allow_power.get()
        for b in self.power_btns:
            b.configure(state="normal" if on else "disabled", fg="#b00000" if on else "black")
        self.power_hint.configure(text="starts/stops therapy" if on else "tick to enable Power",
                                  fg="#b00000" if on else "#808080")

    def _pin(self, name, level):
        """level: "0" pressed, "1" not, None unknown"""
        self.pin_lbl[name].configure(bg={"0": "#6c6", None: "#ddd"}.get(level, "#eee"))
        if name == "push":
            self.dial.pushed(level == "0")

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
                    self.ocd.cmd("release_all")     # whatever a window that was killed still held
                    self.screen.pages, self.settings_items = [], None
                    self.therapy = Therapy()
                    self.connected = True
                    fails = 0
                    self.events.put(("status", "connected"))
                    self.labels_note = self.labels_error = None
                    self._check_labels()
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
                    m = re.match(r"knob (\w+) (\d+)$", text)
                    if m:
                        timeout += int(m.group(2)) * 0.2
                    out = self.ocd.cmd(text, timeout)
                    if m and out == "ok":
                        self.events.put(("turned", int(m.group(2)) * (1 if m.group(1) == "cw" else -1)))
                    if text == "state":
                        if out.startswith("home="):
                            fails = 0
                            self.events.put(("state", out))
                        else:
                            raise RuntimeError(out.splitlines()[0] if out else "empty answer")
                    if show:
                        bad = out not in ("", "ok", "released")
                        self.events.put(("msg" if bad else "log", f"{text}: {out}" if out else text))
                elif kind == "humid":
                    if self.connected:
                        self.events.put(("humid", self.ocd.humid(self.hvars, *arg)))
                        fails = 0
                    else:
                        self.events.put(("humid", None))
                elif kind == "mask":
                    value = None
                    if self.connected:
                        sid = (self.screen.firmware or {}).get("sid", "")
                        base = next((a for v, a in FVARS.items() if v in sid), 0x2000E948)
                        value = struct.unpack("<f", struct.pack("<I", self.ocd.words(base + 4)[0]))[0]
                        fails = 0
                    self.events.put(("mask", value))
                elif kind == "screen":
                    if self.connected:
                        self.show_screen()
                    else:
                        self.events.put(("screen", None))
                elif kind == "settings":
                    self.events.put(("settings", self._read_settings() if self.connected else None))
                elif kind == "apply":
                    self._apply(arg)
                elif kind == "macro":
                    self._macro(arg)
                elif kind == "fwread":
                    if self.connected:
                        self._read_flash(arg)
                elif kind == "labels":
                    path, t0 = arg
                    if not self.connected:
                        self.labels_note = None
                    elif self._use_labels(path, self.ocd.words):
                        self.events.put(("msg", f"labels made for the build on the device in {time.time() - t0:.0f} s"))
                    else:
                        self.labels_note = None
                        self.labels_error = "the labels made from the device do not match it either"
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
                    self.events.put(("msg", f"error: {e}"))
                    self.connected = False
                    self.ocd.stop()
                    self.events.put(("status", "not connected"))
                    continue
                if kind == "mask":
                    self.events.put(("mask", None))
                    fails += 1
                    if fails >= 3:
                        self._lost(f"3 reads in a row failed: {e}")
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
                    self.events.put(("msg", f"error: {e}"))

    # --- labels for the build on the device (worker thread, except _make_labels) ----------
    def _check_labels(self):
        words = self.ocd.words
        if self.settings.firmware_problem(words) is None:
            return
        key = "-".join(f"{words(a)[0]:08x}" for a in FW_ENDS)
        path = os.path.join(TMP, f"labels-{key}.json")
        if os.path.exists(path) and self._use_labels(path, words):
            self.events.put(("log", f"labels for this build: tmp/{os.path.basename(path)}"))
            return
        self.labels_note = "reading the device's firmware to make its labels: 0 %"
        self.events.put(("msg", "labels.json is for another build: reading the firmware from the device (read-only, about 15 s)"))
        self.jobs.put(("fwread", {"key": key, "data": bytearray(), "t0": time.time()}))

    def _read_flash(self, job):
        data = job["data"]
        count = min(FW_CHUNK, (FW_SIZE - len(data)) // 4)
        for w in self.ocd.words(FW_BASE + len(data), count):
            data += w.to_bytes(4, "little")
        self.labels_note = f"reading the device's firmware to make its labels: {len(data) * 100 // FW_SIZE} %"
        if len(data) < FW_SIZE:
            self.jobs.put(("fwread", job))      # back of the queue: presses and polls go in between
        else:
            self.labels_note = "making labels for the build on the device..."
            threading.Thread(target=self._make_labels, args=(job["key"], bytes(data), job["t0"]),
                             daemon=True).start()

    def _make_labels(self, key, image, t0):
        """Own thread: make_labels.py is offline and takes a few seconds."""
        try:
            os.makedirs(TMP, exist_ok=True)
            fw = os.path.join(TMP, f"flash-{key}.bin")
            out = os.path.join(TMP, f"labels-{key}.json")
            with open(fw, "wb") as f:
                f.write(image)
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "make_labels.py"), fw, out],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               creationflags=subprocess.CREATE_NO_WINDOW if ON_WINDOWS else 0)
            if r.returncode or not os.path.exists(out):
                lines = (r.stderr or r.stdout or "no output").strip().splitlines()
                raise RuntimeError(lines[-1] if lines else "failed")
            self.jobs.put(("labels", (out, t0)))
        except Exception as e:
            self.labels_note = None
            self.labels_error = f"making the labels failed: {e}"
            self.events.put(("msg", self.labels_error))

    def _use_labels(self, path, words):
        """Switch to the labels in path if they match the device; else keep the old ones."""
        old = self.screen.labels, self.screen.strings, self.screen.firmware
        self.screen.labels, self.screen.strings, self.screen.firmware = load_labels(path)
        if self.settings.firmware_problem(words) is None:
            self.screen.pages, self.settings_items, self.labels_note = [], None, None
            self.events.put(("icons", None))
            return True
        self.screen.labels, self.screen.strings, self.screen.firmware = old
        return False

    def show_screen(self):
        words = self.ocd.words
        snap = self.screen.snapshot(words)
        text = self.screen.text(snap)
        if snap["current"] is None and not snap["message"]:
            snap["therapy"] = self.therapy.snapshot(words, (self.screen.firmware or {}).get("sid"))
            snap["therapy_off"] = self.settings.run_mode(words)[1] != "therapy"
            if snap["therapy"]:
                text = Therapy.text(snap["therapy"])
            elif snap["therapy_off"]:
                text = "Therapy not running, no menu on the screen"
        self.events.put(("screen", (text, snap)))

    def _read_settings(self):
        words = self.ocd.words
        if self.settings_items is None:
            self.settings_problem = self.settings.firmware_problem(words)
            self.settings_items = self.settings.load(words)
        standby, mode = self.settings.run_mode(words)
        problem = self.settings_problem
        if problem and self.labels_note:
            problem = self.labels_note
        elif problem and self.labels_error:
            problem = f"{problem} ({self.labels_error})"
        return {"items": self.settings_items, "state": self.settings.read(words, self.settings_items),
                "standby": standby, "mode": mode, "problem": problem}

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
                problem = problem or f"could not release the knob: {e}"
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

    def _macro(self, name):
        dev = MenuDev(self)
        dev.note = lambda text: self.events.put(("msg", text))
        macro, result = Macros(self.screen, dev), None
        try:
            if not self.connected:
                raise Failed("not connected")
            result = getattr(macro, name)()
        except Failed as e:
            result = f"Shortcut stopped: {e}"
        except Exception as e:
            result = f"Shortcut stopped by an error: {e}. Check the device."
            raise
        finally:
            dev.rest()
            self.events.put(("macro_done", result))

    def _lost(self, why):
        self.connected = False
        self.events.put(("msg", f"connection lost: {why}"))
        self.ocd.stop()
        self.events.put(("status", "connection lost"))
        self.events.put(("state", None))
        self.events.put(("humid", None))
        self.events.put(("screen", None))
        self.events.put(("settings", None))
        self.events.put(("humid_err", f"connection lost: {why}\nCheck the ST-Link, then press Connect."))

    def _drain(self):
        try:
            while True:
                kind, arg = self.events.get_nowait()
                if kind == "log":
                    self.log(arg)
                elif kind == "icons":
                    self.mock.files, self.mock.images = icons.files(ICONS), {}
                elif kind == "msg":
                    self.write(arg)
                elif kind == "status":
                    ok = arg == "connected"
                    self.mask_busy = False          # a read lost with the connection sends no answer
                    if not ok:
                        self.mask.clear()
                    color = "green" if ok else "red" if arg == "connection lost" else "gray"
                    self.status.configure(text=arg, fg=color)
                    busy = arg.endswith("...")
                    if busy:
                        self.write("")
                    self.conn_btn.configure(state="disabled" if busy else "normal",
                                            text="Disconnect" if ok else "Connect")
                    if not ok:
                        self.settings_tab.update_data(None)
                        if arg == "not connected":
                            self.live.offline("not connected")
                        for name in self.pin_lbl:
                            self._pin(name, None)
                elif kind == "state" and arg is None:
                    for name in self.pin_lbl:
                        self._pin(name, None)
                elif kind == "turned":
                    self.dial.turned(arg)
                elif kind == "state":
                    for part in arg.split():
                        if "=" in part:
                            k, v = part.split("=", 1)
                            if k in self.pin_lbl:
                                self._pin(k, v)
                elif kind == "humid":
                    self.humid_busy = False
                    if isinstance(arg, tuple):
                        values, text, line = arg
                        m = self._mask_values()
                        values = {**values, **m}
                        line += "," + ",".join("" if m[k] is None else f"{m[k]:.2f}" for k in ("mask", "mask_min", "mask_max"))
                        line += ",%.4f,%.4f" % (values.get("TIA", 0.0), values.get("TIB", 0.0))
                        self.last_rh = values.get("est_rh")
                        self.live.add(values, text)
                        if self.live.csv_on.get():
                            self._csv_add(line)
                elif kind == "screen":
                    self.screen_busy = False
                    text, snap = arg if isinstance(arg, tuple) else (arg, None)
                    self.message = snap["message"] if snap else None
                    if self.message is None:
                        self.answers = queue.Queue()    # a second click was meant for the closed message
                    self.screen_txt.configure(text=text or "not connected",
                                              fg="#b00000" if self.message else "black" if text else "gray")
                    self.mock.draw(snap, self.last_rh)
                elif kind == "mask":
                    self.mask_busy = False
                    if arg is not None and -5 < arg < 40:
                        self.mask.append((time.time(), arg))
                elif kind == "humid_err":
                    self.live.offline(arg)
                elif kind == "settings":
                    self.settings_busy = False
                    self.settings_tab.update_data(arg)
                elif kind == "settings_err":
                    self.settings_busy = False
                    self.write(arg)
                elif kind == "applying":
                    self.settings_tab.set_busy(True, arg + " ...")
                elif kind == "macro_done":
                    self.applying = False
                    self.macro_stop.configure(state="disabled")
                    self.write(arg)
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
