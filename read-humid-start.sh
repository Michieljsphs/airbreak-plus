#!/bin/bash
# Show what Humid Start is doing on a running AirSense 10 (SX567 0401
# firmware) over SWD with the ST-Link. Reads RAM through OpenOCD without
# halting, so therapy keeps running. Never halt or reset the target: that
# stops the blower.
#
# Usage: ./read-humid-start.sh [-w SECONDS] [-o FILE.csv] [-c COUPLING]
#                              [-m MIN_TUBE] [-r] [run-ocd.sh options]
#   -w SECONDS   repeat every SECONDS until Ctrl+C (-w 1 for every second;
#                one reading takes most of a second, so it cannot go faster)
#   -o FILE.csv  also append one line per reading to FILE.csv (with -w)
#   -c COUPLING  plate coupling the build uses (default 0.27)
#   -m MIN_TUBE  Min Tube the build was patched with (default 16)
#   -r           search RAM for the Humid Start state again
# Other options, such as -s SERIAL, are passed to run-ocd.sh.
#
# The Humid Start state lives in a block the payload allocates at the first
# therapy after power-up. The script finds it through the climate controller's
# inputs vtable pointer, remembers the address in tmp/, and looks again when
# the magic word is no longer there (after a reboot, for example).
# The cap and the commanded tube setpoint are recomputed here from the same
# inputs and formulas as the payload, with the device's own k0/k1.

# name  address  scale  unit  description (stock variable table 4, 0401)
# Scale 0 means the word is a float (read as is, not divided).
# TIA/TIB: climate object 0x20013F38 (inputs vptr at +0x28 = 0x20013F60) + 0x4c / +0x38,
# the PI controllers (class vtable 0x080F8710, kp +4, ki +8, integral +0x10).
# BFF is the flow the climate sensors object returns at vtable +0x24 (the
# getter 0x080D2BF0 reads table index 0x4E, var 0x6C), which cooldown_tube
# checks; AFL is a therapy average and reads 0 in standby and the rest.
VARIABLES='
HTS 0x2000986C 10 degC tube temperature setting
HTT 0x200098CC 10 degC tube temperature, measured
HTM 0x200098D4 10 degC tube temperature, median
TPA 0x200098A4 1 % tube heater power applied
TPM 0x200098B4 1 % tube heater PWM median
HPT 0x200098BC 10 degC plate temperature
PPA 0x2000989C 1 % plate heater power applied
HPM 0x200098E4 1 % plate heater PWM median
AFL 0x2000987C 100 L/min average blower flow (therapy only, 0 otherwise)
BFF 0x200098FC 8.333333 L/min blower flow, filtered (live, also in rest; raw/500 L/s)
HAT 0x20009DDC 10 degC ambient temperature (sensor in the case)
HAH 0x20009DD4 10 % ambient relative humidity
RCH 0x20009A6C 1 % Target RH setting (custom row)
TIB 0x20013F80 0 - PI integral of the +0x38 controller (float, the sum of error; scale 0 = float)
TIA 0x20013F94 0 - PI integral of the +0x4c controller, the tube power (float, the sum of error)
'
MAGIC=50555754
STATE_FILE=tmp/humid-start-state.addr

interval=
csv=
coupling=0.27
min_tube=16
rescan=
passthrough=()
usage="Usage: $0 [-w SECONDS] [-o FILE.csv] [-c COUPLING] [-m MIN_TUBE] [-r] [run-ocd.sh options]"
while (( $# > 0 )); do
    case "$1" in
        -w|-o|-c|-m)
            (( $# >= 2 )) || { echo "$usage" >&2; exit 2; }
            case "$1" in
                -w) interval=$2 ;;
                -o) csv=$2 ;;
                -c) coupling=$2 ;;
                -m) min_tube=$2 ;;
            esac
            shift 2
            ;;
        -r) rescan=1; shift ;;
        -h) echo "$usage"; exit 0 ;;
        *) passthrough+=("$1"); shift ;;
    esac
done

cd "$(dirname "$0")" || exit
mkdir -p tmp

ocd() {
    ./run-ocd.sh "${passthrough[@]}" "$@" -c shutdown 2>&1
}

# Prints the state block's address, or nothing when there is none yet.
# 0401: the climate controller is a static object at 0x20013F38 (wrapper
# 0x20013F20 + 0x18); its inputs interface sits at +0x28. Humid Start
# replaces that interface's vtable pointer with its state block.
INPUTS_VPTR=0x20013F60
STOCK_VTABLE=080f43ac

find_state() {
    local output addr
    output=$(ocd -c "mdw $INPUTS_VPTR") || { echo "$output" >&2; return 1; }
    addr=$(awk 'tolower($1) == "0x20013f60:" { print tolower($2) }' <<< "$output")
    [[ -z "$addr" || "$addr" == "$STOCK_VTABLE" ]] && addr= || addr=0x$addr
    [[ -n "$addr" ]] && echo "$addr" > "$STATE_FILE"
    echo "$addr"
}

state=
[[ -z "$rescan" && -f "$STATE_FILE" ]] && state=$(<"$STATE_FILE")

read_once() {
    local commands=() name address rest output
    while read -r name address rest; do
        [[ -n "$name" ]] && commands+=(-c "mdw $address")
    done <<< "$VARIABLES"
    # magic, seen[3], sample[3], minutes, done, capping, capped, setpoints, peak, k0, k1, boost
    [[ -n "$state" ]] && commands+=(-c "mdw $(printf '0x%08X' $((state + 0x48))) 16")
    output=$(ocd "${commands[@]}") || { echo "$output" >&2; return 1; }
    if [[ -n "$state" ]] && ! grep -qi "^$(printf '0x%08x' $((state + 0x48))): $MAGIC" <<< "$output"; then
        state=
    fi
    if [[ -z "$state" ]]; then
        state=$(find_state) || return 1
        if [[ -n "$state" ]]; then
            read_once
            return
        fi
    fi
    awk -v vars="$VARIABLES" -v state="$state" -v coupling="$coupling" \
        -v min_tube="$min_tube" -v csv="$csv" -v now="$(date +%T)" '
        function hex(s,   i, n) {
            n = 0; s = tolower(s)
            for (i = 1; i <= length(s); i++)
                n = n * 16 + index("0123456789abcdef", substr(s, i, 1)) - 1
            return n
        }
        function s32(n) { return n >= 2147483648 ? n - 4294967296 : n }
        function f32(n,   sign, e, m) {
            sign = n >= 2147483648 ? -1 : 1
            e = int(n / 8388608) % 256; m = n % 8388608
            if (e == 0) return 0
            return sign * (1 + m / 8388608) * 2 ^ (e - 127)
        }
        function ahsat(t) { return 4.61 + t * (0.436 + t * (0.00122 + t * 0.000427)) }
        BEGIN {
            count = split(vars, lines, "\n")
            for (i = 1; i <= count; i++) {
                n = split(lines[i], f, " ")
                if (n < 5) continue
                key = tolower(f[2])
                name[key] = f[1]; scale[key] = f[3]; unit[key] = f[4]
                desc = ""
                for (j = 5; j <= n; j++) desc = desc (j > 5 ? " " : "") f[j]
                text[key] = desc; order[++total] = key
            }
            if (state != "") st = hex(substr(state, 3)) + 72
        }
        /^0x[0-9a-fA-F]+: [0-9a-fA-F]+/ {
            addr = hex(substr($1, 3, length($1) - 3))
            for (i = 2; i <= NF; i++) word[addr + 4 * (i - 2)] = hex($i)
        }
        END {
            printf "%-4s %10s  %-5s %s\n", "Var", "Value", "Unit", "Meaning"
            for (i = 1; i <= total; i++) {
                key = order[i]; a = hex(substr(key, 3))
                if (!(a in word)) { printf "%-4s %10s\n", name[key], "(no data)"; continue }
                v[name[key]] = (scale[key] == 0 ? f32(word[a]) : s32(word[a]) / scale[key])
                printf "%-4s %10.3f  %-5s %s\n", name[key], v[name[key]], unit[key], text[key]
            }
            k0 = 0; k1 = 0; peak = 0; phase = "not active (stock vtable: Humid Start not in this build or not called yet)"
            if (st && (st in word)) {
                minutes = word[st + 28]; done = word[st + 32]
                capping = word[st + 36]; capped = word[st + 40]
                peak = f32(word[st + 48]); k0 = f32(word[st + 52]); k1 = f32(word[st + 56])
                if (!done && capping) phase = "warm-up: tube capped"
                else if (!done) phase = "warm-up: checking (not capped now)"
                else if (capping) phase = "hand-off: model aims at the tube setting"
                else phase = "ended: stock"
                printf "\nHumid Start state at %s\n", state
                printf "  phase      %s\n", phase
                printf "  minutes    %d of 60\n", minutes
                printf "  done %d  capping %d  capped %d\n", done, capping, capped
                printf "  setpoints  %.2f (tube setting + target RH)\n", f32(word[st + 44])
                printf "  k0 %.4f  k1 %.6f (device calibration)\n", k0, k1
                if (capping)
                    printf "  boost      model aims %.1f degC above the tube setting\n", f32(word[st + 60])
            } else {
                printf "\nHumid Start: %s\n", phase
            }
            amb = v["HAT"]; room = v["HAH"] / 100 * ahsat(amb)
            plate_bound = ahsat(amb + coupling * (v["HPT"] - amb)) - ahsat(amb)
            added = plate_bound; power = -1
            if (k1 > 0 && v["AFL"] >= 8) {
                power = (v["PPA"] / 100 - k0) / (k1 * v["AFL"])
                if (power < added) added = power
            }
            if (added < 0) added = 0
            ah = room + added; target = v["RCH"] / 100
            if (target <= 0 || target > 1) target = 0.85
            lo = min_tube > 16 ? min_tube : 16; hi = v["HTS"]
            for (i = 0; i < 16; i++) {
                mid = (lo + hi) / 2
                if (target * ahsat(mid) < ah) lo = mid; else hi = mid
            }
            cap = (lo + hi) / 2
            # The payload never lets the cap fall below the highest one it reached.
            if (phase == "warm-up: tube capped" && peak > cap) cap = (peak < v["HTS"] ? peak : v["HTS"])
            # Warm-up (warmup_temp): the tube temperature at which the air is
            # saturated (100 % RH, not Target RH), from the plate bound only,
            # 16 degC up to the setting.
            wah = room + (plate_bound > 0 ? plate_bound : 0); lo = 16; hi = v["HTS"]
            for (i = 0; i < 16; i++) {
                mid = (lo + hi) / 2
                if (ahsat(mid) < wah) lo = mid; else hi = mid
            }
            needed = (lo + hi) / 2
            printf "\nEstimate (coupling %.2f, as the payload computes it)\n", coupling
            printf "  plate bound  %6.1f g/m3\n", plate_bound
            if (power >= 0) printf "  power bound  %6.1f g/m3 (PPA)\n", power
            else printf "  power bound       - (needs the state for k0/k1, and flow >= 8 L/min)\n"
            printf "  mask air     %6.1f g/m3, RH at measured tube %.0f%% (target %.0f%%)\n", \
                ah, 100 * ah / ahsat(v["HTT"]), 100 * target
            printf "  warm-up tube %6.1f degC needed for 100 %% RH (plate bound)\n", needed
            printf "  cap          %6.1f degC%s\n", cap, (cap + 0.01 >= v["HTS"] ? " (at the setting: no cap)" : "")
            if (phase == "warm-up: tube capped")
                printf "  tube setpoint %5.1f degC (the cap)\n", cap
            if (csv != "") {
                hdr = (getline line < csv) <= 0
                close(csv)
                if (hdr)
                    print "time,HTS,HTT,TPA,HPT,PPA,HPM,AFL,HAT,HAH,RCH,phase,minutes,cap,setpoint,rh_est,flow,needed_tube,TIA,TIB" > csv
                printf "%s,%.1f,%.1f,%d,%.1f,%d,%d,%.2f,%.1f,%.1f,%d,%s,%d,%.2f,%.2f,%.1f,%.1f,%.1f,%.4f,%.4f\n", now, \
                    v["HTS"], v["HTT"], v["TPA"], v["HPT"], v["PPA"], v["HPM"], v["AFL"], v["HAT"], \
                    v["HAH"], v["RCH"], phase, minutes, cap, (phase == "warm-up: tube capped" ? cap : v["HTS"]), \
                    100 * ah / ahsat(v["HTT"]), v["BFF"], needed, v["TIA"], v["TIB"] >> csv
            }
        }
    ' <<< "$output"
}

if [[ -z "$interval" ]]; then
    read_once
else
    # Each pass reads first and then redraws the whole screen at once, so the
    # time and the values appear together. One OpenOCD run takes most of a
    # second, so the pause is only what is left of the interval.
    while true; do
        start=$(date +%s.%N)
        screen=$(read_once 2>&1)
        printf '\033[H\033[2J%s\n%s\n' "$(date +%T)" "$screen"
        rest=$(awk -v s="$start" -v n="$(date +%s.%N)" -v i="$interval" \
            'BEGIN { r = i - (n - s); print (r > 0 ? r : 0) }')
        sleep "$rest"
    done
fi
