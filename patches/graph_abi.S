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

/* Climate chart (--patch-graph-climate): 1 draws it instead of the trace. */
.global graph_climate
.type graph_climate, %object
graph_climate:
	.byte 0

/* Chart width in minutes (--graph-width); the default is 60. */
.balign 4
.global graph_width_minutes
.type graph_width_minutes, %object
graph_width_minutes:
	.word 60

/* Graph Width setting shown on the climate chart; 0xffff when not installed
 * (raw = tenths of an hour; none: graph_width_minutes). graph_min_tube_c is
 * Humid Start's patch-time Min Tube in whole degC (16: no line, also when
 * Humid Start is not installed).
 */
.balign 2
.global graph_width_var_id
.type graph_width_var_id, %object
graph_width_var_id:
	.short 0xffff

.global graph_min_tube_c
.type graph_min_tube_c, %object
graph_min_tube_c:
	.short 16

/* Humid Start's Start Coupling setting; 0xffff when the row is not installed
 * (the chart then uses HUMIDITY_PLATE_COUPLING).
 */
.global graph_coupling_var_id
.type graph_coupling_var_id, %object
graph_coupling_var_id:
	.short 0xffff
