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

/* The stock climate update the timer hook calls on, written by the patcher. */
.align 2
.global warmup_update_original
.type warmup_update_original, %object
warmup_update_original:
    .word 0
.size warmup_update_original, . - warmup_update_original
