# Read-only SWD poller for AirSense 10 buttons/knob. Never halts, resets or writes.
# Usage: openocd ... -f read-buttons.tcl   (optional: -c "set DURATION_MS 60000" before it)
gdb_port disabled
telnet_port disabled
tcl_port disabled
# stm32f4x.cfg writes DBGMCU on examine-end; disable that so we stay strictly read-only.
stm32f4x.cpu configure -event examine-end {}
stm32f4x.cpu configure -event gdb-attach {}

if {![info exists DURATION_MS]} { set DURATION_MS 75000 }

init

proc rd {addr} { return [lindex [read_memory $addr 32 1] 0] }

proc sample {} {
    set b [rd 0x40020410]
    set f [rd 0x40021410]
    set g [rd 0x40021810]
    return [list [expr {($b>>2)&1}] [expr {($f>>11)&1}] [expr {($g>>7)&1}] [expr {($g>>8)&1}] [expr {($g>>11)&1}]]
}

set names {knobA_PB2 knobB_PF11 home_PG7 power_PG8 push_PG11}
set t0 [ms]
set prev [sample]
set line "[format %7.3f 0.0]s START"
foreach n $names v $prev { append line " $n=$v" }
echo $line
set changes 0
while {[expr {[ms] - $t0}] < $DURATION_MS} {
    set cur [sample]
    if {$cur ne $prev} {
        set t [expr {([ms] - $t0) / 1000.0}]
        set line "[format %7.3f $t]s"
        foreach n $names v $cur p $prev {
            if {$v ne $p} { append line " $n=$p->$v" } else { append line " $n=$v" }
        }
        echo $line
        incr changes
        set prev $cur
    }
    sleep 5
}
echo "DONE: $changes changes in [expr {([ms] - $t0)/1000.0}] s"
shutdown
