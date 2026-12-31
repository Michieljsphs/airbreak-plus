/* Graph rendering for the therapy-screen payload. */
#include "stubs.h"
#include "common_code.h"
#include "therapy_screen.h"
#include "therapy_worker.h"

typedef struct {
	uint32 vtable;
	uint32 hwin;
	int position;
	int last_pos_x;
	/* Set on the pressure bars of the data pages below the main page. */
	int data_page;
} graph_widget_t;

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
extern const uint32 graph_live_ps_getter;
extern const uint32 graph_start_ps_getter;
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
	if (obj) {
		obj->last_pos_x = -1;
		obj->data_page = 0;
	}
	return obj;
}

/* The data pages (leak, RR, ... and Ti, I:E, ...) carry their own copy of the
 * pressure bar, with the same methods. The strip and the Graph screen's trace
 * belong to the main page only: on a data page they would draw over the rows.
 */
graph_widget_t *MAIN graph_widget_alloc_data(void) {
	graph_widget_t *obj = graph_widget_alloc();
	if (obj)
		obj->data_page = 1;
	return obj;
}

STATIC bool graph_enabled(void) {
	return therapy_screen_has_graph(therapy_screen_get_choice());
}

/* The native round gauge occupies the first 124 bytes. */
typedef struct {
	uint8 native[124];
	int last_pos_x, top;
} graph_simple_t;

graph_simple_t *MAIN graph_simple_alloc(void) {
	graph_simple_t *obj = malloc(sizeof(*obj));
	if (obj) { obj->last_pos_x = -1; obj->top = -1; }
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

/* Live flow and pressure trace: a sweep chart over the whole strip, two
 * breaths wide. Flow is the blue curve with a dim fill to the zero line
 * in the middle; the commanded pressure is the green line on top, with its
 * lowest value on the zero line, so it rises where inhalation does. Each has
 * its own scale, chosen again each time the pen wraps to the left edge, so
 * small breaths and a small pressure swing still fill the strip. A start
 * begins at the left edge with fixed wide scales for the first sweep, and the
 * pressure scale also changes at once when the line would leave the strip
 * (the ramp). Columns not drawn yet since the start stay black.
 *
 * The time scale is chosen at the wrap too, from the breaths found in the
 * flow, so a sweep has one time scale. The pen wraps where the third breath
 * begins; the strip is a little wider than two breaths to allow for a slower
 * one, and what is left at the right stays black. The breath tracking payload
 * is not used for this: it runs in S and VAuto only, and not in every build.
 *
 * The therapy task samples the columns into a buffer, so the curve has no
 * gaps when the screen redraws more slowly, and a repaint or a new scale
 * redraws the whole strip from the buffer.
 */
#define TRACE_COLUMNS 240
/* Blank columns ahead of the pen. */
#define TRACE_GAP 8
/* With the cursor: the dots stand in the gap (4 columns each side of the pen), so 8 columns stay black. */
#define TRACE_GAP_CURSOR 12
/* The newest half of the sweep is drawn in full; older columns then dim in
 * steps of 7 columns (15 steps) to 1/16 of the brightness just before the
 * blank gap.
 */
#define TRACE_FADE_START 120
#define TRACE_FADE_STEP 7
#define TRACE_FADE_LEVELS 16
/* Times are in 10 ms ticks of the therapy timer. The first sweep takes 12 s,
 * graph_breaths breaths of BREATH_DEFAULT.
 */
#define BREATH_DEFAULT 600
/* Set by the patcher (--graph-breaths, default 2): breaths across the strip;
 * the pen wraps where the next one begins. And --patch-graph-cursor: the dots
 * and the fading trace.
 */
extern const unsigned short graph_breaths;
extern const unsigned short graph_cursor;
/* Breaths outside 6 to 40 a minute are not measured: a pause in breathing,
 * or the heartbeat and noise in the flow.
 */
#define BREATH_MIN 150
#define BREATH_MAX 1000

typedef struct {
	therapy_worker node;
	/* Flow in 0.5 L/min, commanded pressure in 0.1 cmH2O, per column. */
	signed char flow[TRACE_COLUMNS];
	uint8 pressure[TRACE_COLUMNS];
	/* Column the worker wrote last, and the one the screen drew last. */
	uint8 head, drawn;
	/* Flow scale: half the strip height in L/min. Pressure scale: the
	 * zero line in 0.1 cmH2O, and half the strip height in cmH2O.
	 */
	uint8 flow_scale, pressure_low, pressure_span;
	/* Therapy was on at the last tick; a new scale is waiting to be drawn. */
	uint8 running, rescaled;
	/* Ramped pressure reference at the start in 0.1 cmH2O (0 until read),
	 * and whether the first sweep has been completed.
	 */
	uint8 p0, swept;
	/* Waiting for the start pressure: the value seen, and for how many
	 * ticks it has stayed within 0.1 cmH2O of it.
	 */
	uint8 anchor, spinup;
	uint8 settled;
	/* Breath detector: inhaling now, an onset is known, and the oldest of
	 * the last three breath lengths.
	 */
	uint8 inhaling, onset_known, oldest;
	unsigned short breaths[3];
	/* Length of this sweep, and the therapy timer where it began. */
	unsigned short width;
	unsigned start;
	/* Smoothed flow in L/min, the therapy timer where it last rose through
	 * zero, and where the current breath began.
	 */
	float flow_smooth;
	unsigned crossing, onset;
	short top, bottom;
} trace_state_t;

static const uint8 flow_scales[] = { 15, 20, 25, 30, 40, 50, 60, 80 };
static const uint8 pressure_spans[] = { 4, 6, 8, 10, 15, 20, 25 };

STATIC void trace_noop(therapy_worker *node) { }

STATIC void trace_zero(void *p, unsigned size) {
	uint8 *b = p;
	while (size--)
		*b++ = 0;
}
STATIC void trace_tick(therapy_worker *node);

/* Slot 6 is the worker pass the therapy task runs at 100 Hz. */
static const therapy_worker_method trace_methods[7] = {
	trace_noop, trace_noop, trace_noop, trace_noop,
	trace_noop, trace_noop, trace_tick
};

STATIC unsigned irq_save(void) {
	unsigned saved;
	__asm__ volatile ("mrs %0, primask\n\tcpsid i" : "=r" (saved) :: "memory");
	return saved;
}

STATIC void irq_restore(unsigned saved) {
	__asm__ volatile ("msr primask, %0" :: "r" (saved) : "memory");
}

/* Flow: the smallest scale of at least 2.4 times the mean |flow| of the last
 * sweep, so a single big breath runs off the edge instead of shrinking the
 * rest. Pressure: from the lowest value to
 * the smallest span that holds the highest. Columns still empty since the
 * start (pressure 0) do not count.
 */
STATIC void trace_rescale(trace_state_t *s) {
	int sum = 0, n = 0, low = 255, high = 0;
	for (int x = 0; x < TRACE_COLUMNS; x++) {
		const int p = s->pressure[x];
		if (!p)
			continue;
		const int f = s->flow[x];
		sum += f < 0 ? -f : f;
		n++;
		/* Not the blower spinning up from zero at the start. */
		if (x >= s->spinup)
			low = min(low, p);
		high = max(high, p);
	}
	if (!n || low == 255)
		return;
	s->spinup = 0;
	/* sum is in 0.5 L/min: scale >= 2.4 x mean is scale * n * 5 >= sum * 6. */
	unsigned i = 0;
	while (i < sizeof(flow_scales) - 1 && flow_scales[i] * n * 5 < sum * 6)
		i++;
	unsigned j = 0;
	while (j < sizeof(pressure_spans) - 1 &&
	       low + pressure_spans[j] * 10 < high + 5)
		j++;
	if (s->flow_scale != flow_scales[i] || s->pressure_low != low ||
	    s->pressure_span != pressure_spans[j])
		s->rescaled = 1;
	s->flow_scale = flow_scales[i];
	s->pressure_low = low;
	s->pressure_span = pressure_spans[j];
}

/* First-sweep scale for a start pressure of v (0.1 cmH2O): bottom edge 0. */
STATIC void trace_first_scale(trace_state_t *s, int v) {
	const int span = max(v / 10, 1);
	if (s->pressure_span != span || s->pressure_low != span * 10)
		s->rescaled = 1;
	s->pressure_span = span;
	s->pressure_low = span * 10;
}

/* Finds the start of each breath and keeps the length of the last three. An
 * inhalation counts once the flow is clearly above zero after having been
 * clearly below it, by a part of the flow scale so it follows the size of the
 * breaths; it then began where the flow last rose through zero. True when a
 * breath has begun.
 */
STATIC bool trace_breath(trace_state_t *s, unsigned now) {
	const float flow = *flow_compensated;
	if (!__builtin_isfinite(flow))
		return false;
	const float before = s->flow_smooth;
	const float smooth = before + (flow - before) * 0.1f;
	const float threshold = s->flow_scale * (1.0f / 6.0f);
	s->flow_smooth = smooth;
	if (before <= 0.0f && smooth > 0.0f)
		s->crossing = now;
	if (s->inhaling) {
		if (smooth < -threshold)
			s->inhaling = 0;
		return false;
	}
	if (smooth <= threshold)
		return false;
	s->inhaling = 1;
	const unsigned length = s->crossing - s->onset;
	if (s->onset_known) {
		/* Too soon for a new breath: the last one still goes on. */
		if (length < BREATH_MIN)
			return false;
		if (length <= BREATH_MAX) {
			s->breaths[s->oldest] = length;
			s->oldest = (s->oldest + 1) % 3;
		}
	}
	s->onset = s->crossing;
	s->onset_known = 1;
	return true;
}

/* The middle one of the last three breath lengths: one odd breath does not
 * count.
 */
STATIC unsigned trace_breath_ticks(const trace_state_t *s) {
	const int a = s->breaths[0], b = s->breaths[1], c = s->breaths[2];
	return max(min(a, b), min(max(a, b), c));
}

/* The length of the next sweep: until two breaths are expected to be over,
 * and an eighth of a breath to spare. A sweep that does not start with a
 * breath is up to half a breath shorter or longer.
 */
STATIC unsigned trace_sweep_ticks(const trace_state_t *s, unsigned now) {
	const unsigned breath = trace_breath_ticks(s);
	const unsigned since = now - s->onset;
	if (!s->onset_known)
		return breath * graph_breaths;
	const unsigned sweep = breath * graph_breaths + breath / 8;
	/* The next breath is late: take it to begin now. */
	if (since >= breath)
		return sweep;
	return sweep - since + (since * 2 > breath ? breath : 0);
}

STATIC void trace_tick(therapy_worker *node) {
	trace_state_t *s = (trace_state_t *)node;
	if (*therapy_mode == MODE_OFF) {
		s->running = 0;
		return;
	}
	const unsigned now = *pap_timer;
	if (!s->running) {
		/* A new start: forget the last night's curve, start at the left
		 * edge, and keep wide scales until the first sweep is full: the
		 * mask going on and the pressure rising would only make them jump.
		 */
		trace_zero(s->flow, sizeof(s->flow) + sizeof(s->pressure));
		s->running = 1;
		s->rescaled = 1;
		s->p0 = 0;
		s->swept = 0;
		s->anchor = 0;
		s->spinup = 0;
		s->settled = 0;
		s->start = now;
		s->width = BREATH_DEFAULT * graph_breaths;
		for (int i = 0; i < 3; i++)
			s->breaths[i] = BREATH_DEFAULT;
		s->inhaling = 0;
		s->onset_known = 0;
		s->flow_smooth = 0.0f;
		s->crossing = now;
		s->head = 0;
		s->flow_scale = 40;
		s->pressure_low = 0;
		s->pressure_span = 15;
	}
	const bool breath = trace_breath(s, now);
	const unsigned elapsed = now - s->start;
	/* At the end of the strip, or where the next breath after the last one on the strip begins: about
	 * where it was expected, so not at the first or second.
	 */
	const bool wrapped = elapsed >= s->width ||
		(breath && s->swept &&
		 elapsed + trace_breath_ticks(s) / 2 >= s->width);
	if (wrapped) {
		/* The sweep before this one had another time scale. */
		const unsigned rest = s->head + 1;
		trace_zero(s->flow + rest, TRACE_COLUMNS - rest);
		trace_zero(s->pressure + rest, TRACE_COLUMNS - rest);
		s->rescaled = 1;
		s->start = now;
		s->width = trace_sweep_ticks(s, now);
		s->head = 0;
	}
	const unsigned column = (now - s->start) * TRACE_COLUMNS / s->width;
	const bool fresh = wrapped || column != s->head || !s->pressure[column];
	const int flow = clamp((int)(*flow_compensated * 2.0f), -127, 127);
	/* 1 at least: 0 marks a column not drawn yet. */
	const int p = clamp((int)(p_command * 10.0f), 1, 255);
	/* Also the columns passed over when the therapy timer skips ticks. */
	unsigned x = min(s->head + 1u, column);
	if (column - x > TRACE_GAP)
		x = column;
	for (; x <= column; x++) {
		s->flow[x] = flow;
		s->pressure[x] = p;
	}
	s->head = column;
	/* First sweep: the bottom edge is 0 cmH2O and the middle line the start
	 * pressure (the ramp's start, EPAP without ramp), so the blower spinning
	 * up shows in the bottom half. The reference before the ramp gives the
	 * scale at once; once the ramped reference has stood still for a second
	 * the scale is made exact. No rescale before the first wrap.
	 */
	if (!s->swept && !s->p0) {
		int v = (int)(*cmd_epap * 10.0f);
		if (v >= 10) {
			v = min(v, 255);
			trace_first_scale(s, v);
		}
		v = min((int)(*cmd_epap_ramp * 10.0f), 255);
		if (v < 10 || v > s->anchor + 1 || v + 1 < s->anchor) {
			s->anchor = min(max(v, 0), 255);
			s->settled = 0;
		} else if (s->settled < 100) {
			s->settled++;
		} else if (p_actual + 1.0f >= p_command) {
			s->p0 = v;
			/* Columns up to here are the spin-up. */
			s->spinup = column;
			trace_first_scale(s, v);
		}
	}
	/* The reference before the ramp can sit above the real baseline (VAuto:
	 * EPAP plus half the support): the middle line follows the lowest
	 * pressure seen since the spin-up, still with 0 at the bottom edge.
	 */
	else if (!s->swept && s->p0) {
		const int q = (int)(p_command * 10.0f);
		if (q >= 10 && q < s->pressure_low)
			trace_first_scale(s, q);
	}
	if (!fresh)
		return;
	if (wrapped)
		s->swept = 1;
	const int span = s->pressure_span * 10;
	if (wrapped || (s->swept && (p > s->pressure_low + span ||
				     p < s->pressure_low - span)))
		trace_rescale(s);
}

/* The trace, made on first use; NULL when the heap has no room. */
STATIC trace_state_t *trace_state(void) {
	trace_state_t *s = (trace_state_t *)therapy_worker_find(2, trace_methods);
	if (s)
		return s;
	s = malloc(sizeof(*s));
	if (!s)
		return 0;
	trace_zero(s, sizeof(*s));
	s->flow_scale = 30;
	s->pressure_low = 40;
	s->pressure_span = 15;
	/* The stock append links the node enabled, with the base worker methods,
	 * whose unimplemented slots abort. This runs in the screen task while the
	 * therapy task may be walking the list, so the node must not be seen
	 * before it has the trace's own methods.
	 */
	unsigned saved = irq_save();
	therapy_worker_append(&s->node, 2);
	s->node.methods = trace_methods;
	s->node.enabled = 1;
	irq_restore(saved);
	return s;
}

/* GUI colors are 0xBBGGRR. */
#define COLOR_FLOW 0xFF8800
#define COLOR_FLOW_FILL 0x552200
#define COLOR_PRESSURE 0x00FF88
#define COLOR_ZERO 0x404040
#define COLOR_GRID 0x303030

/* Dimming step of column x with the pen at head: 0 for full brightness. */
STATIC int trace_level(int head, int x) {
	const int age = (head - x + TRACE_COLUMNS) % TRACE_COLUMNS;
	if (!graph_cursor)
		return 0;
	return age < TRACE_FADE_START + TRACE_FADE_STEP ? 0 :
	       (age - TRACE_FADE_START) / TRACE_FADE_STEP;
}

/* A color (0xBBGGRR) at (16 - level) / 16 of its brightness. */
STATIC unsigned trace_shade(unsigned color, int level) {
	if (!level)
		return color;
	const unsigned n = TRACE_FADE_LEVELS - level;
	return (((color >> 16) * n / TRACE_FADE_LEVELS) << 16) |
	       ((((color >> 8) & 255) * n / TRACE_FADE_LEVELS) << 8) |
	       ((color & 255) * n / TRACE_FADE_LEVELS);
}

STATIC int trace_flow_y(const trace_state_t *s, int x) {
	const int half = (s->bottom - s->top) / 2;
	return clamp(s->top + half - s->flow[x] * half / (s->flow_scale * 2),
		     (int)s->top, (int)s->bottom);
}

STATIC int trace_pressure_y(const trace_state_t *s, int x) {
	const int half = (s->bottom - s->top) / 2;
	return clamp(s->top + half - (s->pressure[x] - s->pressure_low) *
				     half / (s->pressure_span * 10),
		     (int)s->top, (int)s->bottom);
}

/* A vertical run from y0 to y1 in column x, in either order. */
STATIC void trace_run(int x, int y0, int y1, unsigned color) {
	GUI_SetColor(color);
	LCD_FillRect(x, min(y0, y1), x, max(y0, y1));
}

/* Column x of a curve, width px thick where it is flat. Spanning the two
 * previous columns joins the line and makes steep parts 2 px wide.
 */
STATIC void trace_line(int x, int (*curve_y)(const trace_state_t *, int),
		       const trace_state_t *s, int width, unsigned color) {
	int low = curve_y(s, x), high = low;
	for (int i = max(x - 2, 0); i < x; i++) {
		if (!s->pressure[i])
			continue;
		const int y = curve_y(s, i);
		low = min(low, y);
		high = max(high, y);
	}
	low -= width / 2 - 1;
	high += width / 2;
	trace_run(x, max(low, (int)s->top), min(high, (int)s->bottom), color);
}

STATIC void trace_draw_column(const trace_state_t *s, int x, int level) {
	const int mid = (s->top + s->bottom) / 2;
	const int quarter = (s->bottom - s->top) / 4;
	trace_run(x, s->top, s->bottom, 0x000000);
	// dotted lines at half the flow scale either way
	if ((x & 3) == 0) {
		trace_run(x, mid - quarter, mid - quarter,
			  trace_shade(COLOR_GRID, level));
		trace_run(x, mid + quarter, mid + quarter,
			  trace_shade(COLOR_GRID, level));
	}
	if (s->pressure[x])
		trace_run(x, trace_flow_y(s, x), mid,
			  trace_shade(COLOR_FLOW_FILL, level));
	trace_run(x, mid, mid, trace_shade(COLOR_ZERO, level));
	/* Not drawn yet since the start. */
	if (!s->pressure[x])
		return;
	trace_line(x, trace_flow_y, s, 4, trace_shade(COLOR_FLOW, level));
	trace_line(x, trace_pressure_y, s, 2,
		   trace_shade(COLOR_PRESSURE, level));
}

/* The pen: a round dot with a white core and two glowing rings, 9 px wide,
 * on each curve.
 */
STATIC void trace_dot(int x, int y, unsigned inner, unsigned outer) {
	GUI_SetColor(outer);
	LCD_FillRect(x - 3, y - 4, x + 3, y + 4);
	LCD_FillRect(x - 4, y - 3, x + 4, y + 3);
	GUI_SetColor(inner);
	LCD_FillRect(x - 2, y - 3, x + 2, y + 3);
	LCD_FillRect(x - 3, y - 2, x + 3, y + 2);
	GUI_SetColor(0xFFFFFF);
	LCD_FillRect(x - 1, y - 1, x + 1, y + 1);
}

STATIC int graph_draw_column(int *last_pos_x, bool only_if_new, int top, int bottom) {
	trace_state_t *s = trace_state();
	// don't do anything if we are not in an active therapy mode
	if (!s || *therapy_mode == MODE_OFF) {
		*last_pos_x = -1;
		return 0;
	}
	/* Sample here too while the worker pass has not run yet. */
	if (!s->running)
		trace_tick(&s->node);
	const int head = s->head;
	if (only_if_new && *last_pos_x == head)
		return 0;
	bool all = !only_if_new || *last_pos_x < 0 || s->rescaled ||
		   top != s->top || bottom != s->bottom;
	s->rescaled = 0;
	s->top = top;
	s->bottom = bottom;
	*last_pos_x = head;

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

	/* All columns, or those the worker wrote since the last draw. */
	int x = all ? 0 : (s->drawn + 1) % TRACE_COLUMNS;
	int count = all ? TRACE_COLUMNS :
		(head - s->drawn + TRACE_COLUMNS) % TRACE_COLUMNS;
	while (count-- > 0) {
		if (all) {
			trace_draw_column(s, x, trace_level(head, x));
		} else {
			/* The pen is at x now: the columns that just reached a
			 * dimmer step, and those the dots covered.
			 */
			for (int d = TRACE_FADE_START + TRACE_FADE_STEP;
			     graph_cursor && d < TRACE_COLUMNS - TRACE_GAP_CURSOR;
			     d += TRACE_FADE_STEP) {
				const int c = (x - d + TRACE_COLUMNS) %
					      TRACE_COLUMNS;
				trace_draw_column(s, c, trace_level(x, c));
			}
			for (int d = graph_cursor ? 5 : 0; d > 0; d--)
				trace_draw_column(s, (x - d + TRACE_COLUMNS) %
						  TRACE_COLUMNS, 0);
			trace_draw_column(s, x, 0);
		}
		x = (x + 1) % TRACE_COLUMNS;
	}
	s->drawn = head;
	GUI_SetColor(0x000000);
	LCD_FillRect(head + 1, top,
		     head + (graph_cursor ? TRACE_GAP_CURSOR : TRACE_GAP), bottom);
	if (graph_cursor && s->pressure[head]) {
		trace_dot(head, trace_flow_y(s, head), 0xBE5A00, 0x552200);
		trace_dot(head, trace_pressure_y(s, head), 0x00BE5A, 0x005A28);
	}

	clip[0] = old_clip[0];
	clip[1] = old_clip[1];
	clip[2] = old_clip[2];
	clip[3] = old_clip[3];
	*xOff = old_xOff;
	*yOff = old_yOff;
	*color_ptr = old_color;
	return 1;
}

extern const unsigned short therapy_screen_var_id;
extern void variable_set_by_id(int var_id, int value);

/* button_hooks calls this in the GUI task when Home is let go after 2 s.
 * During therapy it switches the Therapy scr. setting between Graph (the tall
 * trace) and Bar+Graph (the trace in the strip under the bar).
 */
int MAIN graph_view_switch(unsigned event, unsigned held_ms) {
	if (*therapy_mode == MODE_OFF || therapy_screen_var_id == 0xffffu)
		return 0;
	variable_set_by_id(therapy_screen_var_id,
			   therapy_screen_get_choice() == THERAPY_GRAPH ?
			   THERAPY_BAR_GRAPH : THERAPY_GRAPH);
	return 1;
}

/* The Graph therapy screen: the trace from below the title bar to the bottom
 * divider, over the mode and pressure readouts and the pressure bar, which
 * are not drawn while it is shown.
 */
#define TALL_TOP 74
#define TALL_BOTTOM 278

STATIC bool graph_tall(void) {
	return *therapy_mode != MODE_OFF &&
	       therapy_screen_get_choice() == THERAPY_GRAPH;
}

// Keep the pressure bar visible alongside the graph below it.
int MAIN graph_widget_draw(graph_widget_t *obj) {
	if (obj->data_page)
		return ((graph_draw_t)graph_draw_original)(obj);
	if (graph_tall()) {
		/* A repaint: redraw the whole trace on the next update, after
		 * the readouts and icons it covers have painted.
		 */
		obj->last_pos_x = -1;
		return 1;
	}
	int result = ((graph_draw_t)graph_draw_original)(obj);
	if (!graph_enabled()) {
		obj->last_pos_x = -1;
		return result;
	}
	if (graph_widget_is_invalidated())
		graph_draw_column(&obj->last_pos_x, false, 155,
				  therapy_screen_graph_bottom());
	return result;
}

// The stock update method only redraws when the quantized bar position changes.
// Keep that invalidation and advance the graph independently on each new column.
int MAIN graph_widget_update(graph_widget_t *obj, int new_position) {
	if (obj->data_page)
		return ((graph_update_t)graph_update_original)(obj, new_position);
	if (graph_tall()) {
		/* Keep the bar's position without invalidating it. */
		obj->position = new_position;
		graph_draw_column(&obj->last_pos_x, true, TALL_TOP,
				  TALL_BOTTOM);
		return 0;
	}
	int result = ((graph_update_t)graph_update_original)(obj, new_position);
	if (!graph_enabled()) {
		obj->last_pos_x = -1;
		return result;
	}
	graph_draw_column(&obj->last_pos_x, true, 155,
			  therapy_screen_graph_bottom());
	return result;
}

STATIC void graph_simple_column(graph_simple_t *obj, bool only_if_new) {
	if (!graph_enabled()) { obj->last_pos_x = -1; return; }
	/* Use the gap below the round gauge; leave the 41-pixel footer intact. */
	int top = gui_base_window_y0(obj) + gui_base_window_height(obj) + 1;
	if (top < 198) top = 198;
	if (top >= 276) return;
	if (top != obj->top) { obj->top = top; obj->last_pos_x = -1; }
	graph_draw_column(&obj->last_pos_x, only_if_new, top, 277);
}

void MAIN graph_simple_draw(graph_simple_t *obj) {
	((void (*)(void *))graph_simple_draw_original)(obj);
	graph_simple_column(obj, false);
}

void MAIN graph_simple_update(graph_simple_t *obj) {
	((void (*)(void *))graph_simple_update_original)(obj);
	graph_simple_column(obj, true);
}

STATIC bool graph_live_ps_connected(void) {
	uint32 getter = graph_live_ps_getter;
	return getter != 0xffffffffu && getter != 0;
}

/* Custom VAuto peak support of the last breath in tenths of cmH2O, or -1
 * while the stock values should stay on screen.
 */
STATIC int graph_live_ps_tenths(void) {
	if (!graph_live_ps_connected())
		return -1;
	int tenths = ((int (*)(void))graph_live_ps_getter)();
	return tenths >= 0 && tenths <= 999 ? tenths : -1;
}

/* Share of the set PS the Start PS ramp delivers now, in permille. 1000 when
 * no ramp scales the support or Start PS is not installed.
 */
STATIC bool graph_start_ps_connected(void) {
	uint32 getter = graph_start_ps_getter;
	return getter != 0xffffffffu && getter != 0;
}

STATIC int graph_start_ps_permille(void) {
	uint32 getter = graph_start_ps_getter;
	if (!graph_start_ps_connected())
		return 1000;
	int permille = ((int (*)(void))getter)();
	return permille >= 0 && permille < 1000 ? permille : 1000;
}

STATIC bool is_digit(uint8 c) {
	return c >= '0' && c <= '9';
}

/* Parse a stock one-decimal value such as "9.0" or "14,8". */
STATIC int parse_tenths(const uint8 *text, unsigned size, uint8 *separator) {
	unsigned i = 0;
	int whole = 0;
	if (i >= size || !is_digit(text[i]))
		return -1;
	while (i < size && is_digit(text[i]))
		whole = whole * 10 + (text[i++] - '0');
	if (i + 1 >= size || !text[i] || !is_digit(text[i + 1]))
		return -1;
	*separator = text[i];
	return whole * 10 + (text[i + 1] - '0');
}

/* Write "d.d" or "dd.d" with a NUL; leave the text alone if it does not fit. */
STATIC void format_tenths(uint8 *text, unsigned size, int tenths,
			  uint8 separator) {
	uint8 value[4];
	unsigned n = 0;
	int whole = tenths / 10;
	if (tenths < 0 || whole >= 100)
		return;
	if (whole >= 10)
		value[n++] = '0' + whole / 10;
	value[n++] = '0' + whole % 10;
	value[n++] = separator;
	value[n++] = '0' + tenths % 10;
	if (n >= size)
		return;
	for (unsigned i = 0; i < n; i++)
		text[i] = value[i];
	text[n] = 0;
}

/* Replace the value after the label ("PS 5.0") with the Custom VAuto peak
 * support of the last breath. The stock updater rewrites the text on every
 * call, so the stock value returns as soon as the getter reports -1.
 */
STATIC void graph_header_live_ps(uint8 *text, unsigned size) {
	int tenths = graph_live_ps_tenths();
	int permille = graph_start_ps_permille();
	if (tenths < 0 && permille >= 1000)
		return;

	unsigned at = 0;
	while (at < size && text[at] && text[at] != ' ')
		at++;
	if (at >= size || text[at] != ' ')
		return;
	at++;

	/* Keep the stock decimal separator. */
	uint8 separator = '.';
	for (unsigned i = at; i < size && text[i]; i++) {
		if (!is_digit(text[i])) {
			separator = text[i];
			break;
		}
	}
	/* Without Custom VAuto, scale the stock value itself. */
	if (tenths < 0) {
		uint8 stock_separator;
		tenths = parse_tenths(text + at, size - at, &stock_separator);
		if (tenths < 0)
			return;
	}
	/* Start PS ramp: show the support the ramp delivers now. */
	tenths = (tenths * permille + 500) / 1000;
	format_tenths(text + at, size - at, tenths, separator);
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
	graph_header_live_ps(base + 0xa5, sizeof(old_right));

	// the Graph screen's trace covers the mode and pressure support text
	if (graph_tall())
		return;

	if (fixed_string_changed(old_left, base + 0x90, sizeof(old_left)) ||
	    fixed_string_changed(old_right, base + 0xa5, sizeof(old_right)) ||
	    bytes_changed(old_status, base + 0x8c, sizeof(old_status)))
		gui_invalidate_window(obj);
}

/* The two pressure values (EPAP left, IPAP right in VAuto) use five-byte
 * display buffers. Filter sub-display raw changes after the stock formatter
 * has updated those buffers.
 */
void MAIN graph_numbers_update(void *obj, int left_var, int right_var) {
	uint8 *base = (uint8 *)obj;
	uint32 *hwin = (uint32 *)(base + 4);
	uint8 old_left[5];
	uint8 old_right[5];

	memcpy_unrolled(old_left, base + 0x10, sizeof(old_left));
	memcpy_unrolled(old_right, base + 0x15, sizeof(old_right));

	/* With a live readout connected, clear the stock raw-value caches so
	 * the stock formatter rewrites both buffers every call. That restores
	 * the stock IPAP as soon as Custom VAuto stops reporting.
	 */
	if (graph_live_ps_connected() || graph_start_ps_connected())
		*(uint32 *)(base + 8) = *(uint32 *)(base + 0xc) = 0x80000000u;

	uint32 saved_hwin = *hwin;
	*hwin = 0;
	((graph_numbers_update_t)graph_numbers_update_original)(
		obj, left_var, right_var);
	*hwin = saved_hwin;

	/* Right value: the current EPAP plus the last breath's peak support,
	 * scaled by the Start PS ramp. Without Custom VAuto the stock IPAP
	 * gives the support.
	 */
	int ps = graph_live_ps_tenths();
	int permille = graph_start_ps_permille();
	uint8 separator = '.';
	int epap = ps < 0 && permille >= 1000 ? -1 :
		   parse_tenths(base + 0x10, 5, &separator);
	if (epap >= 0) {
		if (ps < 0) {
			uint8 ignored;
			int ipap = parse_tenths(base + 0x15, 5, &ignored);
			ps = ipap > epap ? ipap - epap : -1;
		}
		if (ps >= 0)
			format_tenths(base + 0x15, 5,
				      epap + (ps * permille + 500) / 1000,
				      separator);
	}

	// the Graph screen's trace covers the pressure readouts
	if (graph_tall())
		return;

	if (fixed_string_changed(old_left, base + 0x10, sizeof(old_left)) ||
	    fixed_string_changed(old_right, base + 0x15, sizeof(old_right)))
		gui_method_fc104_setup_and_invalidate(
			saved_hwin, 6, 0x19, 0xd6, 0x2d);
}
