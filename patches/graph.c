/* Graph rendering for the therapy-screen payload. */
#include "stubs.h"
#include "common_code.h"
#include "therapy_screen.h"

/* The trace's state in each graph widget: the last column drawn (-1 for
 * none), its values and y, and the scales and what the sweep has seen.
 */
typedef struct {
	int last_pos_x;
	int flow_sum;
	short flow_y, pressure_y;
	signed char last_flow;
	uint8 last_pressure;
	uint8 pressure_min, pressure_max;
	uint8 flow_scale, pressure_low, pressure_span;
} graph_trace_t;

typedef struct {
	uint32 vtable;
	uint32 hwin;
	int position;
	graph_trace_t trace;
} graph_widget_t;

STATIC void trace_init(graph_trace_t *t);

typedef int (*graph_draw_t)(graph_widget_t *obj);
typedef int (*graph_update_t)(graph_widget_t *obj, int new_position);
typedef void (*graph_header_update_t)(void *obj);
typedef void (*graph_numbers_update_t)(void *obj, int left_var, int right_var);

extern const uint32 graph_draw_original;
extern const uint32 graph_update_original;
extern const uint32 graph_header_update_original;
extern const uint32 graph_numbers_update_original;
extern const uint32 graph_simple_draw_original;
extern const uint32 graph_simple_update_original;
extern int gui_base_window_y0(void *obj);
extern int gui_base_window_height(void *obj);
extern void gui_invalidate_window(void *obj);
extern void gui_method_fc104_setup_and_invalidate(
	uint32 hwin, int left, int top, int right, int bottom);
extern void memcpy_unrolled(void *destination, const void *source,
			    unsigned size);

/* The stock constructor initializes the first 12 bytes after allocation. */
graph_widget_t *MAIN graph_widget_alloc(void) {
	graph_widget_t *obj = malloc(sizeof(*obj));
	if (obj)
		trace_init(&obj->trace);
	return obj;
}

STATIC bool graph_enabled(void) {
	return therapy_screen_has_graph(therapy_screen_get_choice());
}

/* The native round gauge occupies the first 124 bytes. */
typedef struct {
	uint8 native[124];
	int top;
	graph_trace_t trace;
} graph_simple_t;

graph_simple_t *MAIN graph_simple_alloc(void) {
	graph_simple_t *obj = malloc(sizeof(*obj));
	if (obj) { trace_init(&obj->trace); obj->top = -1; }
	return obj;
}

/* The optional keep-screen-on patch registers this with keep_backlight. */
int MAIN graph_keep_backlight_requested(void) {
	return *therapy_mode != MODE_OFF && graph_enabled();
}

// The parent also calls this draw method when only the numeric row is invalidated.
STATIC bool graph_widget_is_invalidated(void) {
	const short * const clip = (short*)(gui_context + 8);
	const short xOff = *(short*)(gui_context + 76);
	const short yOff = *(short*)(gui_context + 78);
	const int left = xOff + 0x39;
	const int top = yOff;
	const int right = xOff + 0xd5;
	const int bottom = yOff + 0x0e;

	return clip[0] <= right && clip[2] >= left &&
	       clip[1] <= bottom && clip[3] >= top;
}

STATIC bool fixed_string_changed(const uint8 *before, const uint8 *after,
				 unsigned size) {
	for (unsigned i = 0; i < size; i++) {
		if (before[i] != after[i])
			return true;
		if (before[i] == 0)
			return false;
	}
	return false;
}

STATIC bool bytes_changed(const uint8 *before, const uint8 *after,
			  unsigned size) {
	for (unsigned i = 0; i < size; i++) {
		if (before[i] != after[i])
			return true;
	}
	return false;
}

/* Live flow and pressure trace: a sweep chart over the whole strip, about
 * four breaths wide. Flow is the blue curve with a dim fill to the zero line
 * in the middle; the commanded pressure is the green line on top. Each has
 * its own scale, chosen again each time the pen wraps to the left edge from
 * what the last sweep showed, so small breaths and a small pressure swing
 * still fill the strip.
 *
 * Nothing is stored but the last sample: columns the screen skipped are
 * filled in on a straight line from it. After a menu, or for one sweep after
 * a new scale, the strip to the right of the pen is blank or at the old scale
 * until the pen has passed.
 */
#define TRACE_COLUMNS 240
/* 70 ms a column, 16.8 s across: about four breaths at 14 a minute. */
#define TRACE_TICKS_PER_COLUMN 7
/* Blank columns ahead of the pen. */
#define TRACE_GAP 8
/* Most columns filled in on a line: one second. */
#define TRACE_MAX_FILL 14

static const uint8 flow_scales[] = { 15, 20, 25, 30, 40, 50, 60, 80 };
static const uint8 pressure_spans[] = { 4, 6, 8, 10, 15, 20, 25 };

/* GUI colors are 0xBBGGRR. */
#define TRACE_FLOW 0xFF8800
#define TRACE_FLOW_FILL 0x552200
#define TRACE_PRESSURE 0x00FF88
#define TRACE_ZERO 0x404040

/* Not inlined: both allocs call it. */
__attribute__((noinline)) STATIC void trace_init(graph_trace_t *t) {
	t->last_pos_x = -1;
	t->flow_y = -1;
	t->flow_scale = 30;
	t->pressure_low = 4;
	t->pressure_span = 15;
	t->flow_sum = 0;
	t->pressure_min = 255;
	t->pressure_max = 0;
}

/* Flow: the smallest scale of at least 2.4 times the mean |flow| of the last
 * sweep, so a single big breath runs off the edge instead of shrinking the
 * rest. Pressure: from 1 cmH2O below the lowest value to the smallest span
 * that holds the highest.
 */
STATIC void trace_rescale(graph_trace_t *t) {
	/* flow_sum is in 0.5 L/min over 240 columns: 2.4 x mean = sum / 200. */
	unsigned i = 0;
	while (i < sizeof(flow_scales) - 1 && flow_scales[i] * 200 < t->flow_sum)
		i++;
	int low = max(t->pressure_min / 10 - 1, 0);
	unsigned j = 0;
	while (j < sizeof(pressure_spans) - 1 &&
	       (low + pressure_spans[j]) * 10 < t->pressure_max + 5)
		j++;
	if (t->pressure_max) {
		t->flow_scale = flow_scales[i];
		t->pressure_low = low;
		t->pressure_span = pressure_spans[j];
	}
	t->flow_sum = 0;
	t->pressure_min = 255;
	t->pressure_max = 0;
}

/* One column: flow f in 0.5 L/min and pressure p in 0.1 cmH2O, joined to
 * the previous column's values.
 */
STATIC void trace_column(graph_trace_t *t, int x, int f, int p, int top,
			 int bottom) {
	const int half = (bottom - top) / 2;
	const int mid = top + half;
	int y = clamp(mid - f * half / (t->flow_scale * 2), top, bottom);
	int yp = clamp(bottom - (p - t->pressure_low * 10) * (bottom - top) /
				(t->pressure_span * 10), top, bottom);
	/* Join to the previous column unless it is not on screen. */
	bool join = x && t->flow_y >= 0;
	int y0 = join ? t->flow_y : y;
	int yp0 = join ? t->pressure_y : yp;
	t->flow_y = y;
	t->pressure_y = yp;
	t->flow_sum += f < 0 ? -f : f;
	t->pressure_min = min((int)t->pressure_min, p);
	t->pressure_max = max((int)t->pressure_max, p);

	GUI_SetColor(0x000000);
	LCD_FillRect(x, top, x, bottom);
	GUI_SetColor(TRACE_FLOW_FILL);
	LCD_FillRect(x, min(y, mid), x, max(y, mid));
	GUI_SetColor(TRACE_ZERO);
	LCD_FillRect(x, mid, x, mid);
	// 2 px lines
	GUI_SetColor(TRACE_FLOW);
	LCD_FillRect(x, min(y, y0), x, min(max(y, y0) + 1, bottom));
	GUI_SetColor(TRACE_PRESSURE);
	LCD_FillRect(x, min(yp, yp0), x, max(yp, yp0));
}

STATIC int graph_draw_column(graph_trace_t *t, bool only_if_new, int top, int bottom) {
	// don't do anything if we are not in an active therapy mode
	if (*therapy_mode == MODE_OFF) {
		t->last_pos_x = -1;
		return 0;
	}

	const int pos_x = (*pap_timer / TRACE_TICKS_PER_COLUMN) % TRACE_COLUMNS;
	if (only_if_new && t->last_pos_x == pos_x) return 0;
	const int f = clamp((int)(*flow_compensated * 2.0f), -127, 127);
	const int p = clamp((int)(p_command * 10.0f), 0, 255);

	// Draw within the graph strip, outside the native widget's rectangle.
	unsigned * const color_ptr = (unsigned*)(gui_context + 60);
	short * const clip = (short*)(gui_context + 8);
	short * const xOff = (short*)(gui_context + 76);
	short * const yOff = (short*)(gui_context + 78);
	const short old_clip[4] = { clip[0], clip[1], clip[2], clip[3] };
	const short old_xOff = *xOff;
	const short old_yOff = *yOff;
	const unsigned old_color = *color_ptr;
	clip[0] = 0;
	clip[1] = top;
	clip[2] = TRACE_COLUMNS - 1;
	clip[3] = bottom;
	*xOff = 0;
	*yOff = 0;

	/* The columns since the last one drawn, on a line from its values.
	 * After a start, or a pause of more than a second (a menu shown), only
	 * the current column, not joined to the old one.
	 */
	int x = t->last_pos_x;
	int count = (pos_x - x + TRACE_COLUMNS) % TRACE_COLUMNS;
	if (x < 0 || count > TRACE_MAX_FILL) {
		count = 1;
		t->flow_y = -1;
	}
	if (count <= 1) {
		count = 1;
		t->last_flow = f;
		t->last_pressure = p;
	}
	const int f0 = t->last_flow, p0 = t->last_pressure;
	x = (pos_x - count + 1 + TRACE_COLUMNS) % TRACE_COLUMNS;
	for (int i = 1; i <= count; i++) {
		if (x == 0)
			trace_rescale(t);
		trace_column(t, x, f0 + (f - f0) * i / count,
			     p0 + (p - p0) * i / count, top, bottom);
		x = (x + 1) % TRACE_COLUMNS;
	}
	t->last_pos_x = pos_x;
	t->last_flow = f;
	t->last_pressure = p;
	GUI_SetColor(0x000000);
	LCD_FillRect(pos_x + 1, top, pos_x + TRACE_GAP, bottom);

	clip[0] = old_clip[0];
	clip[1] = old_clip[1];
	clip[2] = old_clip[2];
	clip[3] = old_clip[3];
	*xOff = old_xOff;
	*yOff = old_yOff;
	*color_ptr = old_color;
	return 1;
}

// Keep the pressure bar visible alongside the graph below it.
int MAIN graph_widget_draw(graph_widget_t *obj) {
	int result = ((graph_draw_t)graph_draw_original)(obj);
	if (!graph_enabled()) {
		obj->trace.last_pos_x = -1;
		return result;
	}
	if (graph_widget_is_invalidated())
		graph_draw_column(&obj->trace, false, 155, 235);
	return result;
}

// The stock update method only redraws when the quantized bar position changes.
// Keep that invalidation and advance the graph independently on each new column.
int MAIN graph_widget_update(graph_widget_t *obj, int new_position) {
	int result = ((graph_update_t)graph_update_original)(obj, new_position);
	if (!graph_enabled()) {
		obj->trace.last_pos_x = -1;
		return result;
	}
	graph_draw_column(&obj->trace, true, 155, 235);
	return result;
}

STATIC void graph_simple_column(graph_simple_t *obj, bool only_if_new) {
	if (!graph_enabled()) { obj->trace.last_pos_x = -1; return; }
	/* Use the gap below the round gauge; leave the 41-pixel footer intact. */
	int top = gui_base_window_y0(obj) + gui_base_window_height(obj) + 1;
	if (top < 198) top = 198;
	if (top >= 276) return;
	if (top != obj->top) { obj->top = top; obj->trace.last_pos_x = -1; }
	graph_draw_column(&obj->trace, only_if_new, top, 277);
}

void MAIN graph_simple_draw(graph_simple_t *obj) {
	((void (*)(void *))graph_simple_draw_original)(obj);
	graph_simple_column(obj, false);
}

void MAIN graph_simple_update(graph_simple_t *obj) {
	((void (*)(void *))graph_simple_update_original)(obj);
	graph_simple_column(obj, true);
}

/* The stock header updater invalidates on every raw MOP or PSP change, even
 * when one-decimal formatting produces the same visible text. Let it refresh
 * its caches and strings with invalidation suppressed, then invalidate only
 * when the rendered strings or widget status actually changed.
 */
void MAIN graph_header_update(void *obj) {
	uint8 *base = (uint8 *)obj;
	uint32 *hwin = (uint32 *)(base + 4);
	uint8 old_left[0x15];
	uint8 old_right[9];
	uint8 old_status[4];

	memcpy_unrolled(old_left, base + 0x90, sizeof(old_left));
	memcpy_unrolled(old_right, base + 0xa5, sizeof(old_right));
	memcpy_unrolled(old_status, base + 0x8c, sizeof(old_status));

	uint32 saved_hwin = *hwin;
	*hwin = 0;
	((graph_header_update_t)graph_header_update_original)(obj);
	*hwin = saved_hwin;

	if (fixed_string_changed(old_left, base + 0x90, sizeof(old_left)) ||
	    fixed_string_changed(old_right, base + 0xa5, sizeof(old_right)) ||
	    bytes_changed(old_status, base + 0x8c, sizeof(old_status)))
		gui_invalidate_window(obj);
}

/* The two pressure values use five-byte display buffers. Filter sub-display
 * raw changes after the stock formatter has updated those buffers.
 */
void MAIN graph_numbers_update(void *obj, int left_var, int right_var) {
	uint8 *base = (uint8 *)obj;
	uint32 *hwin = (uint32 *)(base + 4);
	uint8 old_left[5];
	uint8 old_right[5];

	memcpy_unrolled(old_left, base + 0x10, sizeof(old_left));
	memcpy_unrolled(old_right, base + 0x15, sizeof(old_right));

	uint32 saved_hwin = *hwin;
	*hwin = 0;
	((graph_numbers_update_t)graph_numbers_update_original)(
		obj, left_var, right_var);
	*hwin = saved_hwin;

	if (fixed_string_changed(old_left, base + 0x10, sizeof(old_left)) ||
	    fixed_string_changed(old_right, base + 0x15, sizeof(old_right)))
		gui_method_fc104_setup_and_invalidate(
			saved_hwin, 6, 0x19, 0xd6, 0x2d);
}
