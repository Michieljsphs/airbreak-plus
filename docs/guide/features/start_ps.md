# Start PS

With the stock ramp, only the base pressure (EPAP) starts low and rises over
the ramp. The pressure support (PS, the extra pressure while breathing in) is
at its full setting from the first breath. Start PS lets the support ramp too:
it starts at the Start PS value and rises to the set PS by the end of the ramp.

Start PS is its own patch. It works in VAuto (with or without
[Custom VAuto](custom_vauto.md)) and in S, ST, T and PAC (also with
EasyBreathe).

## Enabling

Build with `--patch-start-ps y`, or tick Start PS in AirBreaker. It is off by
default. `--start-ps` sets the starting value: `off`, or 0 to 10 cmH2O in steps
of 0.2. Default: `off`. In AirBreaker, Start PS has a checkbox next to its
value: unticked is `off`, and ticking it fills in 3.0 cmH2O to start from.

When the build has a free setting slot, Start PS also gets a menu row, and
`--start-ps` is only its first value. Without a free slot there is no row and
the value chosen when patching is used. See
[which slot it uses](../../custom_settings.md#start-ps-slot).

| Setting | Range | Menu | Modes |
|---------|-------|------|-------|
| Start PS | Off, 0.0 to 10.0 cmH2O, step 0.2 | Comfort, below Start EPAP | VAuto, S, ST, T, PAC |

- **Off**: the support stays at its full setting during the ramp, as stock.
- **0.0**: the ramp starts with no support at all, only EPAP.
- **Any other value**: the ramp starts with that much support.

## How it works

- Start PS only acts while the ramp runs. With Ramp off, or once the ramp
  time is over, the support is the normal setting.
- The support rises evenly over the ramp, in step with EPAP. Halfway through
  the ramp the support is halfway between Start PS and the set PS.
- Only IPAP is lowered: EPAP follows the stock ramp as before.
- Start PS never raises the support. A Start PS above the set PS has no effect.
- With Custom VAuto on, the support it shapes (including its boosts) is
  scaled down by the same amount at the start of the ramp and is back to
  full strength at the end.

Example: Ramp Time 20 minutes, Start EPAP 5, EPAP 8 and PS 4 cmH2O, Start PS
1 cmH2O. The first breaths get EPAP 5 and IPAP 6. After 10 minutes EPAP is
6.5 and IPAP 9. After 20 minutes the ramp ends at EPAP 8 and IPAP 12.

## Ramp Hold

Normally the ramp starts climbing right away. Ramp Hold is for a longer,
calmer start: with a fixed Ramp Time, the pressure and the pressure support
stay at their start values for the first 2 minutes, and only then rise to
normal over the rest of the ramp time (a Ramp Time of 2 minutes or less is not
changed). Build with `--patch-ramp-hold y`, or tick
Ramp Hold in AirBreaker (default off). It works with or without the Start PS
patch; with both, Start PS is held too.

Example: with Ramp Time 20 minutes, the Start EPAP and Start PS stay put for
10 minutes, then both climb together over the next 10 minutes and arrive at the
normal pressure and PS exactly when the ramp ends.

- It works with a fixed Ramp Time only. Ramp Auto is not changed.
- It holds the Start EPAP even when Start PS is Off.
- It needs the ramp to rise. If the Start EPAP is at or above the normal
  pressure, the normal ramp is used.
- At the very start, the machine still brings the pressure up to the Start EPAP
  the usual way before the hold begins.
- The ramp time on the screen and the end of the ramp are unchanged. The
  pressure and PS actually delivered, and the EPAP number on the therapy
  screen, are held back.
- Ramp Hold has no menu row. It stays on or off for as long as the patched
  firmware is installed.
- It works in the same modes as Start PS.

## Not supported

- CPAP, AutoSet and APAP have no pressure support.
- iVAPS and ASV change the support breath by breath to reach their targets;
  ramping it as well would work against that, so Start PS leaves them alone.
