gdb_port disabled
telnet_port disabled
tcl_port 6667
stm32f4x.cpu configure -event examine-end {}
stm32f4x.cpu configure -event gdb-attach {}
init
echo "RO-READY"
