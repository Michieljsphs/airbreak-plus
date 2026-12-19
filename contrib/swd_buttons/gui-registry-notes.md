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

## Run 2 (rows and enum, log: explore/run2-rows-enum.log) - tentative

Only the first ~14 s of the 150 s run showed changes (no list-open or home-tab
changes, so the Options list was probably already open or the steps were done
quickly). Timing against the steps was not noted, so the mapping is a guess.

- The selected row is the one whose +0x08 low byte is 1 (numeric rows
  `0x080F3788` and enum rows `0x080F3714` alike); moving the knob clears the
  old row and sets the new one within one 0.3 s poll.
- Window keys are creation order, not display order: selection went
  0xE -> 0xF -> 0x13 -> 0x1D (forward), then 0x13 -> 0xF (back).
  Display order of the rows must come from the list object, not the keys.
- Enum row 0x1F got +0x14 = `0x68037A38` at t=10.0 s and 0 again at 14.3 s:
  looks like a pointer to the open enum editor (editor open -> closed).
  `0x68037A38` is not among the 288 registered objects, so it is a separate
  allocation; next step is to dump it against `struct gui_enum_editor`.
- Still open: row label string IDs, list selected index, Reports/therapy screens.

## Run 3: open enum editor (log: explore/run3-enum-editor.log, tool: explore/enum_editor.py)

Enum row 0x1F (obj `0x68031DC8`) with its editor open (editor at `0x68037A38`).
The dump matches `struct gui_enum_editor` in patches/gui_objects.h:

| Offset | Field | Seen |
|--------|-------|------|
| +0x00 | methods | `0x080F3F88` |
| +0x04 | window | `0x123` |
| +0x08 | input_methods | `0x080F3FCC` |
| +0x0C | model | `0x68037AD8` (same as the items' +0x0C) |
| +0x10 | header | `0x68037AB0` |
| +0x14 | owner | `0x68031DC8` = the enum row (confirmed) |
| +0x18 | items | `0x68037B90` (array of 4 item pointers) |
| +0x1C | **selected** | 1 -> 2 -> 1 with one detent out and back (confirmed) |
| +0x20 | cancel_index | 3 (the 4th item, vtable `0x080F4094`) |
| +0x24 | scroll | 0 |
| +0x28 | visible_count | 3 |

- Enum row: +0x08 state byte 2 while the editor is open (as for numeric
  rows), var_id = 0x0213 (bytes 2..3 of +0x08), +0x0C current value (1),
  +0x14 editor pointer (0 when closed).
- Option items (vtable `0x080F4354`): +0x08 low byte 1 = highlighted (the one
  at `selected`), +0x0C model, +0x10 option index (0, 1, 2). Item +0x14 is
  `0x68031D01` for index 1: probably a pointer (low bit set) to a label object
  near `0x68031D00`; not followed yet.
- The editor and its items only exist while it is open; find it through
  enum rows' +0x14 (as `enum_editor.py` does).
- Open: the label text (item +0x14 target), which setting var_id 0x0213 is.

Follow-up on run 3 (read-only, during therapy):

- var_id 0x0213 = `VAR_ID_MSK` (Mask) in patches/s10_vars_0401.h. Enum rows
  carry the variable ID used by the menu tables.
- Item +0x14 = `0x68031D01` is not a label object: `0x68031D00` holds
  `68031C44 0000001B 080FC114 ...`, no vtable at word 0, so it is the middle of
  another object (a list/page object ending near there) and the low bit is a
  tag. Item index 0 has `7F7F7F00` there, so the field is probably not a
  label pointer at all. Labels are still unknown; next try: dump the model
  (`0x68037AD8`) and header (`0x68037AB0`) while the editor is open (needs
  standby), and look for small string IDs in the items' +0x18..+0x1C.

## Run 4: model, header and items of the open Mask editor (explore/run4-enum-model.log)

Second dump of the same editor (also at `0x68037A38`; layout repeatable).
Result: **no label or string ID found.**

- Option items (vtable `0x080F4354`, window handles 0x124..0x126): +0x08
  highlight byte, +0x0C model `0x68037AD8`, +0x10 index. Beyond +0x14 the
  words are mostly other embedded objects (vtable `0x080FC114`, sizes 0x1B,
  0x20, 0x23) and pixel-like bytes (`82828282`, `7A7E8482`, ...), i.e.
  probably a drawing buffer or bitmap, not text.
- Model `0x68037AD8` (vtable `0x080F567C`) and header `0x68037AB0`
  (vtable `0x080F67DC`, window 0x128) hold no small string-ID words either;
  model +0x16 changes between polls (0x...0106 -> 0x...0206), probably the
  highlighted item.
- Conclusion: the option text is not stored as an ID in these objects. Better
  routes for labels: (1) static: disassemble the item constructor
  (`0x080F4354` methods) to see where the text comes from; (2) use the menu
  tables/enum value string IDs from the firmware by var_id (docs/custom_settings.md)
  instead of reading them live.

## Labels (solved offline)

Row labels need no live string lookup. Every row (numeric and enum) keeps its
variable ID in bytes 2..3 of the word at +0x08 (state byte is byte 0), and the
firmware's variable descriptors give the name and enum option labels:

- `make_labels.py [firmware.bin] [labels.json]` runs `python/as10_descriptors.py`
  over all 694 variables and writes `labels.json`: var_id -> tag, name,
  options (label + `allowed`; not-allowed options such as Pediatric mask are
  hidden by the editor, which is why Mask showed 3 items + cancel).
- Check against run 2: rows 0xE/0xF/0x13/0x1D/0x1E are var 0x01EF Ramp Time,
  0x0223 Climate Ctrl, 0x005A Tube Temp., 0x0222 Leak Alert, 0x0243 SmartStart.
  Enum current value (row +0x0C) indexes the option list: Mask value 1 = Full Face.
- labels.json is for firmware SX567-0401 (stm32.bin in the repo root); regenerate
  for another image.

Remaining for the live view: the display order of rows within a list (list
object, vtable `0x080F5940`), and numeric value formatting (row +0x0C raw value
vs. scaling/unit from the descriptor, unit text is in the value text object).

## Run 5: row order inside a list (explore/lists.py, log: explore/run5-lists.log)

Static dump of all 8 menu list objects (vtable `0x080F5940`), no navigation needed.
**A list holds its children in display order as an array of object pointers
starting at list+0x48** (word +0x40 is the list's own address, +0x44 a size/flag
word, not a count). The array continues until the first word that is not a
registered object (a back reference to the first child appears at +0xB8 in
My Options). Child types: first child vtable `0x080F4094` = the page/model
object (heading); then rows: `0x080F3788` numeric, `0x080F3714` enum,
others (`0x080F3A90`, `0x080F3B58`, `0x080F41F4`, `0x080F2BB8`, ...) not
decoded yet.

My Options (list obj 0x9 @ `0x680315E8`), display order with var IDs:
Ramp Time (0x1EF), Climate Ctrl (0x223), Tube Temp. (0x5A), Tube Temp.
(0x5B), Humidity Level (0x59), Pressure Relief (0x233), Leak Alert (0x222),
SmartStart (0x243), Mask (0x213), Tube (0x214), two rows without var
(`0x080F3A90`, `0x080F3B58`), Airplane Mode (0x22F), a page/model object and
another `0x080F3A90` row. A second list (obj 0x26) has the same rows:
duplicate menu pages, so the open page must be told apart by which list's
children are in state/visible use (not solved yet).

So the live text is: find the list whose first child (page model `0x080F4094`)
low byte at +0x08 reads 0 (open), walk its children, label each row by var_id
from labels.json, mark the one with state byte 1 as selected.

## Run 6: which list fields change when Options opens (explore/run6-lists-open.log)

Only the My Options list (obj 0x9 @ `0x680315E8`) changed; the other 7 lists
(including the duplicate obj 0x26) never changed, so obj 0x26 is not the page
you reach through Options. Three words changed, always together:

| Snapshot | list +0x14 | list +0x28 | list +0x98 low byte |
|----------|-----------|-----------|---------------------|
| t=0 (home, after earlier runs) | 9 | 6 | 0 |
| t=13.1 s | 0 | 0 | 1 |
| t=19.2 s | 1 | 1 | 0 |
| t=31.7 s | 0 | 0 | 1 |

Reading (a guess, step times were not noted): +0x14 is the selected child
index, remembered from the last visit (9 = Mask when the header counts as
child 0, matching the Mask editor from runs 3-4), reset to 0 when the list
opens and 1 after one detent. +0x28 follows it (6 at t=0, so probably a
scroll/top row, not an exact copy). +0x98 low byte 1 right after opening and 0
after a knob move: probably a "just opened / not yet moved" flag. Closing to
Home did not change anything visible in the list, so "is Options open" is
better taken from the home tab bar / page model than from the list itself.

## Run 7: which page is open (explore/pages.py, log: explore/run7-pages.log)

- The page model object (first child of a list, vtable `0x080F4094`) has its
  +0x08 low byte 0 while the page is open and 1 when closed: My Options
  (list key 0x9) went 0 -> 1 when leaving Options, the therapy list (key 0x68)
  flipped to 1 and back to 0 when it was left and re-entered. At the home
  screen the therapy list (key 0x68) already reads open, so it is the base
  page; several lists can be open at once (stack).
- Home tab bar `0x62` +0x14 follows the home tab (0, 1, 2, 1 in the run).
- The page title string is **not** stored in the page, model or row-header
  objects (row headers `0x080F67DC` carry the row's own label string ID in
  +0x08, e.g. 0x27 Ramp Time). `screen.py` therefore lists open pages with a
  small title table (only 0x9 = My Options known) and otherwise
  "Page 0x.. (first row name, ...)". Further titles can be added to `TITLES`
  once matched to a page by hand (step times were not noted in this run).

## Run 8 and correction of runs 6/7: the "open flag" is the back button's highlight

(explore/top.py, log: explore/run8-top.log)

- The page model object (first child of a list, vtable `0x080F4094`) is the
  page's **back button** (the "< Home" row on screen). Its +0x08 low byte is
  1 while the back button is highlighted and 0 otherwise. It is **not** an
  open/closed flag: the earlier conclusion in runs 6 and 7 was wrong. A page
  that was never opened reads 1 (index 0), a page you left reads 0 or 1 with
  a stale index.
- List +0x14 = selected index: 0 back button, 1 the heading row (unnamed
  `0x080F41F4` row, e.g. "Therapy"; its own state byte never changes), 2.. the
  rows. Verified in the Clinical menu (key 0x68): Mode = 2, header = 1, back = 0.
- Row state bytes are 0 on every row unless a row is highlighted, so while
  only the back button or heading is highlighted no object tells an open page
  from a closed one. `screen.py` keeps the page that last had a highlighted
  row as current. Staleness: after pressing Back it stays current until another
  page gets a highlighted row. Looking for the emWin window status (visible
  flag) failed: no WM object found by scanning for the parent/sibling handles.

## Run 9: window records give visibility, position and the open page (emulator)

Found by running the dump of the device's own flash in the Renode emulator (AS10-emulator) and
comparing RAM dumps with screenshots (explore/emu_probe.sh, emu_check.py), starting from
`gui_base_is_visible` in the patches. This replaces the guesses in runs 6-8.

- **Window record:** `table = *(0x6800B0F8)`; record = `*(table + 8 * handle + 4) + 8`. Fields:
  +0x00 rectangle (4 x s16: x0, y0, x1, y1 in screen coordinates, scrolling included), +0x18 parent,
  +0x1C first child, +0x20 next sibling, +0x24 status. **Status bit 1 (0x2) = visible.** The records of
  the boot-time windows are 0x34 apart (handle 3 at 0x680012E0).
- **Open page:** the list (or tab bar) whose own visible bit is set. Back clears it at once.
- **Rows per mode:** rows that do not apply (Height, Target Pt Rate, ... in VAuto) have the bit clear.
- `0x6800BC34` = handle of the focused window (the open list or tab bar).
- **List:** +0x0C = number of children (88 in the Clinical menu), +0x14 = index of the child the knob is
  on, hidden ones counted. Headings and report rows keep state 0 and only get the orange strip at the left.
- **Text IDs:** rows without a variable hold a *string ID* where others hold the var_id: headings
  (`0x080F41F4`) and buttons (`0x080F4094`: Home, About, LCD, Exit Clinical Menu). Links (`0x080F3A90`) have
  it in the high half of +0x10, home tiles (`0x080F40EC`) in the low half of +0x18, the tall report rows in
  the high half of +0x10 and in +0x14. `make_labels.py` exports the strings.
- Row +0x10 bit 0: the unit is shown after the value.
- **Ramp Time, Tube Temp., Humidity Level** (`0x080F3788`, `0x080F2B1C`): the row's own number goes stale.
  Model at row +0x18: +0x14 descriptor of the Off/On/Auto variable, +0x19 its value, +0x4C the number,
  +0x58/+0x5C both while being edited.
- Other numbers are edited in the row itself; the number being edited is at +0x18.
- Date is days since 1970, time is 0xHHMMSS.

## Run 10: variable tables and editing (emulator, reads confirmed on the device)

- Number variables: `0x20009688 + 8 * (var_id - 0x1E)` = {flags, value}. Option variables:
  `0x200104A0 + 4 * (var_id - 0x20D)` = {flags u16, value u8}. Flag 2 (VIS) equals the visible bit of the menu
  row, also while the menu is closed.
- Var 0x20F = run mode: 1 standby, 4 therapy, 5 mask fit.
- Home while editing leaves the editor and the page without saving (numbers and option lists).
- Rows with an Off/On/Auto variable run Off, the numbers, Auto when turning clockwise.
- Variable flag 0x10 = no data yet (reports then show "--", Mask Seal the good smiley).
- The bytes at row +0x09 are leftovers from the heap; compare only the state byte and the var_id.

## Run 11: bitmaps (firmware image, checked against emulator screenshots)

- Record: u16 width, height, bytes per line, bits per pixel; u32 data, palette, methods. Methods 0 = plain 2 or
  4 bits per pixel; methods 0x080FC4AC with bits per pixel 0 = emWin RLE4: `{n, colour}` is a run, `{0, n}` is
  followed by n packed pixels, high half first.
- Palette: u32 count, has transparency, pointer to the colours 0x00BBGGRR; colour 0 is transparent if set.
- 12 of the 52 were found in the screenshots: no pixel differs once red and blue are swapped back. The names of
  the others (icons.py) are only what the picture looks like.

## Run 12: message boxes (firmware code, checked in the emulator)

- Message manager 0x6800BA20: +4 (0x6800BA24) the box that is up or 0, +8 byte 1 = on the display. The 13 boxes
  are listed at 0x6800B764. The pages below keep their visible bit.
- The texts as drawn, in the device's language: title 0x6800B7FC (33 bytes), text 0x6800B004 (193 bytes). They keep
  the last message after it is closed.
- Box vtables: 0x080F5408 one button (string ID at +0x1C), 0x080F5450 No/Yes (byte +0x20: 1 = No selected, the
  start value), 0x080F53C0 no button but a push closes it, 0x080F5378 can't be closed with the knob.
- Byte +8 of a box is its row in the table at 0x080D3800 {s16 var, s16 count, pointer}; each 16-byte entry is
  {value, s16 text ID, s16 title ID, ...}. The box is up while its variable has one of those values: 0x2A8 = 1 no SD
  card, 5 Warming, 6 Ready, 7 Cooling; 0x290 = leak and oximeter warnings; 0x2A3 = heater faults; 0x288 = questions.
- Home and knob turns do nothing while a box with OK is up. An editor that is open when a box comes up is closed
  without saving.
- Emulator: writing the variable is not enough. Calls of the firmware's setter 0x08066E7E(var, value) were redirected
  to raise a message, and the value had to be held.
