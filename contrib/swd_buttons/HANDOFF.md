# Handoff: SWD button tools and live screen (branch feature_swd_buttons)

State on 2026-12-19. Everything is committed locally on `feature_swd_buttons`
(based on develop), nothing pushed. Rules: never push without the owner's OK,
no attribution trailers in commits, never merge into
test/develop unless asked.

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
| press-buttons.sh/.tcl, press.py | press injector over OpenOCD Tcl port 6666: pulls pins low (open-drain), `combo {home push} MS`, `knob cw/ccw N` (only from rest 11), `state`, `release_all` |
| gui.py, gui.bat | Windows tkinter window: Connect starts OpenOCD via WSL, buttons + combos with hold time, Power gated by a checkbox, knob, live pin view, live Humid Start values (port of read-humid-start.sh; variable table parsed from that script), Log to CSV (tmp/humid-live-*.csv), detects a lost ST-Link (red "connection lost"), tracks its OpenOCD PID in tmp/swd-buttons-openocd.pid |
| gui-registry-notes.md | findings about the GUI object registry (read this) |
| explore/snap.py, explore/ro.tcl | read-only logger used for the registry exploration |
| explore/run1-options-ramp.log | log of run 1 (home tabs, Options, Ramp Time 5->10->5) |
| README.md | user docs |

## Current task: reconstructed live screen in gui.py

Goal: see on the desktop what the AirSense screen shows, read
live from RAM without halting. Real LCD readback (tcl/lcd_screenshot.tcl)
halts the CPU and is not usable live. Plan agreed:

- a) read-only exploration of the GUI registry while the user navigates by hand
  (run 1 done, see gui-registry-notes.md)
- b) show the result as text in gui.py (e.g. "Options > [Ramp Time] 5 min")
- c) labels from the firmware string tables, then a drawn 240x320 mock

Next exploration run, proposed and not yet done: from the home
screen open Options, turn 4 detents clockwise one by one (~4 s apart), 2
back, open an enum setting (Mask), move 1 and back, confirm, Home twice.
Start the logger with `python contrib/swd_buttons/explore/snap.py 150`
right after the user says "go" (button window must be disconnected), then match
the timestamps with the user's steps. Questions to answer: the selected row index
within a list, row label string IDs, enum editor fields
(struct gui_enum_editor in patches/gui_objects.h), Reports/therapy screens.

Useful repo references: patches/s10_0401_stubs.S (gui_* functions and
variables, e.g. gui_window_registry 0x6800B9C4, gui_context 0x680000A0,
gui_therapy_pages 0x6800BB60, gui_enum_row_methods 0x080F3714,
gui_numeric_row_methods 0x080F2BB8), patches/gui_objects.c/.h,
docs/custom_settings.md (menu tables: item_id, string IDs, flags),
read-humid-start.sh (live variable addresses).
