#!/bin/bash
cd "$(dirname "$0")/../.."
[[ $(uname -r) == *microsoft-standard-WSL2* ]] && { lsusb | grep -qiE 'ST-?Link' || ./usbattach.sh 'ST-?Link'; }
exec openocd -f interface/stlink.cfg -c "transport select hla_swd" -f target/stm32f4x.cfg \
  -c "adapter speed 1800" -c "reset_config none" -c "gdb_port disabled" -c "telnet_port disabled" \
  -f contrib/swd_buttons/press-buttons.tcl
