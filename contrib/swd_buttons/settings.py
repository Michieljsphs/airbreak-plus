"""Read all menu settings from RAM, and change them by working the menu with the knob.

Reading needs no menu: stored values and visibility flags come from the firmware's variable
tables. Writing never touches the variables. It opens the menu page, turns the knob to the row and
to the value, reads back what the screen objects say before every confirming push, and checks the
stored value afterwards. So the firmware does its own limit checks, dependencies and saving.

`dev` is what the caller provides (gui.py, or explore/emu_settings.py for the emulator):
    words(addr, n)         read n 32-bit words
    knob(direction, n)     "cw" / "ccw", n detents
    push()  home()  clinical()      press the knob, press Home, hold Home + knob
    rest()                 leave the knob lines released
    wait(seconds)
    note(text)             progress for the user
    stopped()              True when the user asked to stop
"""
import screen as sc

RUN_MODE = 0x20F          # 1 = standby, 4 = therapy, 5 = mask fit, ...
MODES = {0: "reset", 1: "standby", 4: "therapy", 5: "mask fit", 7: "system error", 8: "power save"}
CHANGE_MODES = (1, 4)    # settings can be changed in standby and, like on the device, during therapy
G4, G4_VAR = 0x20009688, 0x1E      # number variables: {flags, value}, 8 bytes each
G8 = 0x200104A0                    # option variables: {flags u16, value u8}, 4 bytes each
VIS, EDT = 2, 4
MESSAGE_WAIT = 120        # seconds to wait for the user to answer a message on the device
HOME, CLINICAL_HOME, OPTIONS, CLINICAL, LCD = 0x4, 0x62, 0x9, 0x68, 0x10A
# Changing these would alter the text or units everything here is compared with, or is not a setting.
SKIP = {0x212: "Language", 0x1F6: "Date", 0x1FA: "Time", 0x28C: "Press. Units", 0x22A: "Temp. Units",
        0x219: "Height Units", 0xFC: "Ambient Light"}
TEMP_UNITS = 0x22A
ONLY_IN_UNIT = {0x5A: 0, 0x5B: 1}     # Tube Temp. in C and in F share one visibility flag
MAX_CHOICES = 400


class Failed(Exception):
    """The change was not made (or not confirmed); the text says why."""


class Settings:
    def __init__(self, screen):
        self.screen = screen

    # ---- reading
    @staticmethod
    def variable(words, var):
        """(flags, stored value) of a number or option variable."""
        if var >= sc.G8_VAR:
            w = words(G8 + 4 * (var - sc.G8_VAR), 1)[0]
            return w & 0xFFFF, w >> 16 & 0xFF
        flags, value = words(G4 + 8 * (var - G4_VAR), 2)
        return flags & 0xFFFF, value

    def load(self, words):
        """Rows of the settings pages, once per connection (the menu objects don't move)."""
        if not self.screen.pages:
            self.screen.discover(words)
        items, seen = [], set()
        for key in (CLINICAL, LCD, OPTIONS):
            page = self._page(key)
            group = page["title"]
            for index, (addr, vt, _) in enumerate(page["kids"]):
                w = words(addr + 8, 5)
                var = w[0] >> 16
                if vt == sc.VT_HEADING:
                    group = self.screen.strings.get(var, group)
                    if key == LCD and group != page["title"]:
                        group = "LCD: " + group
                    continue
                lab = self.screen.labels.get(var, {})
                if vt in (sc.VT_BUTTON, sc.VT_LINK, sc.VT_ACTION) or var in SKIP or var in seen or not lab.get("name"):
                    continue
                item = {"page": key, "index": index, "addr": addr, "vt": vt, "var": var, "flags": w[2],
                        "name": lab["name"], "group": group, "mode_var": None}
                if vt in sc.VT_COMBINED:
                    mode = (words(w[4] + 0x14, 1)[0] - sc.G8_BASE) // 0x14 + sc.G8_VAR
                    if mode not in sc.COMBINED_VARS:
                        continue
                    item["mode_var"], item["model"] = mode, w[4]
                item["choices"] = self._choices(item, lab)
                if len(item["choices"]) > 1:
                    seen.add(var)
                    items.append(item)
        return items

    def _choices(self, item, lab):
        """[(text, key)] in knob order. Key: option number, raw number, or (mode, raw number)."""
        if lab.get("options"):
            return [(o["label"], i) for i, o in enumerate(lab["options"]) if o["allowed"]]
        if not lab.get("step") or (lab["max"] - lab["min"]) // lab["step"] >= MAX_CHOICES:
            return []
        text = lambda raw: self.screen._value(item["var"], item["vt"], raw & 0xFFFFFFFF, item["flags"])
        numbers = [(text(r), r) for r in range(lab["min"], lab["max"] + 1, lab["step"])]
        if item["mode_var"] is None:
            return numbers
        modes = self.screen.labels[item["mode_var"]]["options"]    # Off, (On = the number), Auto
        out = [(modes[0]["label"], (0, None))] + [(t, (1, r)) for t, r in numbers]
        return out + [(m["label"], (i, None)) for i, m in enumerate(modes) if i > 1]

    def read(self, words, items):
        """[(shown, key, editable)] per item: is the row in the menu now, its stored value, and may it
        be changed now (the firmware clears the editable flag, e.g. of Ramp Time during therapy)."""
        g8 = words(G8, 0xA5)
        g4 = words(G4, 2 * 479)
        out = []
        for it in items:
            def get(var):
                if var >= sc.G8_VAR:
                    w = g8[var - sc.G8_VAR]
                    return w & 0xFFFF, w >> 16 & 0xFF
                i = 2 * (var - G4_VAR)
                return g4[i] & 0xFFFF, g4[i + 1]
            flags, value = get(it["mode_var"] or it["var"])
            if it["mode_var"]:
                value = self._mode_key(value, get(it["var"])[1])
            else:
                value = self._signed(it, value)
            unit_ok = ONLY_IN_UNIT.get(it["var"]) in (None, get(TEMP_UNITS)[1])
            out.append((bool(flags & VIS and unit_ok), value, bool(flags & EDT)))
        return out

    @staticmethod
    def _signed(it, value):
        return value - (1 << 32) if value >> 31 else value

    @staticmethod
    def _mode_key(mode, number):
        return (1, number) if mode == 1 else (mode, None)

    def stored(self, words, it):
        if it["mode_var"]:
            return self._mode_key(self.variable(words, it["mode_var"])[1], self.variable(words, it["var"])[1])
        return self._signed(it, self.variable(words, it["var"])[1])

    @staticmethod
    def label(it, key):
        return next((t for t, k in it["choices"] if k == key), str(key))

    def firmware_problem(self, words):
        """None if labels.json was made from the firmware on the device, else what is wrong."""
        fw = self.screen.firmware
        if not fw:
            return "labels.json has no firmware ID; make it again with make_labels.py"
        n = len(fw["sid"]) + 1
        raw = b"".join(w.to_bytes(4, "little") for w in words(fw["addr"] & ~3, n // 4 + 2))
        same = all(words(int(at), 1)[0] == value for at, value in fw["ends"].items())
        if raw[fw["addr"] & 3:][:n] != fw["sid"].encode() + b"\0" or not same:
            return f"labels.json is for {fw['sid']}, the device has another build; make it again (HANDOFF.md)"
        return None

    def run_mode(self, words):
        """(may settings be changed in this mode?, name)"""
        mode = self.variable(words, RUN_MODE)[1]
        return mode in CHANGE_MODES, MODES.get(mode, f"mode {mode}")

    def _page(self, key):
        return next(p for p in self.screen.pages if p["key"] == key)


class NotAnswered(Failed):
    """A message on the device stayed up."""


class Writer(Settings):
    """Changes settings through the menu. Use one instance per batch: begin(), set()..., finish()."""

    def __init__(self, screen, dev):
        super().__init__(screen)
        self.dev = dev
        self.entered_clinical = False
        self.interrupted = False        # a message came up since this was cleared

    # ---- checks before every press
    def _guard(self):
        """Raises Failed if the next press is not allowed. A message on the device takes every
        press, so wait until the user has answered it (never answer it for them)."""
        waited, told = 0.0, None
        while True:
            if self.dev.stopped():
                raise Failed("stopped")
            ok, name = self.run_mode(self.dev.words)
            if not ok:
                raise Failed(f"the device is not in standby or therapy ({name})")
            msg = self.screen.message(self.dev.words)
            if msg is None:
                if waited:
                    self.dev.note("the message is closed, going on")
                    self.dev.wait(0.5)
                return
            if waited > MESSAGE_WAIT:
                raise NotAnswered(f"a message on the device was not closed: {self.screen.message_text(msg)}")
            if told != msg["text"]:
                told, self.interrupted = msg["text"], True
                self.dev.note("Waiting for you, the device shows a message. " + self.screen.message_text(msg))
            self.dev.answer()
            self.dev.wait(0.2)
            waited += 0.2

    def _turn(self, n):
        self._guard()
        self.dev.knob("cw" if n > 0 else "ccw", abs(n))

    def _push(self, check=None):
        """check() raises Failed if a push would do something else than meant."""
        self._guard()
        while check:
            check()
            if self.screen.message(self.dev.words) is None:
                break
            self._guard()                           # it came up just now; check again afterwards
        self.dev.push()

    def _until(self, test, seconds):
        for _ in range(int(seconds / 0.1) + 1):
            if test():
                return True
            self.dev.wait(0.1)
        return False

    # ---- where are we
    def _open(self):
        """The page on the screen, or None."""
        page = None
        for p in self.screen.pages:
            if self.dev.words(p["rec"] + 0x24, 1)[0] & sc.VISIBLE:
                page = p
        return page

    def _here(self, page):
        return self.dev.words(page["addr"] + 0x14, 1)[0]

    def _shown(self, page):
        return [i for i, w in enumerate(self.screen._windows(self.dev.words, [k[2] for k in page["kids"]]))
                if w[9] & sc.VISIBLE]

    def _state(self, page, index):
        return self.dev.words(page["kids"][index][0] + 8, 1)[0] & 0xFF

    def begin(self):
        problem = self.firmware_problem(self.dev.words)
        if problem:
            raise Failed(problem)
        self._guard()
        page = self._open()
        if page is None and self.run_mode(self.dev.words)[1] == "therapy":
            # the therapy screen: Home brings up the home menu, as on the device
            self.dev.home()
            self._until(lambda: self._open() is not None, 3)
            page = self._open()
        if page is None:
            raise Failed("no menu or home screen on the display; press Home first")
        if any(self._state(page, i) == sc.EDITING for i in self._shown(page)):
            raise Failed("a setting is being edited on the device; finish that first")

    def _goto(self, page, index):
        """Turn the knob until row `index` of the open page is selected."""
        stuck = 0
        for _ in range(40):
            if self._open() is not page:
                raise Failed("another page came up")
            shown, here = self._shown(page), self._here(page)
            if index not in shown:
                raise Failed("this row is not in the menu in the current mode")
            if here == index and self._until(lambda: self._state(page, index) == sc.SELECTED, 0.5):
                return
            n = shown.index(index) - (shown.index(here) if here in shown else 0)
            if n == 0:
                raise Failed("the row doesn't get selected")
            self._turn(max(-8, min(8, n)))
            if not self._until(lambda: self._here(page) != here, 0.6):
                stuck += 1
                if stuck == 3:
                    raise Failed("the knob doesn't respond; turn it one click by hand and try again")
            self.dev.wait(0.1)
        raise Failed("could not reach the row")

    def _tile(self, page, text_id):
        """Index of a button or tile by string ID."""
        for i, (addr, vt, _) in enumerate(page["kids"]):
            w = self.dev.words(addr + 8, 5)
            if (w[0] >> 16 if vt == sc.VT_BUTTON else w[4] & 0xFFFF if vt == sc.VT_TILE else None) == text_id:
                return i
        raise Failed(f"menu item {text_id:#x} not found")

    def _go_page(self, key):
        """Open a page from wherever we are."""
        for _ in range(10):
            page = self._open()
            if page is None:
                raise Failed("no menu on the screen")
            at = page["key"]
            if at == key:
                return page
            clinical = key in (CLINICAL, LCD, CLINICAL_HOME)
            if at == HOME and clinical:
                self._guard()
                self.entered_clinical = True
                self.dev.clinical()
                if not self._until(lambda: self._open() is not page, 3):
                    raise Failed("the clinical menu did not open")
            elif at == HOME:
                self._goto(page, self._tile(page, 2))           # My Options
                self._push()
            elif at == CLINICAL_HOME:
                self._goto(page, self._tile(page, 1 if clinical else 0xA))   # Settings / Exit Clinical Menu
                self._push()
            elif at == CLINICAL and key == LCD:
                self._goto(page, self._tile(page, 0x61))
                self._push()
            else:
                self._guard()
                self.dev.home()
            self._until(lambda: self._open() is not page, 2)
            self.dev.wait(0.2)
        raise Failed("could not open the page")

    # ---- changing one setting
    def set(self, it, target):
        """Set one item to a key from its choices. Raises Failed if it was not saved."""
        keys = [k for _, k in it["choices"]]
        if target not in keys:
            raise Failed("not a possible value")
        for attempt in range(5):
            if self.stored(self.dev.words, it) == target:
                return
            self.interrupted = False
            try:
                return self._change(it, keys, target)
            except NotAnswered:
                raise
            except Failed:
                # a message closes an open setting without saving it: start again after the answer
                if attempt == 4 or not (self.interrupted or self.screen.message(self.dev.words)):
                    raise
                self._guard()

    def _change(self, it, keys, target):
        self.dev.note(f"{it['name']}: opening the menu")
        page = self._go_page(it["page"])
        self._goto(page, it["index"])

        def right_row():
            if self.dev.words(it["addr"] + 8, 1)[0] & 0xFFFF00FF != it["var"] << 16 | sc.SELECTED:
                raise Failed("the selected row is not the expected one")

        def right_value():
            if self._state(page, it["index"]) != sc.EDITING or self._edited(it) != target:
                raise Failed("the value changed before it could be confirmed")

        self.dev.note(f"{it['name']}: setting {self.label(it, target)}")
        self._push(right_row)
        if not self._until(lambda: self._state(page, it["index"]) == sc.EDITING, 2):
            raise Failed("the row doesn't open for editing")
        try:
            self._dial(page, it, keys, target)
            self._push(right_value)
        except Failed as e:
            if self._cancel(page, it):
                raise
            raise Failed(f"{e}. The setting is still open on the device: press Home there to leave it unsaved")
        except Exception:
            self._cancel(page, it)
            raise
        if not self._until(lambda: self.stored(self.dev.words, it) == target
                           and self._state(page, it["index"]) != sc.EDITING, 4):
            raise Failed(f"not saved: the device has {self.label(it, self.stored(self.dev.words, it))}")

    def _dial(self, page, it, keys, target):
        stuck = 0
        for _ in range(60):
            now = self._edited(it)
            if now == target:
                self.dev.wait(0.2)
                if self._edited(it) == target:
                    return
                continue
            self._guard()
            if self._state(page, it["index"]) != sc.EDITING:
                raise Failed("the setting was closed on the device")
            n = keys.index(target) - (keys.index(now) if now in keys else -1)
            self._turn(max(-10, min(10, n)))
            if not self._until(lambda: self._edited(it) != now, 0.6):
                stuck += 1
                if stuck == 3:
                    raise Failed(f"the device doesn't go further than {self.label(it, now)}")
            self.dev.wait(0.1)
        raise Failed("could not reach the value")

    def _edited(self, it):
        """Key of the value shown while editing; None for the Cancel line of an option list."""
        w = self.dev.words(it["addr"] + 8, 5)
        if it["mode_var"]:
            return self._mode_key(*self.dev.words(it["model"] + 0x58, 2))
        if it["vt"] != sc.VT_ENUM:
            return self._signed(it, w[4])
        if w[3] >> 24 != 0x68:
            raise Failed("the option list is not open")
        e = self.dev.words(w[3], 11)
        if e[5] != it["addr"]:
            raise Failed("another option list is open")
        if e[7] >= e[8]:
            return None
        item = self.dev.words(self.dev.words(e[6] + 4 * e[7], 1)[0] + 8, 3)
        return item[2] if item[0] & 0xFF == 1 else None

    def _cancel(self, page, it):
        """Leave the editor without saving. False if it is still open."""
        if self._state(page, it["index"]) != sc.EDITING:
            return True
        self.dev.home()
        return self._until(lambda: self._open() is not page or self._state(page, it["index"]) != sc.EDITING, 2)

    def finish(self, leave=False):
        """Release the knob. The menu stays open on the last changed row (set() never leaves a value
        open for editing), so the next batch starts from there; leave=True goes back to the home
        screen, and out of the clinical menu if we opened it."""
        try:
            if leave and self._open() is not None and not self.dev.stopped() and not self.screen.message(self.dev.words):
                self._go_page(HOME if self.entered_clinical else self._home_of())
        finally:
            self.dev.rest()

    def _home_of(self):
        key = self._open()["key"]
        return CLINICAL_HOME if key in (CLINICAL, LCD, CLINICAL_HOME) else HOME
