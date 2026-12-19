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

State: the "Screen" box in gui.py (logic in `screen.py`) shows, as text, the home
tab index and every open page with its selected/editing row and the values of
read-only report rows, e.g. `Page with Mode, ...: [Mode] = VAuto (selected)`.
It reads only RAM (about 0.03 s per poll; objects are discovered once after
Connect). Names, enum option labels, scales and units come from `labels.json`
(`make_labels.py`, offline). The device runs a custom Airbreak build, whose names differ from the repo's stm32.bin (e.g. var 0x9B is "Inh. Shape", not "Start Lead"), so labels.json is generated from a read-only dump of the running device: `python -I contrib/swd_buttons/explore/dump_flash.py tmp/live-flash.bin` (button window disconnected, 12 s), then `python contrib/swd_buttons/make_labels.py tmp/live-flash.bin`. Redo this after every new build. Findings and
field layouts: gui-registry-notes.md (runs 1-7).

How it works in short: window registry -> lists (vtable 0x080F5940) hold their
rows in display order from +0x48; every row has +0x08 state byte (1 selected,
2 editing) and var_id in bytes 2..3, +0x0C raw value; the page model (first
child, 0x080F4094) is the page's back button (+0x08 low byte 1 = highlighted); list +0x14 = selected index (0 back, 1 heading row, 2.. rows). There is no open flag (runs 6/7 were wrong, see run 8): the current page is the one that last had a highlighted row, so after Back it stays shown until another page gets a highlight. Enum editor: gui-registry-notes.md run 3.

Verified on the device: numeric rows, Start Mask Fit, Start Warm Up
and the report values (all matched, I:E shown as 1:x from raw/100+1). Not
verified: scaled numeric values of settings against the real screen.
The report lists (keys 0x3E and 0xC1, identical rows) are not flagged open while
Reports is shown, so the "Reports:" line is keyed on the home tab bar 0x4 index
(`REPORTS_TAB = 1` in screen.py); confirmed: other tabs show no Reports line.

Open points:
- Page titles are not in memory (the device has the Climate header on, so the
  titles are not visible anyway); pages are named after their first named row.
  Fixed titles in `TITLES`: My Options (0x9), Clinical menu (0x68, the page with Mode).
- Rows without a var_id name (buttons such as var 0x61/0x7D/0x6E/0x52) and
  the live therapy screen (gauges, graph) are not decoded.
- Step c is built: `mock.py` draws a 240x320 canvas next to the Screen text from `Screen.snapshot()` (title bar, open page rows name/value, selected row highlighted, editing value in orange, Reports two-column, otherwise "no menu open"). Not yet checked visually on the device. Known gaps: hidden rows (e.g. Pressure Relief) are drawn because no visibility flag was found in the row objects (emWin window status would be needed), real row positions/fonts/colours are guesses, no therapy screen or home tab names.

Tools (read-only, own OpenOCD on port 6667, button window must be
disconnected): explore/snap.py, enum_editor.py, lists.py, pages.py, peek.py.
The ST-Link dropped off WSL several times: reattach with ./usbattach.sh 'ST-?Link'.
