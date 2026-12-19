"""Test settings.py against the Renode emulator (repo AS10-emulator). Run in WSL:

    python3 emu_settings.py EMULATOR_DIR IMAGE.bin PORT SCENARIO     (SCENARIO: clinical | safety | therapy)

Use a scratch copy of the emulator: it changes the settings EEPROM. Needs a 0401 image and its
labels.json. Prints every step; after each one it lists all variables that changed.
"""
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import screen as sc  # noqa: E402
import settings as st  # noqa: E402

EMU, IMAGE, PORT, SCENARIO = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
sys.path.insert(0, os.path.join(EMU, "scripts"))
import panel  # noqa: E402
import viewer  # noqa: E402


class EmuDev:
    """The `dev` object settings.py wants, on top of the Renode monitor. Time only runs on request."""

    def __init__(self):
        os.chdir(EMU)
        for d in ("log", "work", "eeprom"):
            os.makedirs(d, exist_ok=True)
        extra = ["--blower"] if SCENARIO == "therapy" else []
        subprocess.run([sys.executable, "scripts/gen_resc.py", "--quiet", "--live", "--clock", "off", "--bin", IMAGE,
                        "--log", "log/set.log", "--out", "work/set.resc"] + extra, check=True, stdout=subprocess.DEVNULL)
        with open("work/set.resc") as f:
            lines = [x for x in f.read().splitlines() if x != "start"]
        with open("work/set.resc", "w") as f:
            f.write("\n".join(lines) + "\n")
        self.proc = subprocess.Popen(["renode/renode", "--disable-gui", "--port", str(PORT), "--plain",
                                      f"{EMU}/work/set.resc"], stdout=open("log/set.out", "w"), stderr=subprocess.STDOUT)
        self.mon = viewer.Monitor(PORT)
        self.mon.connect()
        self.ram, self.stop, self.log = None, False, []
        self.turns = 0

    def run(self, cmds):
        self.ram = None
        self.mon.run(cmds)

    def wait(self, seconds):
        self.run([panel.run(seconds)])

    def words(self, addr, n=1):
        if self.ram is None:
            self.ram = {}
        if addr >> 20 == 0x80:             # flash
            with open(IMAGE, "rb") as f:
                f.seek(addr - 0x08000000)
                return list(struct.unpack(f"<{n}I", f.read(4 * n)))
        base, size = (0x68000000, 0x80000) if addr >= 0x68000000 else (0x20000000, 0x20000)
        if base not in self.ram:
            path = f"{EMU}/log/{base:x}.ram"
            if os.path.exists(path):
                os.remove(path)
            for _ in range(5):             # the first dump after the start sometimes gets lost
                self.mon.run([f"python \"import System; System.IO.File.WriteAllBytes('{path}', "
                              f"monitor.Machine.SystemBus.ReadBytes({base:#x}, {size:#x}))\""])
                if os.path.exists(path) and os.path.getsize(path) == size:
                    break
            with open(path, "rb") as f:
                self.ram[base] = f.read()
        return list(struct.unpack_from(f"<{n}I", self.ram[base], addr - base))

    def knob(self, d, n):
        self.turns += n
        self.run(panel.turn(n if d == "cw" else -n))

    def push(self):
        self.run(panel.press("knob"))

    def home(self):
        self.run(panel.press("home"))

    def clinical(self):
        self.run(panel.action("home+knob", ""))

    def rest(self):
        if not panel._level["A"]:
            self.knob("cw", 1)

    def answer(self):
        """Nobody answers a message here."""

    def note(self, text):
        print("   ", text, flush=True)

    def stopped(self):
        return self.stop

    def shot(self, name):
        self.run([f'sysbus.fsmcBank1 Snapshot "{EMU}/log/{name}.png"'])


def main():
    global screen, t0, bad, S, items, W, dev
    dev = EmuDev()
    screen = sc.Screen()
    t0 = time.time()
    bad = 0
    scenario()


def table():
    return dev.words(st.G4, 2 * 479)[1::2], [w >> 16 & 0xFF for w in dev.words(st.G8, 0xA5)]


def changed(a, b):
    out = {}
    for base, x, y in ((st.G4_VAR, a[0], b[0]), (sc.G8_VAR, a[1], b[1])):
        for i, (p, q) in enumerate(zip(x, y)):
            lab = screen.labels.get(base + i, {})
            if p != q and lab.get("name"):
                out[f"{lab['tag']}:{lab['name']}"] = (p, q)
    return out


def expect(ok, text):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + text, flush=True)


def item(name, nth=0, page=None):
    """The shown item of that name."""
    return [i for i, (shown, *_) in zip(items, S.read(dev.words, items))
            if i["name"] == name and shown and page in (None, i["page"])][nth]


def change(name, text, want=None, **kw):
    """Set by text; `want` = expected failure text."""
    try:
        it = item(name, **kw)
    except IndexError:
        return expect(False, f"{name}: not shown")
    key = next(k for t, k in it["choices"] if t == text)
    before, start = table(), dev.turns
    try:
        W.set(it, key)
        res = None
    except st.Failed as e:
        res = str(e)
    now = S.stored(dev.words, it)
    diff = changed(before, table())
    ok = (now == key and res is None) if want is None else (res is not None and want in res and now != key)
    expect(ok, f"[{time.time() - t0:4.0f} s] {name} -> {text}: {res or 'saved'}; {dev.turns - start} turns; changed {diff}")


def scenario():
    global S, items, W
    try:
        dev.wait(10.5)
        for _ in range(5):               # "no SD card" message; it can come late
            if screen.message(dev.words):
                dev.push()
                dev.wait(1)
                break
            dev.wait(1)
        screen.discover(dev.words)
        S = st.Settings(screen)
        items = S.load(dev.words)
        W = st.Writer(screen, dev)
        print(f"booted in {time.time() - t0:.0f} s, {len(items)} settings", flush=True)
        if SCENARIO == "clinical":
            W.begin()
            for name, text in (("Mode", "VAuto"), ("Max IPAP", "22.0"), ("PS", "3.6"), ("Ramp Time", "20min."),
                               ("Start PS", "Off"), ("Ramp Time", "Auto"), ("Mode", "ST"), ("Rise Time", "200ms")):
                change(name, text)
            W.finish(leave=True)
            expect(W._open()["key"] == st.HOME, "back on the patient home screen")
        elif SCENARIO == "safety":
            W.begin()
            change("Airplane Mode", "On")
            change("Low", "40", nth=1)   # LCD page, Buttons
            # stop in the middle of an edit: nothing may be saved
            real, n = dev.knob, [0]

            def knob(d, k):
                real(d, k)
                p = W._open()
                if any(W._state(p, i) == sc.EDITING for i in W._shown(p)):
                    dev.stop = True
            dev.knob = knob
            change("Max Pressure", "12.0", want="stopped")
            expect(not any(W._state(W._open(), i) == sc.EDITING for i in W._shown(W._open())), "the editor is closed")
            dev.stop = False
            change("Mask", "Nasal", want="stopped")
            dev.stop, dev.knob = False, real
            dev.wait(1)
            W.begin()
            change("Min Pressure", "25.0", want="further")     # above Max Pressure (20.0)
            hidden = next(i for i, (s, *_) in zip(items, S.read(dev.words, items)) if i["name"] == "Max IPAP" and not s)
            before = table()
            try:
                W.set(hidden, 1000)
                expect(False, "hidden row was set")
            except st.Failed as e:
                expect(not changed(before, table()), f"hidden row refused: {e}")
            W.finish(leave=True)
            expect(W._open()["key"] == st.HOME, "back on the patient home screen")
        else:
            dev.run(["sysbus.blower MaskOn true"] + panel.press("power"))
            dev.wait(6)
            mode = S.variable(dev.words, st.RUN_MODE)[1]
            expect(mode == 4, f"run mode in therapy is {mode}")
            # as on the device: settings can be changed during therapy, except the ones the
            # firmware locks then (it clears their editable flag, e.g. Ramp Time)
            locked = [i["name"] for i, (shown, _, edit) in zip(items, S.read(dev.words, items)) if shown and not edit]
            expect("Ramp Time" in locked, f"locked during therapy: {', '.join(locked)}")
            W.begin()
            expect(True, "writer starts during therapy")
            W.finish()
        dev.shot("end-" + SCENARIO)
        print(f"{'ALL OK' if not bad else f'{bad} FAILED'} in {time.time() - t0:.0f} s")
    finally:
        dev.proc.kill()


if __name__ == "__main__":
    main()
