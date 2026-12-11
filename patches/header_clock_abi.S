.syntax unified
.thumb

.section .rodata.header_clock_abi, "a", %progbits
.align 2
.global header_clock_var_id
.type header_clock_var_id, %object
header_clock_var_id:
    .short 0xffff
.size header_clock_var_id, . - header_clock_var_id

/* Variable ID of the Warm-up Timer row, 0xffff without one: Home then shows
 * no timer icon.
 */
.global header_warmup_timer_var_id
.type header_warmup_timer_var_id, %object
header_warmup_timer_var_id:
    .short 0xffff
.size header_warmup_timer_var_id, . - header_warmup_timer_var_id
