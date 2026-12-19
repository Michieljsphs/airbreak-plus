#!/bin/bash
# Screenshots plus RAM dumps from the Renode emulator (repo AS10-emulator), run in WSL:
#   emu_probe.sh EMULATOR_DIR IMAGE.bin OUT_DIR SECONDS "T=action[,action]" ...
# Every "T=shot:NAME" also writes NAME.ram (0x68000000, 512 KiB) and NAME.sram (0x20000000, 128 KiB). Check them with emu_check.py.
# Use a scratch copy of the emulator: the panel actions change its settings EEPROM.
# Example (clinical menu): "10.5=knob" "11.5=home+knob" "21.5=knob" "23=shot:s0"
set -e
EMU=$1; IMG=$(readlink -f "$2"); mkdir -p "$3"; OUT=$(readlink -f "$3"); S=$4; shift 4
cd "$EMU"; mkdir -p log; ROOT=$(pwd)
A=(); N=()
for p in "$@"; do
    A+=(--panel "$p")
    n=$(echo "$p" | sed -n 's/.*shot:\([A-Za-z0-9_-]*\).*/\1/p')
    if [ -n "$n" ]; then
        N+=("$n")
        A+=(--at "${p%%=*}=python \"import System; System.IO.File.WriteAllBytes('$ROOT/log/$n.ram', monitor.Machine.SystemBus.ReadBytes(0x68000000, 0x80000)); System.IO.File.WriteAllBytes('$ROOT/log/$n.sram', monitor.Machine.SystemBus.ReadBytes(0x20000000, 0x20000))\"")
    fi
done
./run.sh "$IMG" --batch "$S" "${A[@]}"
for n in "${N[@]}"; do cp "log/$n.png" "log/$n.ram" "log/$n.sram" "$OUT/"; done
