# Custom VAuto

The `stm32-plus.bin` build can replace the stock VAuto within-breath
pressure-support behavior with Custom VAuto.

The therapy mode remains VAuto. Stock VAuto continues to select EPAP using the
normal Min EPAP, Max IPAP, and PS settings. Custom VAuto changes how pressure
support is delivered during inspiration and expiration, and can add
breath-by-breath adaptive support.

This is separate from the stock ASV and ASVAuto modes. It does not use their
settings and does not add a timed backup rate.

- select VAuto on the device
- use the normal VAuto pressure settings
- enable Custom VAuto in the clinical Therapy menu
- expect reports to identify the session as VAuto

<p align="center">
  <img src="../../images/custom-vauto-settings.png" alt="Custom VAuto settings in the clinical Therapy menu" width="240">
</p>

## Operating states

| Configuration | Pressure behavior |
|---------------|-------------------|
| Custom VAuto Off | Complete stock VAuto pressure behavior |
| Custom VAuto On, ASV Max zero | Custom inspiratory and expiratory pressure shape without adaptive boost |
| Custom VAuto On, ASV Max above zero | Custom pressure shape with breath-by-breath adaptive boost |

VAuto PS set to zero bypasses the custom wrapper. The device continues to run
the stock VAuto controller with zero pressure support: EPAP remains under stock
VAuto control, while custom pressure shaping, adaptive boost, expiratory relief,
pre-trigger assist, and Custom T/C are disabled.

## Controls

| Setting | UART | Range | Default | Menu | Visible modes | Function | Without `custom_settings` |
|---------|------|-------|---------|------|---------------|----------|---------------------------|
| Custom VAuto | `RPO` | Off, On | Off | Therapy | VAuto | Selects stock VAuto or the complete custom pressure-support path | On |
| ASV Max | `RCM` | 0.0 to 10.0 cmH2O, step 0.2 | 3.0 cmH2O | Therapy | VAuto | Limits adaptive boost above the custom base pressure shape; zero disables adaptive boost | `2 * VAuto PS` |
| ASV Sens | `RXM` | Very Low, Low, Med, High, Very High | Med | Therapy | VAuto | Scales the adaptive controller response | Med |
| EPS | `RDH` | 0.0 to 3.0 cmH2O, step 0.2 | 0.0 cmH2O | Therapy | VAuto | Maximum exhale relief below EPAP; zero disables relief | 1.0 cmH2O |
| Inh. Shape | see [Inh. Shape](#inh-shape) | 0 to 7, step 1 | 0 | Therapy, below EPS | VAuto | Higher values reach full support sooner within each inhale; 0 is the stock VAuto rise | `--vauto-inhale-shape` |
| Exh. Shape | `RDW` | 0 to 14, step 1 | 0 | Therapy | VAuto | Higher values retain more support during the expiratory descent | 0 |
| FL Boost | `RTI` | 0.0 to 5.0 cmH2O, step 0.2 | 0.0 cmH2O | Therapy | VAuto | Adds support during sustained flow limitation; zero disables it | Off |
| Start PS | see [Start PS](#start-ps) | Off, 0.0 to 10.0 cmH2O, step 0.2 | Off | Comfort, below VAuto Start EPAP | VAuto | PS at the start of the ramp, rising to the set PS | `--vauto-start-ps` |
| Custom T/C | `RPH` | Off, On | Off | Therapy | S, ST, VAuto, PAC | Uses custom multi-signal trigger and flow-shape cycle decisions | On where supported by the runtime path |

Firmware variable assignments and persistence are listed in the
[custom settings registry](../../custom_settings.md#assignments).

ASV Sens uses these controller multipliers:

| Setting | Multiplier |
|---------|------------|
| Very Low | 0.50 |
| Low | 0.75 |
| Med | 1.00 |
| High | 1.25 |
| Very High | 1.50 |

Ti Min remains a normal VAuto timing setting. It is not used as the Custom VAuto
enable switch.

## Breath shape: Inh. Shape, Exh. Shape and EPS

Three settings shape each breath. Each one owns its own part of the breath,
and all three keep following your breathing: a short breath stays short, a
long breath stays long.

<p align="center">
  <img src="../../images/custom-vauto-breath-shape.png" alt="Effect of Inh. Shape, Exh. Shape and EPS on one breath" width="560">
</p>

| Part of the breath | Setting | Higher value |
|--------------------|---------|--------------|
| Breathing in | Inh. Shape (0 to 7) | Full support is reached sooner |
| Start of breathing out | Exh. Shape (0 to 14) | Support lets go more slowly |
| Middle of breathing out | EPS (cmH2O) | Pressure may dip further below EPAP |

- **Inh. Shape** 0 is the normal VAuto rise. Higher levels feel closer to the
  quick rise of S mode with a short Rise Time.
- **Exh. Shape** 0 drops the support fastest, 3 follows the normal VAuto fall,
  7 holds the support longer. Levels 8 to 14 hold it longer still and also let go
  more gently: at 14 the top is held longest before the pressure falls away.
- **EPS** dips at most the set value below EPAP. The dip fades as the lungs
  empty, so the pressure is back at EPAP before the next breath. After a
  boosted breath the dip is smaller.

Inh. Shape 0, Exh. Shape 3 and EPS 0 come closest to the normal VAuto shape. Change
one setting at a time. A high Inh. Shape with a low Exh. Shape gives a short,
sharp pulse; if that feels like a push, raise Exh. Shape or lower Inh. Shape.

## Therapy behavior

### Stock behavior retained

Custom VAuto uses the stock VAuto pressure phase as its input, replaces the
within-breath pressure-support calculation, then passes the result through the
stock final pressure limiter.

| Behavior | Stock VAuto | Custom VAuto |
|----------|-------------|--------------|
| EPAP | Selected by the stock VAuto controller | Unchanged |
| Configured PS | Defines the difference between EPAP and full inspiratory pressure | Defines the nominal support range used by the custom pressure shape |
| Inspiration | Stock VAuto pressure waveform | Custom base shape with optional adaptive boost |
| Expiration | Stock pressure return toward EPAP | Custom downslope with adjustable exhale relief |
| Trigger preparation | Stock response | May add up to 0.4 cmH2O of pre-trigger pressure assist |
| Trigger and cycle decisions | Configured stock thresholds | Stock thresholds or Custom T/C decisions |
| Final pressure | Limited by Max IPAP | Adaptive boost and FL Boost can exceed the selected Max IPAP; see Pressure limits |
| Backup rate | None | None |
| Reported mode | VAuto | VAuto |

### Base pressure-support shape

Let:

- `PS` be the configured VAuto pressure support
- `x` be the normalized stock pressure-support command; `1` represents the configured PS
- `e` be the current expiratory offset, at or below zero

The non-adaptive custom support shape is:

```text
base(x) = 0.45 + lerp(e, PS - 0.45, x)
```

At full inspiration, `base(1) = PS`. During the transition, the custom curve
connects the expiratory offset to the configured support. This base shape
remains active when ASV Max is zero.

### Inh. Shape

Stock VAuto raises the support gradually over the whole inhale. The rise
follows each breath: a short inhale gets a quick rise, a long inhale a slow
one. Inh. Shape keeps that, but brings the support in sooner. It bends the
stock pressure phase `x` (0 at the start of the inhale, 1 at full support)
before the shapes above use it:

```text
x_inhale = 1 - (1 - x)^n
```

| Level | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|-------|---|---|---|---|---|---|---|---|
| n | 1 | 1.25 | 1.5 | 1.75 | 2 | 3 | 4 | 6 |

Level 0 is the stock rise. Each level still starts at the start of the inhale
and ends at full support when the stock phase does, so the timing of each
breath is kept; only the part in between moves forward. A fractional n is the
mix of the two whole-number curves around it, for example n = 1.5 is half of
n = 1 and half of n = 2. The low levels are close together on purpose, so the
first steps are small. FL Boost and the
adaptive boost use `x_inhale` too. The exhale part is not changed.

Because the rise follows each breath, the effect in seconds depends on how
long you breathe in. As a rough guide, level 7 reaches 90% of the support in
about a third of the time level 0 needs. Inh. Shape cannot be faster than about
0.25 s, because the stock phase only starts once VAuto has detected the inhale.

Inh. Shape has no fixed variable. Like Start PS, it takes a free reclaimed
variable (`RCW`, `RDM`, `RDF`, `RCF`, `RCH`, in that order) after Start PS has
taken its own. Without a free variable there is no menu row and the patched
`--vauto-inhale-shape` level is used. A stored value outside 0 to 7, left by
another setting in the same variable, counts as level 0.

### Adaptive boost

The adaptive controller builds a reference from fully observed inspirations,
without a fixed tidal-volume target. Each checkpoint starts with the average of
its first 20 measurements before it is used to adjust support. Subsequent
measurements update a two-stage moving reference. At roughly 50 ms checkpoints,
the controller compares cumulative inspired volume with the reference at the
same point in the breath:

```text
volume_ratio(t) = current_volume(t) / reference_volume(t)
```

A ratio between approximately `0.94` and `0.96` is treated as neutral. Lower
values request more support. Higher values reduce the adaptive contribution,
but never below the custom base shape.

| Current breath | Response |
|----------------|----------|
| Smaller than the recent reference | Increase adaptive pressure support |
| Close to the recent reference | Stay near the custom base pressure shape |
| Larger than the recent reference | Reduce adaptive boost |

The controller output is scaled by ASV Sens and gradually enabled at the start
of inspiration:

```text
adaptive_factor =
    clamp(1 + sensitivity * PID(volume_error) * startup_ramp, 1, 2.5)
```

The adaptive branch uses a steeper pressure-phase curve:

```text
q(x) = 0.75x + 0.25(1 - (1 - x)^4)
```

The adaptive factor blends or scales this curve. ASV Max then places a relative
limit on the resulting support:

```text
support(x) = clamp(adaptive_shape(x), base(x), base(x) + ASV Max)
```

ASV Max is not an absolute pressure setting. ASV Sens changes the strength of
the controller response rather than adding a fixed pressure amount.

The adaptive response is stabilized by:

| Behavior | Purpose |
|----------|---------|
| Two-stage moving reference | Limits how strongly one breath can change the reference curve |
| Early-inspiration limiting | Gradually enables the adaptive factor at the start of inspiration |
| Boost engagement limiting | Limits the first breaths when adaptive boost engages or re-engages |
| Post-large-breath dampening | Temporarily lowers the neutral comparison range after an unusually large breath |

### Flow-limitation boost

FL Boost adds pressure support while the device reports sustained inspiratory
flow limitation, independent of the volume-based adaptive boost. It reads the
firmware's fuzzy flow-limitation index (`FFL`, reported as `FlowLim.2s`,
0.00 to 1.00) once per breath, at the start of inspiration, and averages it
with a fast attack and a slow release:

```text
rate  = 0.15 if FFL > level else 0.03
level = level + rate * (FFL - level)
fl_ps = FL Boost * clamp((level - 0.05) / (0.25 - 0.05), 0, 1)
```

A single flattened breath moves the level by at most 15% of its FFL value. A
mildly flattened breath (FFL below about 0.33) adds nothing. One fully
flattened breath (FFL 1.00) adds half of the setting on the next breath, which
then fades over about 35 breaths. Sustained flow limitation reaches the full
setting within a few breaths. The slow release fades the support over a
few minutes after flow limitation clears (about 17 breaths to fall from full
to half), so the boost does not switch off as soon as it starts working.

The boost rises along the same curve as the rest of the inhale pressure, so it
arrives no faster than the base shape, and is added to it:

```text
base_fl(x) = base(x) + fl_ps * clamp(x, 0, 1)
```

When ASV Max is above zero, the larger of the two boosts applies; they do not
add:

```text
support(x) = max(base_fl(x), min(adaptive_shape(x), base(x) + ASV Max))
```

Like the adaptive boost, FL Boost raises the peak
support used for the expiratory downslope, reduces EPS relief through the
`peak_support - PS` term, and can exceed the selected Max IPAP. FL Boost is
not limited by ASV Max.

The patch marks `FFL` as a runtime source so the firmware computes it in
VAuto even when the extra-modes patch is not applied.

Custom VAuto needs a positive PS: with PS at 0.0 the controller leaves the stock
VAuto shape in place and FL Boost has no effect. The FL Boost row is therefore
greyed out (visible but not editable) while PS is 0.0 and editable again when PS
is raised. The stored setting is kept. Grey-out needs the SX567 firmware.

### Expiration and pre-trigger assist

The expiratory downslope uses the largest support reached during inspiration.
EPS sets the maximum exhale relief below EPAP; zero disables relief. After an
inspiration lasting at least 0.7 seconds, adaptive boost reduces the initial
relief. The equations below assume unchanged settings:

```text
relief = max(0, EPS - 0.25 * max(0, peak_support - PS))
```

The relief fades with remaining integrated breath volume and with current and
recent expiratory timing. Exh. Shape (0 to 14) controls the descent between peak support
and the expiratory offset. Higher levels hold more support during this descent:

```text
s = -0.75 + 0.25 * Exh. Shape
xc = clamp(x, 0, 1)
x_exp = xc + s * xc * (1 - xc)
support_exp = min(lerp(exhale_offset, peak_support, x_exp), end_support)
```

The resulting expiratory support is capped at `end_support`, the support at
the end of inspiration.

Level 0 gives the original custom curve `0.25*xc + 0.75*xc^2`;
level 3 follows the stock curve between the custom pressure endpoints; level 7
gives `2*xc - xc^2`.

Levels 8 to 14 keep the level 7 curve but stretch the fall in time. The phase is
blended towards its square root, fourth root and eighth root, which slow the
fall down by up to a factor of eight, and the level 7 formula is applied to
the result:

```text
q1 = sqrt(xc),  q2 = sqrt(q1),  q3 = sqrt(q2),  p = (level - 7) / 7
root = xc + 3p (q1 - xc)                for p <= 1/3
root = q1 + (3p - 1)(q2 - q1)           for 1/3 < p <= 2/3
root = q2 + (3p - 2)(q3 - q2)           for p > 2/3
u    = clamp(2 xc, 0, 1)
xs   = xc + u^2 (3 - 2u) * (root - xc)
x_exp = 2*xs - xs^2
```

The smooth fade (`u`) switches the stretch off below a phase of 0.5, so the
pressure still settles at EPAP before the next breath and the curve has no
corner. Level 7 is the same curve with no stretch, so the levels follow on
smoothly. A stored
value above 14, left by another setting in the same variable, counts as level 0.

During expiration, the wrapper also projects flow approximately 80 ms ahead.
When the projected flow crosses the trigger threshold and current flow is
positive, it can add 0.2 or 0.4 cmH2O of support before the detected inspiration. This
assist only starts once the flow of the current exhale has gone below
-3 L/min, so it cannot lift the pressure right after the inhale ends.

### Trigger and cycle

Custom T/C is available in S, ST, VAuto, and PAC. The EasyBreathe pressure
waveform does not use Custom T/C.

Custom trigger combines:

- current positive patient flow
- accumulated positive-flow volume
- pressure below the current target
- proximity to the recent typical breath timing

The custom score takes control when commanded pressure is stable or the
projected flow indicates a likely inspiration. A score at or above `1.0` requests
inspiration; a lower score holds expiration. At other times, the
configured stock trigger threshold remains in use.

Custom cycle compares leak-compensated flow with its peak during the same
inspiration. The configured Cycle setting supplies the stock fraction
`s`, from which the custom threshold is calculated:

```text
custom_cycle_fraction = 0.5s - 0.225
```

Expiration is requested when flow falls below that custom fraction of peak
flow, or when a low-flow counter reaches 600 ms. The counter counts up while
flow is below the configured Cycle fraction of peak flow, and down otherwise.

Custom T/C cannot shorten inspiration below Ti Min or bypass the minimum
expiratory time. Ti Max still ends inspiration, and modes with timed backup
can still start a breath without a patient trigger. Before another patient
trigger can be accepted, flow must fall below the configured Trigger threshold.

With Custom T/C Off, triggering and cycling use the configured stock
sensitivities.

### Pressure limits

Exhale relief cannot lower the base pressure target below 4 cmH2O. If the stock
target is already lower during a transition, Custom VAuto does not lower it
further.

Max IPAP limits the stock VAuto baseline. In VAuto it also sets how high EPAP
can rise: the pressure midpoint stops at Max IPAP - PS/2, so EPAP stops at
Max IPAP - PS. Adaptive support and FL Boost are added after that limit and are
not capped by Max IPAP. When the midpoint is at its ceiling, inspiratory
pressure can reach Max IPAP plus the boost (up to 5 cmH2O for FL Boost). Set Max
IPAP with that headroom in mind. EPAP is not raised by either boost.

ASV Max limits the adaptive addition relative to the custom base shape, not
absolute IPAP. FL Boost is limited by its own setting, at most 5 cmH2O, and not
by ASV Max.

The stock final limiter uses the upper allowed bound of the Max IPAP setting,
not the value selected in the menu.

## Start PS

Stock VAuto ramps only the pressure reference; the pressure support stays at
the full PS from the first breath. Start PS makes the support ramp as well:
it starts at the Start PS value and rises to the set PS over the ramp.

| Setting | Range | Default | Menu | Visible modes | Function |
|---------|-------|---------|------|---------------|----------|
| Start PS | Off, 0.0 to 10.0 cmH2O, step 0.2 | `--vauto-start-ps`, off | Comfort, directly below the VAuto Start EPAP row | VAuto | PS at the start of the ramp; Off turns the feature off, 0.0 ramps support up from zero |

In AirBreaker, Start PS is an enable checkbox with a value field that is greyed out until the box is checked; it starts at 3.0 cmH2O when first enabled. Unchecked passes `off`; the field accepts 0 to 10.

On the device the row steps Off, 0.0, 0.2, ... 10.0. The stored value is 0 for Off and `(n - 10) / 50` cmH2O otherwise, so 0.0 is a real ramp start.

```text
progress = clamp01((F[2D] - F[05]) / (F[28] - F[05]))
effective_ps = Start PS + (PS - Start PS) * progress
```

Only the support above EPAP is scaled, so EPAP follows the stock ramp and only
IPAP is lower. Start PS above the set PS is limited to the set PS; support is
never increased above the set PS. It is only applied while the stock ramp is
running (remaining ramp time F[2E] above zero), so it ends with the ramp even if
the pressure reference stops slightly short of its target. It is not applied
outside the ramp (no ramp or a ramp start equal to the target) and applies with Custom VAuto on or off.
The 4 cmH2O pressure floor of Custom VAuto still applies.

The scaling applies to the whole support above EPAP as Custom VAuto computed
it, so the boosts ramp with it: the adaptive boost limited by ASV Max and, when
it is built in, FL Boost. While the ramp runs, the support is

```text
support_ramped = support * (Start PS + (PS - Start PS) * progress) / PS
```

where `support` is the shaped support including any boost. At the start of the
ramp a boost is therefore scaled down by the same factor as the base support,
and by the end of the ramp it is back at full strength.

The menu row needs a free reclaimed variable, chosen when the firmware is
patched; see [dynamic slot choice](../../custom_settings.md#dynamic-slot-choice).
If none is free (for example with every feature enabled), there is no row and
the patched value of `--vauto-start-ps` is used.

## Ramp Hold

Normally the ramp starts climbing right away. Ramp Hold is for people who want
a longer, calmer start: with a fixed Ramp Time, the pressure and the pressure
support stay at their start values for the first half of the ramp time, and
only then rise to normal over the second half.

Example: with Ramp Time 20 minutes, the Start EPAP and Start PS stay put for
10 minutes, then both climb together over the next 10 minutes and arrive at the
normal pressure and PS exactly when the ramp ends. The second half climbs
twice as fast as a normal ramp would, because it covers the same distance in
half the time.

| Option | Values | Default | Menu | Visible modes | Function |
|--------|--------|---------|------|---------------|----------|
| Ramp Hold | `--vauto-ramp-hold` y or n | n | None, set when the firmware is patched | VAuto | Holds a fixed ramp at its start values for the first half of the ramp time |

- It works with a fixed Ramp Time only. Ramp Auto is not changed.
- It holds the Start EPAP even when Start PS is Off, and it holds Start PS only
  when Start PS is on.
- It needs the ramp to rise. If the Start EPAP is at or above the normal
  pressure, the stock ramp is used.
- At the very start, the machine still brings the pressure up to the Start EPAP
  the usual way before the hold begins.
- The ramp time on the screen and the end of the ramp are unchanged, and the
  stock ramp keeps running underneath. Only the pressure and PS actually
  delivered are held back.
- Ramp Hold has no menu row, so it is not stored in the device settings. It
  stays on or off for as long as the patched firmware is installed.

How it works: the stock ramp rises in a straight line from the ramp start
reference F[05] to the target F[28], so `progress`, as in
[Start PS](#start-ps), is also how much of the ramp time has passed. Ramp Hold
replaces it with a held progress that stays at 0 for the first half:

```text
held_progress = clamp01(progress * 2 - 1)
ramped_reference = F[05] + (F[28] - F[05]) * held_progress
```

The pressure limiter then uses `ramped_reference` instead of F[2D], and Start
PS uses `held_progress` instead of `progress`. The value F[2D] itself, and the
stock ramp that computes it, are not changed.

## Backup rate

Custom VAuto does not provide timed backup breaths. Control of the stock ASV
and ASVAuto backup response is a separate
[ASV backup-rate feature](asv_backup_rate.md).

## Caveats

- Large leaks or unstable triggering can distort flow and volume tracking.
- ASV and ASVAuto settings do not control Custom VAuto.
