.syntax unified
.thumb

.section .rodata.graph_abi, "a", %progbits
.align 2

/* Original widget methods called by the therapy-screen graph wrappers. */
.global graph_draw_original
.type graph_draw_original, %object
graph_draw_original:
	.word 0xffffffff

.global graph_update_original
.type graph_update_original, %object
graph_update_original:
	.word 0xffffffff

.global graph_header_update_original
.type graph_header_update_original, %object
graph_header_update_original:
	.word 0xffffffff

.global graph_numbers_update_original
.type graph_numbers_update_original, %object
graph_numbers_update_original:
	.word 0xffffffff

.global graph_simple_draw_original
graph_simple_draw_original:
	.word 0xffffffff
.global graph_simple_update_original
graph_simple_update_original:
	.word 0xffffffff

/* Live PS readout from the Custom VAuto controller, connected after both
 * payloads are installed. Returns tenths of cmH2O, or -1 to keep stock text.
 */
.global graph_live_ps_getter
.type graph_live_ps_getter, %object
graph_live_ps_getter:
	.word 0xffffffff

/* Written by the patcher: breaths across the flow graph (--graph-breaths),
 * and the cursor dots with the fading trace (--patch-graph-cursor, off here).
 */
.global graph_breaths
.type graph_breaths, %object
graph_breaths:
	.short 2

.global graph_cursor
.type graph_cursor, %object
graph_cursor:
	.short 0

	.balign 4
/* Start PS ramp readout, connected when Start PS is installed. Returns the
 * share of the set PS delivered now in permille, 1000 for the stock value.
 */
.global graph_start_ps_getter
.type graph_start_ps_getter, %object
graph_start_ps_getter:
	.word 0xffffffff
