# Handoff: SWD button tools and live screen (branch feature_swd_buttons)

State on 2026-12-19. The work is on `feature_swd_buttons` and is merged into the local
`develop`. Nothing was pushed when this was written: check with
`git log --oneline --branches --not --remotes`. Rules: never push without the
owner's OK, no attribution trailers in commits, never merge into
test/develop unless asked.

## On another PC

In git: all code, `labels.json` and these notes. Not in git (ignored), so copy or make again:

- `presets/user/` (your own build choices) and `stm32.bin`: copy.
- `tmp/live-flash.bin`: copy, or read it again with explore/dump_flash.py. Then
  `make_labels.py tmp/live-flash.bin` writes `icons/` again.
- `tmp/humid-live-*.csv`: logs, copy only if wanted.
- Setup: WSL with OpenOCD, usbipd-win with a one-time `usbipd bind` as admin, Python with tkinter on Windows.
- For emulator tests: the AS10-emulator repo (branch `feature_lcd_colours`) with Renode, and a scratch copy of it
  (it was `~/as10-probe` in WSL).

## Next, and decisions so far

- To try on the device: the dial with the knob resting at A=0 B=0 (turn left first: the emulator could not fully test
  that direction), and answering a message from the window, also during Apply.
- Branch `feature_flow_graph_two_breaths`: the flow graph fits 2 breaths. Not run on the device yet; don't merge it
  into develop until asked.
- Dropped: Ready as soon as the water is warm (was on `feature_warmup_temp`). Don't bring it back unasked.
- Postponed, not built: a calmer tube in Warm Up (fixed 20 % base plus a 10 s average, against the plate and tube
  trading power), and heater fault flags in the live values and the log (for the heater error seen at a 31 °C tube).

## Hardware and safety

- AirSense 10, SX567 0401 firmware, ST-Link V2 on SWD, used from WSL
  (`./usbattach.sh 'ST-?Link'` attaches it; usbipd bind is done).
- Front-panel pins, all active low: PG7 Home, PG8 Power, PG11 knob push,
  PB2 knob A, PF11 knob B (quadrature; each detent flips both lines, rest
  state 00 or 11; B leads A or vice versa depending on direction).
- Never halt or reset the CPU (it stops the blower). Only one OpenOCD can
  own the ST-Link at a time. Only press buttons in standby; `power` starts
  and stops therapy. The ST-Link has dropped off USB twice during sessions.

## What exists (contrib/swd_buttons/)

| File | What |
|------|------|
| read-buttons.sh/.tcl | read-only pin logger (prints changes) |
| press-buttons.sh/.tcl, press.py | press injector over OpenOCD Tcl port 6666: pulls pins low (open-drain), `combo {home push} MS`, `knob cw/ccw N` (only from rest 11; lets go afterwards with the two EXTI lines masked, because the release would count as one more detent; from rest 00: `knob_low` sets the last-edge byte 0x200174F8 and triggers EXTI line 2 or 11 through SWIER, 0401 only. Renode does not set the EXTI pending bit on SWIER, so line 11 (ccw) needs the check at 0x08086F60 bypassed there), `state`, `release_all` |
| gui.py, gui.bat | Windows tkinter window: Connect starts OpenOCD via WSL, buttons + combos with hold time, Power gated by a checkbox, knob as a dial (dial.py: turn 1 or 8, scroll, click = push), live pin view, live Humid Start values (port of read-humid-start.sh; variable table parsed from that script; table and chart in live_tab.py), log in tmp/swd-buttons.log, Log to CSV (on by default, tmp/humid-live-*.csv), detects a lost ST-Link (red "connection lost"), tracks its OpenOCD PID in tmp/swd-buttons-openocd.pid |
| gui-registry-notes.md | findings about the GUI object registry (read this) |
| explore/snap.py, explore/ro.tcl | read-only logger used for the registry exploration |
| explore/run1-options-ramp.log | log of run 1 (home tabs, Options, Ramp Time 5->10->5) |
| icons.py | decoder for the firmware's bitmaps; make_labels.py uses it to write the 52 PNG files to `icons/` (`ADDRESS-name.png`) |
| icons/, explore/screens/ | **local only, in .gitignore, never commit or push**: the manufacturer's artwork. Make them yourself: make_labels.py or `icons.py IMAGE.bin FOLDER` (also writes overview.png); emu_probe.sh for screenshots. Without icons/ the window draws simple shapes |
| explore/emu_probe.sh, emu_shots.py, emu_check.py | make captures in the emulator; fix their colours or compare them with the drawn screen; print what screen.py reads |
| README.md | user docs |

## Live screen in gui.py

The "Screen" box shows the menu on the device as text (`screen.py`) and as a drawing (`mock.py`).
It only reads RAM: about 0.9 s once after Connect, then 0.05 s per poll.

- The open page, the rows the firmware shows in the current mode, and their positions come from the
  emWin window records (gui-registry-notes.md, **run 9**; runs 6-8 are superseded). No guessing of the
  current page any more.
- Shown: home tiles, all menu lists with headings and buttons, scroll position, the enum popup, numbers
  while they are edited, the Sleep Report (text box lists all its values).
- Names, options, units and menu strings are in `labels.json`, the bitmaps in `icons/`. The device runs a custom Airbreak build, so
  after every new build: `python -I contrib/swd_buttons/explore/dump_flash.py tmp/live-flash.bin` (button window
  disconnected, 12 s), then `python contrib/swd_buttons/make_labels.py tmp/live-flash.bin`
  (writes both).
- Icons: a home tile holds the address of its bitmap at object +0x10; a Mask Seal row holds the good one at
  +0x18 and the bad one at +0x1C (bad only if the variable has data and is 0). Back, next, tile arrow, open
  lock and the popup circles have fixed addresses (icons.py).
- **Colours:** the emulator (AS10-emulator up to d369fd5) shows red and blue swapped, because its LCD model
  read the top 5 bits of a pixel as red; the firmware puts blue there. Later versions have it right. The selection bar is blue, not gold. mock.py and
  explore/screens/ have the real colours; raw emulator screenshots don't (`emu_shots.py fix`).

Checked: about 30 screens in the emulator with the device's own firmware, against screenshots (AutoSet and
VAuto, whole Clinical menu, My Options, Sleep Report, About, LCD, popups). On the device: My Options and the clinical home page.

Open points:
- Not drawn: header values (the page title is shown there instead), the dial of
  Ramp Time and similar (only its number), the therapy screen.
- About shows no version texts.
- Menu strings are English only. "Warm Up" is the variable's name, not the row's real text.

To look at a screen without the device: explore/emu_probe.sh and emu_check.py (emulator, scratch copy).

## Settings tab in gui.py

Shows every setting of the Clinical menu, the LCD page and Airplane Mode / Pressure Relief, and changes
them. `settings.py` reads and writes, `settings_tab.py` is the window part.

- **Reading:** stored values and visible/editable flags come from the firmware's variable tables
  (G4 0x20009688, G8 0x200104A0; gui-registry-notes.md, run 10). No menu needed, every 2 s.
- **Writing:** never writes variables. It opens the menu with the injector, turns the knob to the row and
  the value, reads both back before each confirming push, then checks the stored value. The firmware does the
  limits and the saving. On failure or Stop it leaves the editor with Home, which does not save.
- **Therapy screen:** with no menu up during therapy, the screen view draws the therapy page from RAM
  (therapy.py, therapy-view-notes.md): the mode and pressure texts as the firmware prints them, the rows at
  their own window positions, the flow trace and the climate chart from the patches' buffers (found on
  every Connect by walking the therapy-worker list), following the Therapy scr. choice. Not drawn: the data
  page, the footer icons, the row above the mode text, the stock round gauge. The header climate RH is the
  window's own estimate; the clock is the PC's.
- **After Apply the menu stays open** on the last changed row (no value left in edit mode). The next Apply
  starts from what is on the screen: same page, the knob turns from the selected row to the next one; another
  page or the therapy screen, it goes there via Home as before. Positions are read live every time, so a
  menu that closed itself (screen timeout, therapy start/stop) is noticed.
- **Locked** unless the run mode (var 0x20F) is 1 = standby or 4 = therapy, and the labels were made from the
  build on the device (software ID and both checksum words).
- **During therapy** a row is greyed when the firmware clears its editable flag (bit 2 of the variable's
  flags; the visible bit 1 stays set). Seen on the device during therapy: Ramp Time and Start EPAP locked,
  everything else shown stays editable, as in the device's own menu. From the therapy screen the writer
  presses Home once to bring up the menu, as a person would.
- **Labels for a new build are made on Connect:** if labels.json does not match, the window reads the flash
  through its own OpenOCD connection (read-only, 32 KB chunks queued between presses and polls, about 14 s),
  runs make_labels.py and keeps the result in `tmp/labels-<checksums>.json` (plus `tmp/flash-<checksums>.bin`,
  and icons/). The next Connect with that build uses the file at once. The tracked labels.json is not changed.
  Manual way still works: dump_flash.py and make_labels.py.
- **Messages:** `Screen.message()` reads the message box (registry notes, run 12). `Writer._guard` waits while one
  is up (MESSAGE_WAIT) and passes on the user's own Push or knob turns; `set` then starts the setting again,
  because the firmware closes an open editor without saving when a message comes up.
- Left out: Language, date, time, units, Restore Defaults, Erase Data.
- The first failed change ends the batch; what was saved before stays.

Tested in the emulator with the device's firmware (explore/emu_settings.py: clinical, safety, therapy;
explore/emu_openocd.py: the whole window). Settings have been changed with it on the device; that is how the
problem with messages was found. The fix for it has only run in the emulator.

Tools (read-only, own OpenOCD on port 6667, button window must be
disconnected): explore/snap.py, enum_editor.py, lists.py, pages.py, peek.py.
The ST-Link dropped off WSL several times: reattach with ./usbattach.sh 'ST-?Link'.
