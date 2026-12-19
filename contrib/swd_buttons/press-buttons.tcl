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
# 1 if the pin is an output, so held by this script (the firmware uses them all as inputs)
proc ours {port pin} { return [expr {(([rd $port] >> (2*$pin)) & 3) == 1}] }
# EXTI lines 2 and 11 carry the knob interrupts. Single mask bits through the bit-band alias, so a
# change by the firmware in between can't be undone.
set EXTI 0x40013C00
proc knob_irq {on} {
    foreach line {2 11} { mww [expr {0x42000000 + 0x13C00 * 32 + 4 * $line}] $on }
}
# Let go of the knob lines. Both going from low to high would count as one more detent, so the
# firmware doesn't get to see it: mask the two lines, release, drop the pending edges, unmask.
proc knob_release {} {
    global GPIOB GPIOF EXTI
    if {![ours $GPIOB 2] && ![ours $GPIOF 11]} { return }
    set failed [catch {
        knob_irq 0
        release $GPIOB 2; release $GPIOF 11
        sleep 1
        mww [expr {$EXTI + 0x14}] 0x804
    } msg]
    knob_irq 1
    if {$failed} { error $msg }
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
# With the knob resting at A=0 B=0 the lines can't be moved: the knob itself holds them low. Then
# the firmware's own knob interrupt is started by software instead. Its handler counts a detent
# when both lines are equal and the last edge was on the other line (byte +20: 1 = A, 2 = B), so
# that byte is set first. Addresses of SX567-0401, checked against the code before use.
proc knob_low {dir n} {
    global EXTI
    set knob 0x200174E4
    if {[rd 0x08086E00] != 0x0004B538 || [rd 0x08086E18] != 0x28027D20
        || [rd $knob] != 0x080F82DC || ([rd $EXTI] & 0x804) != 0x804} {
        error "knob rests at A=0 B=0, turn it one detent by hand"
    }
    if {$dir eq "cw"} { set other 2; set line 0x4 } else { set other 1; set line 0x800 }
    for {set i 0} {$i < $n} {incr i} {
        mwb [expr {$knob + 20}] $other
        mww [expr {$EXTI + 0x10}] $line
        sleep 55
    }
    return ok
}
# Turn n detents, then let go, so that the knob on the device works again.
proc knob {dir {n 1}} {
    global GPIOB GPIOF
    knob_release
    set a [idr $GPIOB 2]; set b [idr $GPIOF 11]
    if {!$a && !$b} { return [knob_low $dir $n] }
    set failed [catch { for {set i 0} {$i < $n} {incr i} { knob_step $dir } } msg]
    knob_release
    if {$failed} { error $msg }
    return ok
}
proc release_all {} {
    global GPIOG EXTI
    release $GPIOG 7; release $GPIOG 8; release $GPIOG 11
    knob_release
    # if the link broke in the middle of knob_release: the firmware wants both edges of both lines
    set want 0x804
    if {([rd [expr {$EXTI + 8}]] & [rd [expr {$EXTI + 12}]] & $want) == $want
        && ([rd $EXTI] & $want) != $want} { knob_irq 1 }
    return released
}
proc state {} {
    global GPIOB GPIOF GPIOG
    return "home=[idr $GPIOG 7] power=[idr $GPIOG 8] push=[idr $GPIOG 11] A=[idr $GPIOB 2] B=[idr $GPIOF 11]"
}
echo "ready: home | push | power | combo {home push} MS | knob cw|ccw N | state | release_all"
