.syntax unified
.thumb

.section .rodata.warmup_temp_abi, "a", %progbits
.align 1

/* Variable ID of the menu setting, 0xffff without custom settings. */
.global warmup_temp_var_id
.type warmup_temp_var_id, %object
warmup_temp_var_id:
    .short 0xffff
.size warmup_temp_var_id, . - warmup_temp_var_id

/* Plate setpoint in whole degC without a usable menu value, written by the
 * patcher from --warmup-temp.
 */
.global warmup_temp_fallback_c
.type warmup_temp_fallback_c, %object
warmup_temp_fallback_c:
    .short 40
.size warmup_temp_fallback_c, . - warmup_temp_fallback_c

/* Variable ID of the Warm-up Tube switch, 0xffff for always on. */
.global warmup_tube_var_id
.type warmup_tube_var_id, %object
warmup_tube_var_id:
    .short 0xffff
.size warmup_tube_var_id, . - warmup_tube_var_id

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

/* The stock climate update the timer hook calls on, written by the patcher. */
.align 2
.global warmup_update_original
.type warmup_update_original, %object
warmup_update_original:
    .word 0
.size warmup_update_original, . - warmup_update_original

/* Hold time from which another feature consumes the Home hold at its
 * threshold; the timer hold leaves such holds alone. 0xffffffff: none.
 */
.global warmup_hold_max_ms
.type warmup_hold_max_ms, %object
warmup_hold_max_ms:
    .word 0xffffffff
.size warmup_hold_max_ms, . - warmup_hold_max_ms

/* Keep Backlight's light blink (keep_backlight_blink), 0 without it. */
.global warmup_blink
.type warmup_blink, %object
warmup_blink:
    .word 0
.size warmup_blink, . - warmup_blink
