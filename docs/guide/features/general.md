# General Features

These features expand the modes, settings, recording, and hardware options
available on supported AirSense 10 and AirCurve 10 firmware. They are included
in the standard patched images unless noted otherwise.

## All Therapy Modes

AirSense 10 and AirCurve 10 variants from the same firmware generation share
the underlying therapy implementations. 
The device-specific configuration
normally limits the mode selector to the modes sold with a particular model.
The patch removes that restriction, exposing CPAP, AutoSet, APAP, S, ST, T,
VAuto, ASV, ASVAuto, iVAPS, PAC, and AutoSet for Her.

<p align="center">
  <img src="../../images/unlocked-therapy-modes-1.png" alt="Unlocked therapy modes, first page" width="220">
  <img src="../../images/unlocked-therapy-modes-2.png" alt="Unlocked therapy modes, second page" width="220">
</p>

This patch changes only mode availability. It does not expose the related
clinical settings; that is handled by the clinical settings patch below.
It also leaves the model's original EDF signal selection unchanged. Full recording
for the additional modes requires the EDF merge patch.

## Clinical Settings and Pressure Range

The clinical menu exposes the settings associated with the unlocked therapy
modes, including mode-specific pressure, timing, trigger, cycle, and comfort
controls.
The menu continues to show only settings relevant to the currently
selected mode.

Standard pressure controls are expanded to the full 1.0 to 30.0 cmH2O range.

<p align="center">
  <img src="../../images/unlocked-pressure-ranges.png" alt="Unlocked ASVAuto pressure ranges" width="240">
</p>

## Fall Time

This optional patch adjusts the stock pressure transition from IPAP to EPAP
in S, ST, T, PAC, and iVAPS. Longer times make the pressure fall more gradually.
S/ST/T/PAC use a linear fall; iVAPS retains its curved pressure transition.
In S, turn Easy-Breathe Off to use Fall Time.

With custom settings, clinical **Therapy** contains:

| Setting | UART | Values | Default |
|---------|------|--------|---------|
| Fall Time | RCW | 100-900 ms, step 50 ms | 100 ms |

Without custom settings, the stock fall remains unchanged.
In S/ST/T/PAC, [Square Wave](squarewave.md) supplies its own pressure
waveform; turn it Off to use Fall Time.

## ST iBR

This optional patch adds adaptive backup timing in ST. With **iBR Off**, the
existing **Backup Rate** (`RRT`) sets the fixed backup frequency. With **iBR On**,
the same setting supplies the target rate for adaptive backup.

After a spontaneous breath, the machine allows up to 1.5 times the target breath
period before delivering a timed breath. Successive timed breaths shorten this
period toward the target: approximately 1.5, 1.375, 1.25, 1.125, then 1 times the
target period. A spontaneous trigger restarts this sequence.

With custom settings, clinical **Therapy** contains:

| Setting | UART | Values | Default |
|---------|------|--------|---------|
| iBR | RXW | Off, On | Off |

Without custom settings, ST retains its stock fixed backup rate.

## iVAPS AutoEPAP

This optional patch adds Lumis-style automatic EPAP adjustment to iVAPS.
It raises EPAP in response to inspiratory flow shape and sustained
reductions in flow, then gradually lowers it when those responses subside.
The existing iVAPS controller continues to adjust pressure support toward
Target Va.

With custom settings, clinical **Therapy** contains:

| Setting | UART | Values | Default |
|---------|------|--------|---------|
| AutoEPAP | RSA | Off, On | Off |
| Min EPAP | RDF | iVAPS EPAP range, step 0.2 cmH2O | 5.0 cmH2O |
| Max EPAP | RDM | iVAPS EPAP range, step 0.2 cmH2O | 15.0 cmH2O |

With AutoEPAP On, Min/Max EPAP replace the fixed EPAP setting in the menu.
If Fall Time is installed, flow-shape analysis uses its selected duration.

## Learn Targets

This patch calculates **Target Pt Rate** and **Target Va** for iVAPS
from breathing during a 20-minute learning session.

With custom settings, **Learn Targets** appears in clinical **Therapy**.
Set **Height** for the person being measured before starting. When learning
finishes, review **Targets Learnt** and choose **Accept** to use the results.
Use **Stop Learning** to cancel the session.

During learning, the device uses the fixed **EPAP** setting even if AutoEPAP
is On. Automatic EPAP adjustment resumes with normal iVAPS therapy.

## Target Humidity

This patch lets users adjust humidification above or below the stock
85% relative humidity target, in both Auto and Manual Climate Control.
Lower targets reduce the requested moisture; higher targets increase it.
Manual humidity levels remain available and work alongside this setting.

With custom settings, **Target RH (%)** appears in clinical **Comfort**:
70-110%, in steps of 1 percentage point (70-100% on firmware versions that
do not support values above 100%). The setting is saved across restarts
and is also available over UART as `RCH`. The default is 85%, unless a different
value is selected when building the image.

Without custom settings, the target stays at the value selected when building.
Without this patch, the stock 85% target remains unchanged.

The percentage is a target, not a measurement of humidity at the mask.
Higher targets increase condensation risk; 100% targets saturation.

Values above 100% ask for more moisture than the device's saturation point
at the tube temperature. This can help if you still get no condensation at
100%, but the risk of condensation ("rainout") in the tube and mask rises
quickly. Start low (for example 105%) and raise it one step at a time,
giving each change a few nights. Humidity output is still limited by the
humidifier itself, so very high values may not add more moisture.

## Therapy Screen

Choose a round pressure indicator (**Simple**) or a pressure bar (**Bar**) under
**Therapy scr.** in clinical **Options**. **Auto** selects the style according
to the therapy mode.

The **+Graph** variants add a live graph of your breathing below the pressure
indicator. Bar is the default.

With the pressure bar, the graph also takes the space of the large humidifier
warming icon. The small icon in the title bar still shows that the humidifier
is warming.

- **Blue curve:** your breathing (flow). Above the middle line you breathe in,
  below it you breathe out.
- **Green line:** the pressure the machine delivers. Its lowest value sits on
  the middle line, so it rises from there when you breathe in.
- **Width:** the graph shows two breaths, whether you breathe slowly or fast.
  It is drawn from left to right and starts again at the left edge when you
  start your third breath in, with a small black gap where it is drawing now.
  The width follows the length of your last three breaths, and can be off for
  a moment when your breathing is irregular or changes quickly. A narrow black
  strip at the right edge is normal: it leaves room for a slower breath. The
  first 12 seconds of therapy have a fixed width. During a pause in breathing
  the graph keeps its last width.
  The number of breaths (2 by default) can be set from 1 to 8 when patching,
  with `--graph-breaths`.
- **Cursor:** blue and green dots show where the graph is drawing now, and the
  older half of the graph fades out. It can be switched off when patching, with
  `--patch-graph-cursor n`.
- **Automatic zoom:** each time the graph starts again at the left, it zooms so
  your normal breaths and the pressure swing fill the height. One unusually
  big breath, like a sigh, runs off the edge rather than shrinking the rest.
  After you start therapy the graph begins at the left edge with a fixed wide
  zoom, and only zooms in once the first 12 seconds are drawn. In those first
  12 seconds the bottom of the graph is 0 and the middle line is the pressure
  the ramp starts from (your pressure if the ramp is off), so the green line
  rises from the bottom to the middle line as the blower starts, and a higher
  pressure runs off the top. After that, when the pressure climbs (for
  example during the ramp) the green line rezooms at once instead of running
  off the top. There are no numbers on the graph, so it shows the shape of
  your breathing rather than exact values.

**Graph** draws the same trace tall, over the mode and pressure readouts and
the pressure bar. During therapy, holding Home for 2 seconds and letting go
switches between **Graph** and **Bar+Graph**.

## Humid Start

Holds the heated tube back at the start of therapy until the humidifier has
warmed the water, so the air reaches the target humidity sooner. It is an
optional patch with no menu setting. See [Humid Start](humid_start.md).

## Warm-up Temperature

The stock **Warm-up** (run from standby) heats the humidifier water before
therapy. It heats at full power until the heater plate reaches 40 °C and then
keeps it there, with the heated tube off. This optional patch (SX567 only)
changes three things:

- The plate temperature is worked out from your settings by default (Auto, see
  below). When patching it can be set to a fixed 40 °C (as stock) up to 60 °C.
- The heated tube warms up to its Tube Temp setting during Warm-up, so moist
  air from the warm water does not condense in a cold tube. With Tube Temp
  Off, or without a heated tube, the tube stays off as before. The blower
  runs during Warm-up (about 25 L/min), so the plate warms the air too. The
  tube heats at no more than half power.
- The plate heats toward its temperature at full power from the start, so
  the water warms as fast as it can. The tube's power depends only on how
  far its own temperature is from its Tube Temp, on top of a base of 15 %
  power, so it stays steady, and the plate gets what
  the tube leaves, so the two heaters do not swing against each other.
- The plate never runs above the highest plate power stock therapy allows
  (85 %). The power the tube takes comes out of the same total.
- The Warm-up time can be set when patching with `--warmup-time`, from 15 to
  120 minutes. The default is 30 minutes, as stock. The last 10 minutes are
  the stock hold.

While the tube catches up with its setting, it gets priority over the
humidifier, so the water warms a little slower for those minutes. Warm-up still stops when
therapy starts or when you stop it.

Warm-up also stops by itself, with two blinks, when the water tub is missing
or empty. A dry plate keeps heating at full speed, while water takes up the
heat and slows the plate down within a minute. Between 15 and 30 seconds after
Warm-up starts, the patch checks how fast the plate rose for the power it had
at 15 seconds.
A plate without water rose about twice as fast as one with water. After a
rise that fast, Warm-up stops once the plate passes 60 °C within the first 3
minutes, which a plate with water does not do in Warm-up. The rise is checked once, only while the plate
still heats at full power, so a dry plate that starts close to its
temperature, for example right after therapy, is not caught. The stock plate
limiter still guards that case. With a low plate temperature a dry plate may
not reach 60 °C before the Warm-up control holds it back, and then Warm-up
does not stop either.
After this stop the drying blow follows as usual, but with
Tube Drying (`--patch-cooldown-tube`) the tube is not heated in it: without the tub
the tube sensor may not see the heat, so the tube could run too hot.

#### Plate temperature

Set it with `--warmup-plate-temp` and a whole number from 40 to 60, for example
`--warmup-plate-temp 52` (in AirBreaker, the field under the Warm-up patch).
Without it the plate temperature is Auto (see below); use 40 for the stock 40 °C. The 85 % plate power limit still
applies. There is no menu setting, so changing it means patching again.

##### Auto

With `--warmup-plate-temp auto` the device works out how hot the plate should be from your **Tube Temp**,
your **Target RH** and how humid the room air is (the device measures this).
The idea is to warm the water to about the temperature it will need during
therapy, so therapy starts with humid air but the water is not hotter than
needed. With Tube Temp on Auto it uses the tube temperature the device picks
for your humidity level. The plate is kept between 40 and 68 °C by the table
below, and never targeted above 60 °C, below where the stock plate limiter
starts (63 °C).

It assumes a room of 20 °C. The device's own room thermometer sits inside the
housing and reads too warm once the device has been running, and the room
temperature matters much less than the room's humidity. With a room at 20 °C
and 50 % humidity:

| Tube Temp | Target RH 100 % | Target RH 85 % |
|---|---|---|
| 24 °C | 53 °C | 46 °C |
| 26 °C | 58 °C | 51 °C |
| 28 °C | 60 °C (would be 63) | 55 °C |
| 30 °C | 60 °C (would be 68) | 60 °C |

Drier room air needs a hotter plate and more humid air a cooler one: at 30 °C
and 100 %, 40 % room humidity would ask for about 70 °C (so it stays at 60)
and 60 % for about 65 °C. These are estimates, based on the plate temperature
a device was seen to settle at during therapy.

### Warm-up Timer

**Warm-up Timer** in clinical **Comfort** starts Warm-up by itself every day
at the chosen time, in steps of 15 minutes. Off sits in the middle of the
range, so from Off you can turn back to 23:45, 23:30 ... 12:00, or forward to
00:00, 00:15 ... 11:45. The time is the device clock.

The timer starts Warm-up only in standby, only with the humidifier in place,
and not when Warm-up is already running. It looks only at the minute it is
set to: if therapy or the drying blow after an earlier Warm-up is running then,
or the end cap is fitted instead of the humidifier, it skips that day without
any sign. A missing or empty tub stops Warm-up again after about a minute (see
above), so fill it before the timer goes off. Set the timer about your
Warm-up time before you go to bed.

The timer also needs a spare setting slot; without one there is no timer.

Outside therapy, holding Home for at least two seconds and then letting go
does one of these:

- In standby (also during Warm-up) it switches the timer off and on without
  the menu. Switching off remembers the time, and the next hold switches the
  timer back on at that time, also after the device has been unplugged. If
  there is no time to go back to, it uses 22:00. The menu row shows the
  change too.
- During the drying blow after therapy or Warm-up it switches the tube heater
  off until that drying blow ends. The next one heats the tube again as usual
  (this needs Cooldown Tube).

The Home and dial lights blink once when the timer goes on and twice when it
goes off or the tube goes off (this needs Keep Backlight, which is on by
default). The Home hold needs a spare setting slot, and switching the timer
one more to remember the time; without them there is no Home hold, or it
leaves the timer alone.

While the timer is on, the header shows a small alarm clock after the title
on every screen (this needs Header Clock). With the climate readout showing
decimals, the plate temperature is shown without its decimal while the alarm
clock is there, so everything fits. Where a title is too long for it, the
alarm clock is left out.

During therapy the Home hold is left to the therapy screen, which uses it to
switch between **Graph** and **Bar+Graph**.

## Tube Drying

When you stop therapy with the humidifier on, the blower keeps running for up
to 30 minutes to dry the tube, but stock firmware switches the tube heater off.
With `--patch-cooldown-tube y` the tube heater stays on during that time and
warms the tube toward its Tube Temperature setting, so the moisture is blown
out instead of condensing in a cold tube. The humidifier plate stays off, as in
stock firmware.

- The tube only heats while air flows (at least 3 L/min, on the flow sensor
  the firmware checks in therapy) and a heated tube is connected and switched
  on. The same 30-minute rest, with the blower running, follows a standby
  Warm-up, so the tube heats there too.
- With the water tub in, the drying run lasts the full 30 minutes. Combined with
  [Drying with the End Cap](#drying-with-the-end-cap), it ends after 15 minutes
  once the end cap is in.
- It heats at no more than half power, and less the closer the tube is to its
  setting.
- To skip the tube heating for one drying run, hold Home for at least two
  seconds while it runs and then let go (this needs the Warm-up patch's Home
  hold). The lights blink twice. The tube stays off until that drying run
  ends, which then lasts the full 30 minutes, also with the end cap in.
- There is no menu setting: the patch is the switch. SX567 only.

## Header Clock

Enable **Clock** in clinical **Options** to replace the Home and active
therapy-screen titles with the device time in 24-hour `HH:MM` format. In a
build with [Header Climate](#header-climate) the row is called **Header** and
has the choices Off, Clock and Climate.

## Header Climate

This optional readout (SX567 firmware) replaces the Home and therapy-screen
titles with the climate values, for example `27° 41° 85%` (`27.4° 41.0° 85%`
with decimals on):

| Field | Source |
|-------|--------|
| Tube temperature | Measured `HTT`; `--` without a heated tube |
| Humidifier plate temperature | Measured `HPT`; `--` with the end cap fitted |
| Relative humidity | Estimated at the tube temperature |

Temperatures follow the device's °C/°F setting. With the end cap fitted
instead of the humidifier the readout stays, for example `29° --° 38%`: the
chamber adds no moisture, so the RH value is the room air warmed to the tube
temperature (or the room RH without a heated tube). Outside therapy there is
no airflow, so the RH value is the room air at the tube temperature.
Menu screens keep their own titles unless [Always show](#always-show) is on. The
page counter (for example `1/3`) is hidden while the readout is shown.

The device has no humidity sensor in the air path, so the RH value is
estimated from a model of the humidifier chamber (`patches/humidity_model.h`):
the room air plus the smaller of a plate bound and the stock heater-power bound
on the added moisture, divided by the saturation humidity at the tube
temperature. The plate bound uses a coupling of `0.27`
(`HUMIDITY_PLATE_COUPLING` in `patches/humidity_model.h`).
Treat the value as a guide to the trend, not a measurement. It is probably too
high in the first minutes, can read 100% when the estimate is above saturation,
and has not been checked against a hygrometer.

With custom settings, the **Clock** row in clinical **Options** becomes
**Header**, with the choices Off, Clock and Climate (default Climate). Climate
shows the readout, also with the end cap fitted. Clock shows only the time,
and Off keeps the stock titles. A Clock setting saved by an earlier build keeps
its meaning (Off or Clock). Without custom settings the readout is on.

Enable it with `--patch-header-climate y`. It is off by default and needs the
header clock patch (on by default).

### Always show

`--patch-header-climate-always y` shows the readout in every screen title, so
menus such as Settings and My Options show it instead of their names. It needs
`--patch-header-climate` and follows the **Header** setting.

### Decimals

`--patch-header-climate-decimal y` (off by default) shows the tube and plate
temperatures with one decimal, `27.4`. Without it they show whole degrees, `27`.
It has no effect without `--patch-header-climate`.

## Keep Backlight

Hold the dial for three seconds to toggle screen keep-awake.
Home and dial illumination blink once when enabled and twice when disabled.
The switch works during therapy and in standby, and starts Off after reboot.

## Drying with the End Cap

When you stop therapy with the humidifier on, the blower keeps running for up
to 30 minutes to dry the tube. In stock firmware, taking the water tub out and
putting in the end cap (the closed side cover) stops that drying straight away.
With `--patch-cooldown-endcap y` the drying carries on with the end cap in
until the 30 minutes are up, so you can empty and clean the tub while the tube
is still being dried.

- Everything keeps going as it was before the swap. The humidifier plate stays
  off, as in stock firmware. If Tube Drying is also patched in, the heated tube
  keeps heating as well.
- After the 30 minutes the machine goes back to normal standby. If Tube Drying
  is also patched in and a heated tube is connected and switched on, the
  drying with the end cap in stops after 15 minutes instead, counted from the
  moment you stopped therapy: the heated tube is dry sooner, and the end cap
  keeps moisture from being added. With the water tub in, the full 30 minutes
  still apply.
- There is no menu setting: the patch is the switch. SX567 only.

## Average Flow Kept Between Sessions

The plate heater works out its power from the average blower flow (AFL, a
one-minute average). Stock firmware sets that average back to 0 every time
therapy starts, so the plate gets no power for about 30 seconds and only reaches
full power after about 3 minutes, while the average climbs back to the real flow.
With `--patch-avg-flow-keep y` the average keeps its last value, so the plate has
its normal power from the first second.

- The value is the average at the end of the last session. It lives in RAM, so
  after a power cut it starts from 0 again, as in stock firmware.
- A mask taken off just before you stop therapy can leave a high value; the
  plate then gets more power than needed for about a minute. The plate limits are
  unchanged.
- There is no menu setting: the patch is the switch. SX567 only.

## Therapy Screen Timeout

Off by default. When enabled, the screen stays on for 60 seconds after your
last touch during therapy, instead of the stock 10 seconds. The screen also
stays on for the whole pressure ramp, and the 60 seconds start counting when
the ramp is finished. Standby is unchanged.

## Motor Runtime Warning

The patch removes the "Motor life exceeded" nag screen that stock firmware can
show after roughly 20,000 blower runtime hours.

Only the warning screen is removed. The device still tracks and reports its
actual runtime hours,
and no therapy records, service information, or usage data are erased.

## Missing SD Card Warning

Stock firmware shows "No SD card detected, press OK to continue" only when the
device powers up without a card. With this patch the same message also appears
in Standby as soon as the card is removed, and comes back thirty minutes after
each OK, until the card is inserted again. A card taken out to read its data
is then not forgotten at bedtime. If the card is removed during therapy, the
message appears when therapy stops; nothing is shown during therapy.

If the message is still on screen when therapy starts, it comes back as soon
as therapy stops.

The message follows the stock setting that enables the power-up warning, so a
device with that warning turned off stays silent. Firmware versions 0302 and
0305 have no such setting, so there the message is always on. There is no menu
setting: turn it on when patching with `--patch-sd-warning y` (off by default).
Works on AirSense 10 firmware 0302, 0305, 0306, 0401 and 0402.

## EDF Recording

Stock Air10 variants and therapy modes record different subsets of the
available EDF data. The patch enables a common recording superset so switching
therapy mode does not remove data that the firmware is able to record.

The files remain standard EDF files on the SD card. Signals not used or
produced by the active therapy mode or connected hardware may remain empty or
zero, and the additional channels can make the files slightly larger.

## myAir Cloud Compatibility

myAir accepts sessions only when the selected therapy mode is supported by the
reported device model. Using a mode unlocked from another AirSense or AirCurve
variant can otherwise cause cloud reporting to be rejected.

The patch keeps the reported model compatible with the selected therapy mode
while preserving the device serial number and existing cloud provisioning.

## Replacement LCD Driver

An optional universal LCD driver supports ILI9325 and ILI9328 panels, which are
among the most readily available replacement displays for these devices. This
allows a compatible replacement panel to be used when the original display is
damaged or unavailable.

The controller is detected at startup. Devices with the original ILI9341 panel
continue to use the stock display path, so the same patched image can support
both the original and replacement controllers. Enable this driver with
`--patch-fw-lcd y`.
