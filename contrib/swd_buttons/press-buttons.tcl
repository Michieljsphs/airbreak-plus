# Presses front-panel buttons by pulling the pin LOW (open-drain), like the real
# switch does. Never drives a pin high. CPU keeps running (no halt/reset).
# Pins: PG7 Home, PG8 Power, PG11 knob push, PB2 knob A, PF11 knob B.
init
set GPIOB 0x40020400
set GPIOF 0x40021400
set GPIOG 0x40021800
proc rd {a} { return [lindex [read_memory $a 32 1] 0] }
proc idr {port pin} { return [expr {([rd [expr {$port + 0x10}]] >> $pin) & 1}] }
proc release {port pin} {
    set m [rd $port]
    mww $port [expr {$m & ~(3 << (2*$pin))}]
}
proc pull {port pin} {
    set o [rd [expr {$port + 0x04}]]
    mww [expr {$port + 0x04}] [expr {$o | (1 << $pin)}]
    mww [expr {$port + 0x18}] [expr {1 << ($pin + 16)}]
    set m [rd $port]
    mww $port [expr {($m & ~(3 << (2*$pin))) | (1 << (2*$pin))}]
}
proc tap {port pin ms} {
    if {![idr $port $pin]} { error "pin already low, refusing" }
    pull $port $pin
    sleep $ms
    release $port $pin
    return "ok"
}
proc home  {{ms 200}} { global GPIOG; tap $GPIOG 7 $ms }
proc push  {{ms 150}} { global GPIOG; tap $GPIOG 11 $ms }
proc power {{ms 160}} { global GPIOG; tap $GPIOG 8 $ms }
# Press several buttons at once (or one), hold for ms, release together.
# names: any of home power push
proc pinof {name} {
    global GPIOG
    switch $name {
        home  { return [list $GPIOG 7] }
        power { return [list $GPIOG 8] }
        push  { return [list $GPIOG 11] }
        default { error "unknown button $name" }
    }
}
proc combo {names {ms 200}} {
    set pins {}
    foreach n $names {
        set p [pinof $n]
        if {![idr [lindex $p 0] [lindex $p 1]]} { error "$n already low, refusing" }
        lappend pins $p
    }
    foreach p $pins { pull [lindex $p 0] [lindex $p 1] }
    sleep $ms
    foreach p $pins { release [lindex $p 0] [lindex $p 1] }
    return "ok"
}
proc knob_step {dir {gap 15} {settle 40}} {
    global GPIOB GPIOF
    set a [idr $GPIOB 2]; set b [idr $GPIOF 11]
    if {$a != $b} { error "knob lines not at rest (A=$a B=$b)" }
    if {$dir eq "cw"} { set first b } else { set first a }
    set go [expr {$a ? "pull" : "release"}]
    if {$first eq "b"} {
        $go $GPIOF 11; sleep $gap; $go $GPIOB 2
    } else {
        $go $GPIOB 2; sleep $gap; $go $GPIOF 11
    }
    sleep $settle
    return "ok A=[idr $GPIOB 2] B=[idr $GPIOF 11]"
}
proc knob {dir {n 1}} { for {set i 0} {$i < $n} {incr i} { knob_step $dir }; return ok }
proc release_all {} {
    global GPIOB GPIOF GPIOG
    release $GPIOG 7; release $GPIOG 8; release $GPIOG 11
    release $GPIOB 2; release $GPIOF 11
    return released
}
proc state {} {
    global GPIOB GPIOF GPIOG
    return "home=[idr $GPIOG 7] power=[idr $GPIOG 8] push=[idr $GPIOG 11] A=[idr $GPIOB 2] B=[idr $GPIOF 11]"
}
echo "ready: home | push | power | combo {home push} MS | knob cw|ccw N | state | release_all"
