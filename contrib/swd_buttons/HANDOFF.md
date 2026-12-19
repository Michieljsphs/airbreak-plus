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

Step b is built: `screen.py` + a "Screen" box in gui.py show, as text, every
list page that has a selected/editing row ("Page 0x680315e8: [Mask] = Full Face
(selected)") and the home tab index. It reads only RAM (about 0.03 s per poll,
objects discovered once after Connect), labels come from `labels.json`
(`make_labels.py`, offline). Findings: gui-registry-notes.md (runs 1-6).

Open points: the page title (which list is on screen; lists do not change when
Options closes, so use the row state bytes as now or find the page model's
open flag), numeric value scaling and units (raw row +0x0C, e.g. Tube Temp
0x12C = 300, probably tenths of a degree; scale is in the descriptors),
rows without a var_id (vtables 0x080F3A90, 0x080F3B58, 0x080F41F4, 0x080F2BB8),
Reports/therapy screens, then step c (a drawn 240x320 mock).
Tools: explore/snap.py, enum_editor.py, lists.py, peek.py (read-only, own
OpenOCD, button window must be disconnected). The ST-Link dropped off WSL
several times during the exploration: reattach with ./usbattach.sh 'ST-?Link'.
