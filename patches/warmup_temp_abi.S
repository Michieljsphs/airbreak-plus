.syntax unified
.thumb

/* Replaces the 4-byte `vldr s0, =40.0` in the stock Warm-up tick with a BL.
 * At that point r1 holds the PI controller method about to be called and s1
 * the measured plate temperature; both are caller-saved, so keep them here.
 * Returns the plate setpoint in s0.
 */
.section .text.warmup_temp_entry, "ax", %progbits
.align 1
.global start
.type start, %function
.thumb_func
start:
    push {r1, lr}
    vpush {s1}
    sub sp, #4
    bl warmup_temp_get
    add sp, #4
    vpop {s1}
    pop {r1, pc}
.size start, . - start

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
