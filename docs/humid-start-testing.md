# Humid Start: field manual

Notes for testing the Humid Start and header climate readout on the device.
The estimate has not been checked against a hygrometer, so treat every number
as a guide until you have measured it yourself.

## What it does

At the start of therapy the stock device heats the tube straight away, while the
water chamber needs many minutes. The early air is warm and dry. Humid Start
caps the tube setpoint at the temperature where the estimated humidity gives
your target RH, and lets that cap rise as the plate warms. The cap is never
below 16 °C, the lowest tube setting (or the Min Tube value), and the tube heater
stays off while the measured tube is above the cap. It starts once the cap is
more than 0.5 °C above the tube.

It only acts with Climate Control on Auto, Tube Temperature set to a number (not
Auto) and the humidifier active.

Warm-up ends when the first of these happens:

- the cap reaches your tube setting;
- 60 minutes have passed.

The tube is then released to its setting. If it was held back, the humidity
model keeps aiming for that setting until the measured tube is within 1 °C of
it, for at most 5 minutes, so the plate does not cool at the hand-off. After
that the stock humidifier control runs unchanged.

### Plate boost

While the tube is held back, the humidity model aims above your tube setting, so
the plate gets extra power. It aims as far above the setting as the cap is below
it, up to 37 °C. With the tube setting at 30 °C and the tube keeping up:

| Cap | Model aims for |
|-----|----------------|
| 23 °C or lower | 37 °C |
| 26 °C | 34 °C |
| 28 °C | 32 °C |

The extra fades out when the tube falls behind the cap: all of it up to 0.5 °C
behind, none from 1.5 °C behind.

### How fast the tube heats

How fast the tube warms depends on how far the setpoint is above the measured
temperature:

- Released to its full setting, with a gap of 3 °C or more, it heated at about
  2 °C per minute in tests.
- Held just below a cap that is only 1 to 3 °C above it, it heated at about
  0.3 to 0.6 °C per minute.

The setpoint is the cap itself, so the tube can lag a little below the cap
while it rises. A lead over the cap was tried and turned out unnecessary; it
also made the tube and plate heaters swing, since they share one power budget.
A higher cap, from a lower target or a higher
coupling, still makes the tube warm both higher and faster.

## How the moisture is estimated

The device has no humidity sensor in the air path, so the moisture is worked out
from other readings:

```
ah_sat(T) = 4.61 + 0.436 T + 0.00122 T^2 + 0.000427 T^3          (g/m3)
room      = HAH x ah_sat(HAT)                                    moisture of the room air
plate     = ah_sat(HAT + coupling x (HPT - HAT)) - ah_sat(HAT)   bound from the plate temperature
power     = (PPA/100 - k0) / (k1 x AFL)                          bound from the heater power
added     = the smaller of plate and power, never below 0
outlet    = room + added
RH shown  = 100 x outlet / ah_sat(HTT), limited to 0 to 100
```

`power` is only used above 8 L/min and with a valid calibration.

### Why the power bound cannot be used during warm-up

The power bound assumes all the heater power turns into vapour. That is only
true once the water is warm. While it warms, most of the power heats the water
and the plate, and only what is left evaporates. The heater duty also carries no
warm-up information: it stays at 51 to 54 % from the first sample, even before
any flow. So the power bound claims about 20 g/m3 of added moisture in the first
minute, when the water is cold. A cap built on that would let the tube heat
straight away, which is the stock problem again.

In steady state the heat in equals the evaporation plus the losses, so the power
bound is the right figure there. The plate bound has the right shape for
warm-up, because the moisture rises as the water warms, but its scale (the
coupling) is a guess.

### Where the bounds cross

With the earlier coupling of 0.30 the power bound became the smaller one after about 2 to
3 minutes in test runs. After that the estimate was flat at about 13 g/m3,
while the plate was still climbing from 56 to 68 °C. Real moisture almost
certainly kept rising over those minutes, so 0.30 was probably too generous. The default became 0.25 and is now 0.27.

### Calibrating the coupling from steady state

Once the plate sits at its limit, the power bound is the stock model's own
prediction of the moisture. Choose the coupling so the plate bound reaches that
same value at that point:

```
ah_sat(T) = ah_sat(HAT) + power          solve for T
coupling  = (T - HAT) / (HPT - HAT)
```

Example: plate 68.0 °C, ambient 32 °C, power bound 13.7 g/m3 gives T = 38.5 °C and
a coupling of about **0.18**. A second test run gave about 0.175. This assumes the stock
calibration is right in steady state. With a coupling near 0.18 the plate bound
stays the active limit through most of warm-up, rises smoothly from about 8 to
13.7 g/m3, and meets the power bound at the plateau.

## What you see

The header shows `tube° plate° RH%`, for example `24.9° 27.5° 45%`.

| Field | Source |
|-------|--------|
| Tube | Measured `HTT` |
| Plate | Measured `HPT` |
| RH | Estimated at the tube temperature |

A value of 100 % or more means the estimate is at or above saturation at the
tube temperature. Air cannot hold more than saturation, so above 100 % the real
air holds less moisture than the estimate says.

The estimate is not a proven upper bound. It is probably too high in the first
minutes, because the water lags the plate. In steady state it is the stock
model's own prediction, which could be off in either direction. A hygrometer or
the water-weighing check below is the only way to find out.

## The settings

| Setting | Where | What it changes | Default |
|---------|-------|-----------------|---------|
| Target RH (%) | Clinical menu, Comfort (with the Target Humidity patch) | The humidity the stock controller aims for, and where the cap sits | 85 |
| Min Tube | When patching: `--humid-start-min-tube` | The lowest the cap goes, so the first air is at least this warm | 16 °C |
| Header | Clinical menu, Options | Off, Clock or Climate (the readout above) | Climate |

Humid Start has no menu switch: the patch is the switch. To turn it off, build
and flash without it.

In a cold room, patch with a higher Min Tube (for example 23). The tube then
heats to it right away and waits there until the RH catches up. The higher it
is, the warmer and drier the first minutes are.

The tube temperature setting is the stock one.

### The coupling

The coupling is the plate bound: the fraction of the plate's rise above room
temperature over which the air picks up moisture. It only matters while the
plate is warming and that bound is the smaller one. It has no effect once the
heater-power bound takes over.

It is fixed at 0.27 in the firmware; there is no menu setting for it. A lower
value would hold the tube colder for longer (more condensation risk), a higher
value would warm the tube sooner with drier early air. Changing it means a new
build (`HUMIDITY_PLATE_COUPLING` in `patches/humidity_model.h`).

## Flow and the achievable humidity

In the stock humidifier model, the moisture the chamber can add for a given
heater power falls as the flow rises. The humidity the device can reach may
therefore decrease with increased flow. The average flow depends on the
pressure, the mask's vent and any leak, not on whether you are awake or asleep.
Your own breathing adds little to the average.

If the humidifier cannot reach the target at your tube setting, the header
settles below the target. A lower tube setting, a lower target or a lower flow
(for example a smaller leak) brings them together. How much the flow matters on
your device is not measured here; a hygrometer at the mask would show it.

The plate stays at its limit once it reaches it (68 °C in the stock firmware).
Raising that limit changes a thermal safety limit of the humidifier and is not
recommended.

### Target RH and the tube setting

- A high target (95 to 98 %) keeps the air within about 1 °C of its dew point.
  Condensation in the tube is likely. 85 to 90 % gives more margin.
- Lowering the target raises the cap, so the tube is allowed to warm earlier and
  faster.
- Lowering the tube setting lowers the final tube temperature and the
  humidity needed to reach the target. If the humidifier cannot reach the target
  at your tube setting, the header settles below it. A lower tube setting, a
  lower target, or a lower flow brings them together.

### If the header disagrees with reality

Nothing in the menu scales the estimate in steady state, because the coupling
only affects warm-up. A hygrometer at the mask, or weighing the water tub before
and after a night, tells you how far off it is. The weighed amount can be
compared with the estimated one:

```
water per hour (g) = added moisture (g/m3) x flow (L/min) x 0.06
```

For example 13.7 g/m3 at 39.5 L/min is about 32 g per hour. If the real figure
is very different, the estimate can be changed in the source.

## How to run a test

1. Fill the water tub to its normal line. A nearly empty tub heats the plate
   too fast and also makes the output less predictable. Do not run for long with
   little water.
2. Use a realistic flow: a mask and your therapy pressure.
3. Start the session with the tube at room temperature.
4. In a terminal, from the repo folder in WSL with the ST-LINK attached:

   ```bash
   ./read-humid-start.sh -w 10 -c 0.27 -o climate-log.csv
   ```

   `-c` is the coupling (0.27 unless you changed it in the source), and `-m` the Min Tube the
   firmware was patched with. Besides the variables, each reading prints the
   Humid Start phase, the boost, the device's own calibration, the estimated
   absolute humidity at the mask end, the RH at the tube, the cap and the tube
   setpoint. `-o` adds one line per reading to the CSV file. Use `-w 20` for an
   overnight log.

5. Note the time, `HPT`, `HTT`, `PPA`, and the header values every few minutes
   for the first 20 minutes, then once more after 30 to 60 minutes.
6. Check the tube near the mask end for droplets.

What a good run looks like:

- `HTT` stays close to room temperature at first, then rises as `HPT` rises.
- The header RH falls from 100 % toward your target as the tube warms.
- By the time `HPT` stops rising, `HTT` is near its setting and the header is
  near the target.
- Little or no condensation.
- The plate dips by 1 to 2 °C at most when the tube is released.

## Reading the variables

| Var | Meaning | Real value |
|-----|---------|-----------|
| `AFL` | Average blower flow | raw / 100 = L/min |
| `HPT` | Plate temperature | raw / 10 = °C |
| `HTT` | Tube temperature, measured | raw / 10 = °C |
| `HTS` | Tube temperature setting | raw / 10 = °C |
| `PPA` | Plate heater power | raw = % |
| `TPA` | Tube heater power | raw = % |
| `HAT` | Ambient temperature | raw / 10 = °C |
| `HAH` | Ambient RH | raw / 10 = % |

`HAT` reads high, often 5 to 10 °C above the room, because the sensor is in the
warm case. The room's moisture is still right, because the sensor's temperature
and RH are consistent with each other.

The plate and tube heaters share one power budget (about 97 %), so `PPA` and
`TPA` together stay below that.

## Troubleshooting

| Observation | Likely reason |
|-------------|---------------|
| Header shows 100 % or more for the first minutes | Normal. The tube is cooler than the dew point of the estimated air, and the estimate is probably high early on |
| Tube climbs fast at the start | The cap is well above the tube. The plate bound is large, or the tube was already warm. Lower the coupling |
| Tube is at room temperature for a long time | The cap is low because the plate is cold, or the target is high. Raise the coupling or lower the target |
| Header settles well below the target at the end | The humidifier cannot supply it at this flow and tube setting. Lower the tube setting, the target, or the flow |
| Estimated moisture is flat after the first 3 minutes | The power bound took over early. The coupling is probably too high; try 0.20 to 0.25 |
| Condensation | Lower the target, or raise the coupling a little so the tube warms earlier |
| Humid Start never holds the tube back | It only acts in Auto climate control, with Tube Temperature set to a number and the humidifier active. It also ends at once if the water already supports the tube setting |

## Warm-up can restart

Warm-up restarts after the tube controller has been idle for more than a minute,
for example after a pause with the mask off, or when you change the tube setting
or the target RH. If the water already supports the tube setting, it ends at
once. Otherwise the tube is held back again.

## Limits

- The coupling (0.27) is only tested on one device. About 0.18 is the steady-state estimate.
- The estimate was tuned on one device and one calibration (`k0 = 0`,
  `k1 = 0.001`).
- The estimate is not a proven upper bound; it can be off in either direction.
- This is a hobbyist modification. Do not rely on it for therapy decisions.
