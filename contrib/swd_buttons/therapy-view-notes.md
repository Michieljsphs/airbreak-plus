# Therapy screen in the window: read-only findings

Read during therapy on SX567-0401 (VAuto, flow trace on the Graph screen), with the window's OpenOCD
connection, no presses and no writes. Addresses are for this build and this boot unless marked fixed.

## 1. No copy of the screen in RAM

- FSMC: bank 2 (0x64000000, BCR2 0x1011, BTR2 0x2a00) is the LCD, bank 3 (0x68000000, BCR3 0x1011) the
  external SRAM, bank 4 is off. The external SRAM is 256 KB (it repeats every 0x40000).
- Two dumps of the external SRAM 2 s apart, while the trace and the numbers were moving: only small areas
  changed (largest 4.2 KB at 0x6800bcb0). A 240x320 RGB565 frame is 150 KB; internal SRAM is too small for
  one too. The firmware draws straight into the LCD controller's own memory.
- Reading that memory back would mean sending commands on the LCD bus while the firmware draws: not done.
- So the therapy view has to be drawn from values, like the menus.

## 2. What the therapy page shows, as text and numbers

`gui_therapy_pages` at 0x6800BB60 (fixed for 0302..0402) holds two pages: [0] the bar/graph page, [1] the
data page. Page layout as in patches/therapy_screen.c (`struct page`): +0x08 rows, +0x0C count, +0x20 id,
+0x38 choice and bar byte.

Seen on page [0] (id 9, 6 rows, choice 5, bar 1):

| Row | vtable | What it holds |
|-----|--------|---------------|
| 1 | 0x080F42A4 | mode text object at +0x7C (vtable 0x080EF460): "VAuto", "PS 6.0" |
| 2 | 0x080F424C | pressure numbers at +0x10, object vtable 0x080FB3A4: +0x08 and +0x0C raw values (/50 = cmH2O, 548 and 248 = 11.0 and 5.0), +0x10 and +0x15 the texts "5.0" and "11.0" as drawn |
| 3..5 | 0x080F42FC | graph and footer rows |

The numbers changed with the breaths (4.9/10.9 -> 5.0/11.0). Reading the texts gives exactly what the
device prints, units and rounding included. Page [1] (id 11, 8 rows) holds the data page; its numbers read
"0.0" while it was not shown.

Other values (leak, flow, ramp) are in the therapy floats (docs/therapy_fvars.md, base 0x2000E948 for
0401) and the variable tables the Settings tab already reads; header climate values as in the Live tab.

## 3. Graph data of the patches

Both graphs keep their own buffer in a node of the therapy-worker list (group 2). The list heads are at
manager+0x08 (manager pointer at 0x2000e72c on 0401, from `therapy_manager_get` at 0x080A0B62). The patch
nodes are the ones in external SRAM whose method table has six identical entries and one tick.

**Flow trace** (`trace_state_t`, 512 bytes, node 0x68037490 this boot), one read:

| Offset | Field |
|--------|-------|
| +0x0C | flow[240], signed, 0.5 L/min |
| +0xFC | pressure[240], 0.1 cmH2O (0 = not drawn yet) |
| +0x1EC | head (column written last), drawn |
| +0x1EE | flow_scale (L/min, half strip), pressure_low (0.1 cmH2O), pressure_span (cmH2O) |
| +0x1F1 | running, rescaled, tall, p0, swept |
| +0x1F8 | start (therapy timer), top, bottom (strip in screen pixels) |

One column per 50 ms, so 240 columns are 12 s; head moved about 60 columns in 3 s as expected. Sample:
flow 34 L/min in, -33 out; pressure 4.9..7.7 cmH2O; scale 60 L/min, low 4.8 cmH2O, span 4.

**Climate chart** (`climate_state_t`, 788 bytes, node 0x68037698 this boot):

| Offset | Field |
|--------|-------|
| +0x20 | column (counts on after the chart is full) |
| +0x24 | top, bottom, width (minutes), columns_per_tick |
| +0x2C | active |
| +0x30 | generation, drawn, alive, alive_seen |
| +0x40 | reset, tube_set (half degC), rh_set (%), min_tube (degC) |
| +0x44 | data[3][240]: plate, tube (half degC), RH (%) |

Sample: column 77 of 240 at 90 minutes width, last plate 57.0 degC, tube 29.5 degC, RH 88 %; tube setting
30, target RH 110.

The texts, both graph buffers and a few values are about 1.5 KB: one read a few times a second is enough.
The node addresses change between builds and boots: find them each Connect by walking the list.

## 4. Built: the therapy view (therapy.py, drawn in mock.py)

- Every 500 ms screen poll, when no menu or message is up and the run mode is therapy: the visible therapy
  page, its rows (window rectangle, texts of the mode row at +0x90 / +0xA5 and of the pressure numbers
  object at +0x10 / +0x15, pressure bar position at +0x08 of the bar object), the Header setting (var
  0x23C), tube and plate temperature, and both graph buffers. About 25 small reads, 10-20 ms.
- The pressure bar is drawn with its position as pixels from the row's left edge: not checked against
  the device.
- Graph screen (choice 6): the tall trace or the climate chart from 74 to 278, as graph.c; the
  Bar+Graph and other +Graph screens: the trace at the strip the firmware last drew it in.
