.syntax unified
.thumb

.section .rodata.warmup_temp_abi, "a", %progbits
.align 1

/* Variable ID of the Warm-up Timer row, 0xffff without a timer. */
.global warmup_timer_var_id
.type warmup_timer_var_id, %object
warmup_timer_var_id:
    .short 0xffff
.size warmup_timer_var_id, . - warmup_timer_var_id

/* Variable ID of the hidden saved slot that keeps the Warm-up Timer time
 * while a Home hold has switched it off, 0xffff for none.
 */
.global warmup_last_var_id
.type warmup_last_var_id, %object
warmup_last_var_id:
    .short 0xffff
.size warmup_last_var_id, . - warmup_last_var_id

/* Variable ID of the hidden slot that hands a Home hold from the GUI task to
 * the climate task, 0xffff for none (no Home hold).
 */
.global warmup_hold_var_id
.type warmup_hold_var_id, %object
warmup_hold_var_id:
    .short 0xffff
.size warmup_hold_var_id, . - warmup_hold_var_id

/* Fixed plate target in Warm-up, whole degC (--warmup-plate-temp), 0 for Auto. */
.global warmup_plate_fixed_c
.type warmup_plate_fixed_c, %object
warmup_plate_fixed_c:
    .short 0
.size warmup_plate_fixed_c, . - warmup_plate_fixed_c

/* The stock climate update the timer hook calls on, written by the patcher. */
.align 2
.global warmup_update_original
.type warmup_update_original, %object
warmup_update_original:
    .word 0
.size warmup_update_original, . - warmup_update_original

/* Keep Backlight's light blink (keep_backlight_blink), 0 without it. */
.global warmup_blink
.type warmup_blink, %object
warmup_blink:
    .word 0
.size warmup_blink, . - warmup_blink

/* Address of the stock plate duty limit (a float, 0.85, which
 * --patch-plate-duty-limit lowers), 0 when the patcher did not find it. */
.global warmup_plate_limit_addr
.type warmup_plate_limit_addr, %object
warmup_plate_limit_addr:
    .word 0
.size warmup_plate_limit_addr, . - warmup_plate_limit_addr
