.syntax unified
.thumb

.section .rodata.start_ps_abi, "a", %progbits

/* Menu variable holding Start PS, patched by patch-airsense when custom
 * settings find a free variable. 0xffff: use start_ps_default.
 */
.global start_ps_var_id
.type start_ps_var_id, %object
start_ps_var_id:
	.short 0xffff

/* Patch-time Start PS in the menu format: 0 = Off, n > 0 = (n - 10) / 50
 * cmH2O. Also the menu row's default.
 */
.global start_ps_default
.type start_ps_default, %object
start_ps_default:
	.short 0

/* Handler replaced in the final pressure limiter's slot: the stock limiter,
 * or the Custom VAuto wrapper when that patch is applied first.
 */
/* Patch-time Ramp Hold: nonzero holds a fixed ramp for its first half. */
.global start_ps_ramp_hold
.type start_ps_ramp_hold, %object
start_ps_ramp_hold:
	.short 0

	.balign 4
.global start_ps_original_handler
.type start_ps_original_handler, %object
start_ps_original_handler:
	.word 0xffffffff
