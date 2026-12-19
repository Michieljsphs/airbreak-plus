# GUI object registry notes (AirSense 10, SX567 0401)

Read-only exploration over SWD (no halt, no writes) for a reconstructed
live screen. Addresses are for 0401 firmware.

## Registry

`gui_window_registry` at `0x6800B9C4`:

| Offset | Field |
|--------|-------|
| +0x00 | methods (`0x080FC124`) |
| +0x08 | capacity (1024) |
| +0x0C | count (288 in standby) |
| +0x10 | entries: pointer to `capacity` entry pointers |

An entry is `{methods, deleted (byte), key, hash, object}`; key is the
emWin window handle. Object word 0 is its vtable, word 1 its window handle.
The whole menu tree exists in advance; objects stay at fixed heap
addresses (`0x6800B7D4` to about `0x68037420`). Reading only the objects
(about 21 KB in 18 spans) takes about 0.3 s; in idle only 1 word changes.

## Findings from one navigation run

Home screen, knob turns, then My Options > Ramp Time edited (5 -> 10 -> 5 min)
and confirmed.

| vtable | Role | Field |
|--------|------|-------|
| `0x080F5900` | home screen tab bar | +0x14: selected tab index (0, 1, ...) |
| `0x080F40EC` | home screen tab (one per tab) | +0x08 low byte: 1 = highlighted |
| `0x080F5940` | menu list (e.g. My Options) | +0x08: item count; +0x14 and +0x28 went 0 -> 1 when the list opened |
| `0x080F4094` | list/page model | +0x08 low byte 1 -> 0 when the list opened; +0x7C and +0x8C: value being edited |
| `0x080F3788` | numeric setting row (Ramp Time) | +0x08 low byte: 0 normal, 1 selected, 2 editing; +0x0C: value |
| `0x080F6810` | value text of the row | +0x0C: value as ASCII ("5", "10"); +0x48: unit ("min") |
| `0x080F3F2C` | row container | +0x1C set when editing started |
| `0x080F3714` | `gui_enum_row_methods` (enum rows) | not exercised yet |

## Open questions (next runs)

- Which list field is the selected row index: turn the knob several
  detents inside My Options and watch the rows' +0x08 state bytes.
- Row labels: find the string ID in the row objects (word +0x08 bits 8..31
  differ per row) and the language string table in flash.
- Enum rows and their editor (`struct gui_enum_editor` in patches/gui_objects.h).
- Other screens: Reports, the therapy screen, sleep report.
