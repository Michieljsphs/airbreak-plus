"""Shortcuts: fixed button sequences worked through the menu, checked from RAM before every press.

They use settings.Writer's checks (a message on the device waits for the user, the knob reaching the row
is read back, Stop works between presses) and its way of reaching a page from wherever the menu is.
Warm-up only in standby; Sleep Report also in therapy, where the same tile opens the live therapy screen. Every step reads back what the screen shows before the next press; a step that does
not show what it should ends the shortcut with a message instead of pressing on.
"""
import screen as sc
import settings as st
from settings import Failed

SLEEP_TILE = 7                    # string ID of the "Sleep Report" tile on the home screen
MONITOR_TILE = 8                  # string ID of the same tile in therapy ("Monitoring"); it opens the therapy screen
SLEEP_PAGES = (0x3E, 0xC1)        # Sleep Report page (patient, clinical)
WARM_UP_VAR = 0x25F               # the My Options row "Warm Up" (VT_ACTION): Run Warmup / Stop Warmup
# Seen on SX567-0401 in standby: a push on Warm Up starts it at once (no choice list): the row's
# variable goes 0 -> 1 and the "Humidifier: Warming" box comes up (message variable 0x2A8 = 5; a push
# closes it). A second push on the row stops it (variable 0, "Cooling" box, 0x2A8 = 7).


class Macros(st.Writer):
    def _standby(self):
        standby, name = self.run_mode(self.dev.words)
        if name != "standby":
            raise Failed(f"only in standby (the device is in {name})")

    def _start(self, modes=("standby",)):
        name = self.run_mode(self.dev.words)[1]
        if name not in modes:
            raise Failed(f"only in {' or '.join(modes)} (the device is in {name})")
        if self.screen.message(self.dev.words):
            raise Failed("a message is on the device; answer it first")
        if self._open() is None:
            self._guard()
            self.dev.home()
            if not self._until(lambda: self._open() is not None, 3):
                raise Failed("no menu came up after Home")
        page = self._open()
        if any(self._state(page, i) == sc.EDITING for i in self._shown(page)):
            raise Failed("a setting is being edited on the device; finish that first")

    def sleep_report(self):
        """Standby: the Sleep Report page. Therapy: the same home tile (labelled Monitoring) opens the live
        therapy screen with the flow graph."""
        self._start(("standby", "therapy"))
        therapy = self.run_mode(self.dev.words)[1] == "therapy"
        name = "Monitoring" if therapy else "Sleep Report"
        self.dev.note(f"{name}: going to the home screen")
        home = self._go_page(st.HOME)
        shown = self._shown(home)       # the home screen has two such tiles, one of them hidden
        tiles = [i for i, (addr, vt, _) in enumerate(home["kids"])
                 if vt == sc.VT_TILE and self.dev.words(addr + 0x18, 1)[0] & 0xFFFF in (SLEEP_TILE, MONITOR_TILE)
                 and i in shown]
        if not tiles:
            raise Failed(f"no {name} tile on the home screen")
        self._goto(home, tiles[0])
        self.dev.note(f"{name}: opening")
        self._push()
        if therapy:
            # the therapy screen is no menu page: the home page goes away
            if not self._until(lambda: self._open() is not home, 3):
                raise Failed("the therapy screen did not open")
            return "Therapy screen is open"
        if not self._until(lambda: (self._open() or {}).get("key") in SLEEP_PAGES, 3):
            raise Failed("the Sleep Report did not open")
        return "Sleep Report is open"

    def warm_up(self):
        return self._warm_up(True)

    def stop_warm_up(self):
        return self._warm_up(False)

    def _warm_up(self, start):
        """The same push starts and stops warm-up, so it is only pressed when the state is the other one."""
        self._start()
        running = lambda: st.Settings.variable(self.dev.words, WARM_UP_VAR)[1] == 1
        if running() == start:
            return "Warm-up is already running" if start else "Warm-up is not running"
        what = "starting" if start else "stopping"
        self.dev.note("Warm-up: opening My Options")
        page = self._go_page(st.OPTIONS)
        row = self._row_of(page, WARM_UP_VAR)
        self._goto(page, row)
        self.dev.note(f"Warm-up: {what}")
        self._push(lambda: self._is_row(page, row) or self._unchanged(running, start))
        if not self._until(lambda: running() == start, 3):
            raise Failed(f"warm-up did not {'start' if start else 'stop'}")
        box = "Warming" if start else "Cooling"
        return f"Warm-up {'started' if start else 'stopped'} (the device shows Humidifier: {box}; a push closes that box)"

    def _row_of(self, page, var):
        for i, (addr, vt, _) in enumerate(page["kids"]):
            if vt == sc.VT_ACTION and self.dev.words(addr + 8, 1)[0] >> 16 == var:
                return i
        raise Failed("the Warm Up row is not in My Options")

    def _is_row(self, page, row):
        if self._here(page) != row or self._open() is not page:
            raise Failed("the selected row is not Warm Up")

    @staticmethod
    def _unchanged(running, start):
        if running() == start:
            raise Failed("warm-up was " + ("started" if start else "stopped") + " meanwhile; not pressing")
