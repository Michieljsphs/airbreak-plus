# SWD button tools (AirSense 10)

Two small OpenOCD tools that work over SWD with an ST-Link while the
machine keeps running. Neither one halts or resets the CPU.

Front-panel pins (all active low: 1 = released, 0 = pressed):

| Pin  | Function   |
|------|------------|
| PG7  | Home       |
| PG8  | Power      |
| PG11 | Knob push  |
| PB2  | Knob A     |
| PF11 | Knob B     |

## Window

Double-click `contrib/swd_buttons/gui.bat`, or run
`py contrib\swd_buttons\gui.py` on Windows (or `python3 contrib/swd_buttons/gui.py`
in WSL). Connect starts OpenOCD through WSL; Disconnect or closing the window
releases all pins and stops it. The knob is drawn as a dial: click its middle
to push it, use the buttons beside it to turn 1 or 8 steps, or scroll over it.
Around it are Home, Power and the combinations, how long to press, and the
live state of the pins. The Power buttons only work after ticking "Allow Power"
under the Power button; the tick is cleared again on every Connect.

If the ST-Link is unplugged or OpenOCD stops, the window shows
"connection lost" in red, greys out the pins and stops reading. Plug the
ST-Link back in and press Connect: it stops an OpenOCD it started before
and attaches the ST-Link to WSL again if needed.

The **Live values** tab shows the same live values as `./read-humid-start.sh -w 1`
(variable table, Humid Start state and estimate), read every second over
the same OpenOCD connection. The estimate uses that script's
defaults for Coupling and Min Tube (0.27 and 16). "Log to CSV" (on by default) writes the
same columns as `-o` to a new tmp/humid-live-DATE-TIME.csv, made at the first
reading. The variable table is taken from
read-humid-start.sh itself; the estimate is a Python copy of its awk code.

Mask pressure is the therapy float F[01] (estimated mask pressure, cmH2O, docs/therapy_fvars.md),
read 5 times a second so it follows the breaths. The tab shows the last reading and the lowest and
highest of the last 10 s; the CSV gets these three as extra columns at the end.

"Total power" is the tube heater plus the plate heater. They share one power
budget, which the firmware limits to 97 %.

Tick a value to draw it in the chart, which has one panel per unit. The
chart shows the last 5 minutes; pick or type another number of minutes
(0.5 to 720). Values are kept for 12 hours while the window is open, ticked
or not. Point at the chart to read all ticked values at that moment.

The icons in the screen drawing come from your own firmware image and are not
in the repository. Make them with `make_labels.py` (see HANDOFF.md), or with
`python contrib/swd_buttons/icons.py IMAGE.bin contrib/swd_buttons/icons`.
Without them the window draws simple shapes. Don't commit them.

Messages appear under the screen drawing. OpenOCD's output and all button
presses go to tmp/swd-buttons.log.

**Shortcuts** (warm-up only in standby): "Start warm-up" and "Stop warm-up" go to My Options and push Warm Up;
the same push starts and stops it, so each button presses only when warm-up is in the other state.
"Sleep Report" goes to the home screen and opens the Sleep Report tile; in therapy that same tile (labelled Monitoring) opens the live therapy screen with the flow graph. Every press is checked from RAM
first (right page, right row, no message up); a step that does not show what it should ends the
shortcut with a message. Cancel ends it between presses.

The **Settings** tab lists the device's settings. Pick new values and press
Apply: the tool works the menu on the device with the buttons and the knob,
and checks each value before and after saving. It works in standby and, as on
the device, during therapy: settings the device locks during therapy (such as
Ramp Time) are grey and say "locked in therapy". It only works if `labels.json`
was made from the firmware on the device (see HANDOFF.md). Don't touch the device meanwhile. Stop leaves the current
setting unchanged.

A message on the device (for example "Humidifier: Warming" or a leak
warning) takes every press until it is closed. The window shows it in red
and in the drawing. During Apply the tool waits up to 2 minutes for you to
answer it with Push, in the window or on the device, and then goes on. It
never answers a message itself.

## Reader (read-only)

Prints a timestamped line each time one of the five pins changes.
It only reads; it never writes to the device.

    ./contrib/swd_buttons/read-buttons.sh
    DURATION_MS=30000 ./contrib/swd_buttons/read-buttons.sh   # default 75 s

## Press injector (writes GPIO registers)

Simulates button presses by switching a pin to open-drain output and
pulling it low, like the real switch. It never drives a pin high.

Use it only with the AirSense in standby (home screen, no therapy).
`power` starts and stops therapy.

Run both commands from the repo root in WSL.

Terminal 1, which keeps running and listens on OpenOCD's Tcl port 6666:

    ./contrib/swd_buttons/press-buttons.sh

Terminal 2:

    python3 contrib/swd_buttons/press.py state
    python3 contrib/swd_buttons/press.py home
    python3 contrib/swd_buttons/press.py push
    python3 contrib/swd_buttons/press.py "combo {home push} 3000"
    python3 contrib/swd_buttons/press.py "knob cw 3"
    python3 contrib/swd_buttons/press.py "knob ccw 3"
    python3 contrib/swd_buttons/press.py release_all

The tool can't drive a line high, so with the knob resting at A=1 B=1 it
pulls the knob lines like a real turn, and lets go of them after every turn.
With the knob resting at A=0 B=0 it starts the firmware's own knob interrupt
by software instead. That works on SX567-0401 only; on other firmware `knob`
asks you to turn the knob one detent by hand. Run `release_all` when you are
done, so every pin goes back to an input.

Both scripts attach the ST-Link to WSL with `usbattach.sh` when it is
not attached yet. That needs the one-time `usbipd bind` as admin.
