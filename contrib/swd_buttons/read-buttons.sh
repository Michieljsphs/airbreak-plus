#!/bin/bash
# Read-only button/knob reader over SWD. Run from the repo root in WSL.
cd "$(dirname "$0")/../.."
lsusb | grep -qiE 'ST-?Link' || ./usbattach.sh 'ST-?Link' || exit 1
exec openocd -f interface/stlink.cfg -c "transport select hla_swd" -f target/stm32f4x.cfg \
    -c "adapter speed 1800" -c "reset_config none" ${DURATION_MS:+-c "set DURATION_MS $DURATION_MS"} -f contrib/swd_buttons/read-buttons.tcl
