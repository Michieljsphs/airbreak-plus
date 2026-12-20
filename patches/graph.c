/* Graph rendering for the therapy-screen payload. */
#include "stubs.h"
#include "common_code.h"
#include "therapy_screen.h"
#include "therapy_worker.h"
#include "s10_vars.h"
#include "humidity_model.h"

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
 * pressure bar, with the same methods. The strip and the Graph screen's chart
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

/* Climate chart, instead of the flow and pressure trace when patching with
 * --patch-graph-climate: the plate and tube temperatures and the estimated RH
 * (humidity_model.h) over the first 60 minutes of therapy, or the width set
 * with --graph-width or the Graph Width setting, one column per
 * width / 240. Dashed lines show the tube setting, the Humid Start Min Tube
 * and the target RH. It fills the strip of the trace, and stops when full so
 * it is still there in the morning.
 */
#define CLIMATE_COLUMNS 240
/* The therapy timer counts 10 ms ticks, 6000 a minute. */
#define TICKS_PER_MINUTE 6000
#define MIN_WIDTH_MINUTES 10
#define MAX_WIDTH_MINUTES 720
/* A new night: the chart was not updated for this long. The therapy task
 * updates it every 10 ms for as long as therapy runs, the screen off or a
 * menu shown included, so only a stop of therapy leaves such a gap. The
 * therapy timer is not used for this: it may go on counting while therapy
 * is off.
 */
#define SESSION_GAP_MS 300000

/* Series, also the scale of a setpoint line. Values are 0 for none,
 * temperatures in half degrees C, RH in percent.
 */
enum { PLATE, TUBE, RH };

/* One chart for every therapy-screen widget. It is a node of the stock
 * therapy-worker list, which keeps it findable, like the breath tracking.
 */
typedef struct {
	therapy_worker node;
	/* Therapy timer at the last update; it going back is a new night. */
	unsigned last_therapy;
	/* Therapy timer at the start of this night: it is not restarted at zero
	 * for each night.
	 */
	unsigned session_start;
	/* Time since the last update, for a gap between nights. */
	unsigned seen[3];
	/* Column of the therapy time at the last update; keeps counting after
	 * the chart is full.
	 */
	unsigned column;
	/* Strip the chart was last drawn in. */
	short top, bottom;
	/* Chart width in minutes at the last update, and its grid spacing. */
	unsigned short width;
	unsigned short columns_per_tick;
	uint8 active;
	/* Counts every sampled column or restart; the screen redraws when it
	 * differs from the count it last drew.
	 */
	unsigned generation, drawn;
	/* Counts worker ticks; the screen samples itself only while it stands still. */
	unsigned alive, alive_seen;
	/* A Home hold asked for a new chart starting now. */
	uint8 reset;
	/* Setpoint lines, 0 when not shown. */
	uint8 tube_set;
	uint8 rh_set;
	uint8 min_tube;
	uint8 data[3][CLIMATE_COLUMNS];
} climate_state_t;

extern int variable_get_by_id(int var_id);
extern void millisecond_timer_init(void *timer, unsigned elapsed);
extern int millisecond_timer_expired(void *timer, unsigned ms);
extern float climate_target_rh_get(void);
extern const uint8 graph_climate;
extern const uint32 graph_width_minutes;
extern const unsigned short graph_width_var_id;
extern const unsigned short graph_min_tube_c;

STATIC void climate_noop(therapy_worker *node) { }
STATIC void climate_tick(therapy_worker *node);

/* Slot 6 is the worker pass the therapy task runs at 100 Hz, so the chart is
 * sampled whether or not the screen is on.
 */
static const therapy_worker_method climate_methods[7] = {
	climate_noop, climate_noop, climate_noop, climate_noop,
	climate_noop, climate_noop, climate_tick
};

STATIC unsigned irq_save(void) {
	unsigned saved;
	__asm__ volatile ("mrs %0, primask\n\tcpsid i" : "=r" (saved) :: "memory");
	return saved;
}

STATIC void irq_restore(unsigned saved) {
	__asm__ volatile ("msr primask, %0" :: "r" (saved) : "memory");
}

/* The chart, made on first use; NULL when the heap has no room. */
STATIC climate_state_t *climate_state(void) {
	climate_state_t *s = (climate_state_t *)therapy_worker_find(2, climate_methods);
	if (s)
		return s;
	s = malloc(sizeof(*s));
	if (!s)
		return 0;
	uint8 *p = (uint8 *)s;
	for (unsigned i = 0; i < sizeof(*s); i++)
		p[i] = 0;
	/* The stock append links the node enabled, with the base worker methods,
	 * whose unimplemented slots abort. This runs in the screen task while the
	 * therapy task may be walking the list, so the node must not be seen
	 * before it has the chart's own methods.
	 */
	unsigned saved = irq_save();
	therapy_worker_append(&s->node, 2);
	s->node.methods = climate_methods;
	s->node.enabled = 1;
	irq_restore(saved);
	millisecond_timer_init(s->seen, 0);
	s->columns_per_tick = 40;
	return s;
}

/* GUI colors are 0xBBGGRR. */
#define RGB(r, g, b) (((b) << 16) | ((g) << 8) | (r))
#define COLOR_PLATE RGB(0xff, 0x30, 0x30)
#define COLOR_TUBE RGB(0xff, 0x99, 0x00)
#define COLOR_RH RGB(0x40, 0x99, 0xff)
#define COLOR_TUBE_SET RGB(0xb0, 0x6a, 0x00)
#define COLOR_RH_SET RGB(0x2c, 0x6a, 0xb0)
#define COLOR_GRID RGB(0x30, 0x30, 0x30)

/* y of a value in the strip: temperatures on a 15-71 degC axis (v in half
 * degrees), RH on a 20-100 % axis, both over the full strip height.
 */
STATIC int value_y(const climate_state_t *s, int series, int v) {
	const int height = s->bottom - s->top;
	int y = series == RH ? s->bottom - (v - 20) * height / 80 :
			       s->bottom - (v - 30) * height / 112;
	return clamp(y, (int)s->top, (int)s->bottom);
}

/* Raw degC * 10 to half degrees, 1..255 (0 means no data). */
STATIC int half_degrees(int raw) {
	return clamp((raw + 2) / 5, 1, 255);
}

/* The time the chart covers, in minutes. */
STATIC unsigned chart_width_minutes(void) {
	int minutes = graph_width_minutes;
	if (graph_width_var_id != 0xffffu)
		minutes = variable_get_by_id(graph_width_var_id) * 6;
	return clamp(minutes, MIN_WIDTH_MINUTES, MAX_WIDTH_MINUTES);
}

/* Tube setting and Min Tube (0 when not shown), and the target RH. */
STATIC void climate_setpoints(climate_state_t *s) {
	int hts = 0, floor = 0;
	if (variable_get_by_id(VAR_ID_HTB)) {
		hts = half_degrees(variable_get_by_id(VAR_ID_HTS));
		floor = graph_min_tube_c * 2;
		if (floor <= 32 || floor >= hts)
			floor = 0;
	}
	s->tube_set = hts;
	s->min_tube = floor;
	s->rh_set = (int)(climate_target_rh_get() * 100.0f + 0.5f);
}

/* Plate and tube temperatures and the estimated RH at the tube temperature,
 * the same estimate as the header climate readout.
 */
STATIC void climate_sample(climate_state_t *s, int x) {
	static const unsigned short ids[] = {
		VAR_ID_HUM, VAR_ID_HTB, VAR_ID_HAT, VAR_ID_HPT, VAR_ID_HTT,
		VAR_ID_HAH, VAR_ID_PPA, VAR_ID_AFL,
	};
	int v[8];
	for (int i = 0; i < 8; i++)
		v[i] = variable_get_by_id(ids[i]);
	enum { HUM, HTB, HAT, HPT, HTT, HAH, PPA, AFL };
	if (!v[HUM])
		return;
	if (!v[HTB])
		v[HTT] = v[HAT];
	struct humidity_coeffs coeffs;
	humidity_coeffs_read(&coeffs);
	float outlet = humidity_outlet(&coeffs, v[HPT] * 0.1f, v[HAT] * 0.1f,
				       v[HAH] * 0.001f, v[PPA] * 0.01f,
				       v[AFL] * 0.01f, HUMIDITY_PLATE_COUPLING);
	int rh = (int)(100.0f * outlet / ah_sat(v[HTT] * 0.1f) + 0.5f);
	s->data[PLATE][x] = half_degrees(v[HPT]);
	s->data[TUBE][x] = v[HTB] ? half_degrees(v[HTT]) : 0;
	s->data[RH][x] = clamp(rh, 1, 100);
}

/* A horizontal setpoint line, drawn in column x: dashed, or dotted. */
STATIC void climate_dash(const climate_state_t *s, int series, int v, int x,
			 int pattern) {
	if (v && (x & pattern) == 0) {
		int y = value_y(s, series, v);
		LCD_FillRect(x, y, x, y);
	}
}

STATIC void climate_draw_column(const climate_state_t *s, int x) {
	static const unsigned colors[3] = { COLOR_PLATE, COLOR_TUBE, COLOR_RH };

	GUI_SetColor(0x000000);
	LCD_FillRect(x, s->top - 1, x, s->bottom);

	// faint grid every 10 degC and a tick at the grid spacing
	GUI_SetColor(COLOR_GRID);
	for (int t = 40; t <= 140; t += 20)
		climate_dash(s, TUBE, t, x, 3);
	if (x % s->columns_per_tick == 0)
		LCD_FillRect(x, s->bottom - 3, x, s->bottom);

	// tube setting and target RH dashed, Min Tube dotted
	GUI_SetColor(COLOR_TUBE_SET);
	climate_dash(s, TUBE, s->tube_set, x, 4);
	climate_dash(s, TUBE, s->min_tube, x, 3);
	GUI_SetColor(COLOR_RH_SET);
	climate_dash(s, RH, s->rh_set, x, 4);

	// plate, then RH, then the tube on top: 2 px lines joined to the
	// previous column
	for (int i = 0; i < 3; i++) {
		int series = i == 0 ? PLATE : i == 1 ? RH : TUBE;
		const uint8 *v = s->data[series];
		if (!v[x])
			continue;
		int y = value_y(s, series, v[x]);
		int y0 = x > 0 && v[x - 1] ? value_y(s, series, v[x - 1]) : y;
		GUI_SetColor(colors[series]);
		LCD_FillRect(x, min(y, y0), x, min(max(y, y0) + 1, (int)s->bottom));
	}
}

/* Samples a column every width / 240 of therapy time (15 s for an hour) for
 * the chart width, and redraws the whole chart on a new column or after a
 * repaint; a new night clears the chart. Columns are counted from the
 * therapy timer, so the chart starts at the start of therapy even when the
 * therapy screen was not shown then.
 *
 * The therapy screen, and with it this update, is gone while therapy is off,
 * so the stop is rarely seen here. A new night is the timer going back, or
 * a gap of 5 minutes since the last update: the night then starts now. A
 * Home hold or a new width starts the chart over from now.
 */
STATIC void climate_advance(climate_state_t *s) {
	if (*therapy_mode == MODE_OFF) {
		return;
	}
	unsigned therapy = *pap_timer;
	bool manual = s->reset;
	s->reset = 0;
	/* A new width changes what every column means: start the chart over. */
	unsigned width = chart_width_minutes();
	if (s->active && s->width && (unsigned)s->width != width)
		manual = true;
	s->width = width;
	unsigned tick_minutes = width <= 120 ? 10 : width <= 360 ? 30 : 60;
	s->columns_per_tick = max(1u, tick_minutes * CLIMATE_COLUMNS / width);

	bool gap = millisecond_timer_expired(s->seen, SESSION_GAP_MS);
	millisecond_timer_init(s->seen, 0);
	bool restarted = therapy < s->last_therapy;
	if (!s->active || restarted || manual || gap) {
		/* From zero after a restart, from now after a manual restart or
		 * after a gap (the timer may have counted on meanwhile), else
		 * from the timer's last value (zero after power-up).
		 */
		s->session_start = restarted ? 0 :
			(manual || gap) ? therapy : s->last_therapy;
		uint8 *p = &s->data[0][0];
		for (unsigned i = 0; i < sizeof(s->data); i++)
			p[i] = 0;
		s->active = 1;
		s->column = ~0u;
		s->generation++;
	}
	s->last_therapy = therapy;

	/* Setpoints are checked once a column, also when the chart is full. */
	unsigned column = (therapy - s->session_start) /
			  (width * (TICKS_PER_MINUTE / CLIMATE_COLUMNS));
	if (column != s->column) {
		s->column = column;
		climate_setpoints(s);
		if (column < CLIMATE_COLUMNS)
			climate_sample(s, column);
		s->generation++;
	}
}

/* The therapy task's worker pass: samples the chart with the screen off too. */
STATIC void climate_tick(therapy_worker *node) {
	climate_state_t *s = (climate_state_t *)node;
	s->alive++;
	climate_advance(s);
}

STATIC int climate_column(int *last_pos_x, bool only_if_new, int top, int bottom) {
	climate_state_t *s = climate_state();
	if (!s)
		return 0;
	if (*therapy_mode == MODE_OFF) {
		*last_pos_x = -1;
		return 0;
	}
	/* Sample here only if the worker pass is not running. */
	if (s->alive == s->alive_seen)
		climate_advance(s);
	s->alive_seen = s->alive;
	bool all = !only_if_new;
	if (top != s->top || bottom != s->bottom) {
		s->top = top;
		s->bottom = bottom;
		all = true;
	}
	if (s->generation != s->drawn) {
		s->drawn = s->generation;
		all = true;
	}
	unsigned column = s->column;
	if (!all)
		return 0;
	*last_pos_x = column;

	// Draw within the strip, outside the native widget's rectangle.
	unsigned * const color_ptr = (unsigned*)(gui_context + 60);
	short * const clip = (short*)(gui_context + 8);
	short * const xOff = (short*)(gui_context + 76);
	short * const yOff = (short*)(gui_context + 78);
	const short old_clip[4] = { clip[0], clip[1], clip[2], clip[3] };
	const short old_xOff = *xOff;
	const short old_yOff = *yOff;
	const unsigned old_color = *color_ptr;
	clip[0] = 0;
	clip[1] = top - 1;
	clip[2] = 239;
	clip[3] = bottom + 1;
	*xOff = 0;
	*yOff = 0;
	for (int x = 0; x < CLIMATE_COLUMNS; x++)
		climate_draw_column(s, x);
	clip[0] = old_clip[0];
	clip[1] = old_clip[1];
	clip[2] = old_clip[2];
	clip[3] = old_clip[3];
	*xOff = old_xOff;
	*yOff = old_yOff;
	*color_ptr = old_color;
	return 1;
}

/* The climate chart restart's hold time; the patcher registers it with the
 * same value. */
#define GRAPH_RESET_HOLD_MS 5000

extern const unsigned short therapy_screen_var_id;
extern void variable_set_by_id(int var_id, int value);

/* button_hooks calls this in the GUI task when Home has been held for 5 s.
 * During therapy with the climate chart it clears the chart and starts it
 * again from now; otherwise the hold keeps its stock behaviour.
 */
int MAIN graph_chart_reset(unsigned event, unsigned held_ms) {
	if (!graph_climate || *therapy_mode == MODE_OFF || !graph_enabled())
		return 0;
	climate_state_t *s = climate_state();
	if (!s)
		return 0;
	s->reset = 1;
	return 1;
}

/* Live flow and pressure trace: a sweep chart over the whole strip, about
 * 2 to 3 breaths wide. Flow is the blue curve with a dim fill to the zero line
 * in the middle; the commanded pressure is the green line on top, with its
 * lowest value on the zero line, so it rises where inhalation does. Each has
 * its own scale, chosen again each time the pen wraps to the left edge, so
 * small breaths and a small pressure swing still fill the strip. A start
 * begins at the left edge with fixed wide scales for the first sweep, and the
 * pressure scale also changes at once when the line would leave the strip
 * (the ramp). Columns not drawn yet since the start stay black.
 *
 * The therapy task samples one column per 50 ms into a buffer, so the curve
 * has no gaps when the screen redraws more slowly, and a repaint or a new
 * scale redraws the whole strip from the buffer.
 */
#define TRACE_COLUMNS 240
/* 50 ms a column, 12 s across: 2 to 3 breaths at 10 to 15 a minute. */
#define TRACE_TICKS_PER_COLUMN 5
/* Blank columns ahead of the pen. */
#define TRACE_GAP 8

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
	/* The Graph screen shows this trace instead of the climate chart. Not
	 * saved: every start of therapy begins on the flow trace.
	 */
	uint8 tall;
	/* Ramped pressure reference at the start in 0.1 cmH2O (0 until read),
	 * and whether the first sweep has been completed.
	 */
	uint8 p0, swept;
	/* Therapy timer at the start, so the first sweep begins at the left. */
	int start;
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
		if (p + 5 >= s->p0)
			low = min(low, p);
		high = max(high, p);
	}
	if (!n || low == 255)
		return;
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

STATIC void trace_tick(therapy_worker *node) {
	trace_state_t *s = (trace_state_t *)node;
	if (*therapy_mode == MODE_OFF) {
		s->running = 0;
		return;
	}
	if (!s->running) {
		/* A new start: forget the last night's curve, start at the left
		 * edge, and keep wide scales until the first sweep is full: the
		 * mask going on and the pressure rising would only make them jump.
		 */
		trace_zero(s->flow, sizeof(s->flow) + sizeof(s->pressure));
		s->running = 1;
		s->rescaled = 1;
		s->tall = 1;
		s->p0 = 0;
		s->swept = 0;
		s->start = *pap_timer;
		s->head = 0;
		s->flow_scale = 40;
		s->pressure_low = 0;
		s->pressure_span = 15;
	}
	const unsigned column = (unsigned)(*pap_timer - s->start) /
				TRACE_TICKS_PER_COLUMN % TRACE_COLUMNS;
	const bool wrapped = column < s->head;
	const bool fresh = column != s->head || !s->pressure[column];
	s->head = column;
	s->flow[column] = clamp((int)(*flow_compensated * 2.0f), -127, 127);
	/* 1 at least: 0 marks a column not drawn yet. */
	const int p = clamp((int)(p_command * 10.0f), 1, 255);
	s->pressure[column] = p;
	/* First sweep: the bottom edge is 0 cmH2O and the middle line the
	 * ramp's start pressure (EPAP without ramp), read once the therapy
	 * task has set it. The line then rises from the spin-up to the middle
	 * and the ramp carries it upwards. No rescale before the first wrap.
	 */
	if (!s->swept && !s->p0) {
		const int v = (int)(*cmd_epap_ramp * 10.0f);
		if (v >= 10) {
			s->p0 = min(v, 255);
			s->pressure_span = v / 10;
			s->pressure_low = s->pressure_span * 10;
			s->rescaled = 1;
		}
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
#define TRACE_FLOW 0xFF8800
#define TRACE_FLOW_FILL 0x552200
#define TRACE_PRESSURE 0x00FF88
#define TRACE_ZERO 0x404040
#define TRACE_GRID 0x303030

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

STATIC void trace_draw_column(const trace_state_t *s, int x) {
	const int mid = (s->top + s->bottom) / 2;
	const int quarter = (s->bottom - s->top) / 4;
	trace_run(x, s->top, s->bottom, 0x000000);
	// dotted lines at half the flow scale either way
	if ((x & 3) == 0) {
		trace_run(x, mid - quarter, mid - quarter, TRACE_GRID);
		trace_run(x, mid + quarter, mid + quarter, TRACE_GRID);
	}
	if (s->pressure[x])
		trace_run(x, trace_flow_y(s, x), mid, TRACE_FLOW_FILL);
	trace_run(x, mid, mid, TRACE_ZERO);
	/* Not drawn yet since the start. */
	if (!s->pressure[x])
		return;
	trace_line(x, trace_flow_y, s, 4, TRACE_FLOW);
	trace_line(x, trace_pressure_y, s, 2, TRACE_PRESSURE);
}

STATIC int graph_draw_column(int *last_pos_x, bool only_if_new, int top, int bottom) {
	/* The climate chart samples all night for the Graph screen, also
	 * while a +Graph screen shows this trace instead.
	 */
	if (graph_climate)
		climate_state();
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
		trace_draw_column(s, x);
		x = (x + 1) % TRACE_COLUMNS;
	}
	s->drawn = head;
	GUI_SetColor(0x000000);
	LCD_FillRect(head + 1, top, head + TRACE_GAP, bottom);

	clip[0] = old_clip[0];
	clip[1] = old_clip[1];
	clip[2] = old_clip[2];
	clip[3] = old_clip[3];
	*xOff = old_xOff;
	*yOff = old_yOff;
	*color_ptr = old_color;
	return 1;
}

/* button_hooks calls this in the GUI task when Home is let go after 2 s.
 * During therapy with the climate chart it steps the Therapy scr. setting
 * round three screens: Bar+Graph (the strip, which shows the flow trace),
 * Graph with the tall flow trace, and Graph with the tall climate chart.
 * Only Graph and Bar+Graph are the saved setting; a night on Graph starts
 * on the flow trace. A hold long enough for the restart below is left to it.
 */
int MAIN graph_view_switch(unsigned event, unsigned held_ms) {
	if (!graph_climate || *therapy_mode == MODE_OFF ||
	    held_ms >= GRAPH_RESET_HOLD_MS || therapy_screen_var_id == 0xffffu)
		return 0;
	trace_state_t *t = trace_state();
	if (therapy_screen_get_choice() != THERAPY_GRAPH) {
		if (t) {
			t->tall = 1;
			t->rescaled = 1;
		}
		variable_set_by_id(therapy_screen_var_id, THERAPY_GRAPH);
	} else if (t && t->tall) {
		/* Over the trace: redraw the whole chart on the next update. */
		t->tall = 0;
		climate_state_t *c = climate_state();
		if (c)
			c->drawn = c->generation - 1;
	} else {
		if (t)
			t->tall = 0;
		variable_set_by_id(therapy_screen_var_id, THERAPY_BAR_GRAPH);
	}
	return 1;
}

/* The Graph therapy screen: the climate chart from below the title bar to the
 * bottom divider, over the mode and pressure readouts and the pressure bar,
 * which are not drawn while it is shown. Without the climate chart it is the
 * Bar+Graph screen.
 */
#define TALL_TOP 74
#define TALL_BOTTOM 278

STATIC bool graph_tall(void) {
	return graph_climate && *therapy_mode != MODE_OFF &&
	       therapy_screen_get_choice() == THERAPY_GRAPH;
}

// Keep the pressure bar visible alongside the graph below it.
int MAIN graph_widget_draw(graph_widget_t *obj) {
	if (obj->data_page)
		return ((graph_draw_t)graph_draw_original)(obj);
	if (graph_tall()) {
		/* A repaint: redraw the chart on the next update, after the
		 * readouts and icons it covers have painted in this repaint.
		 */
		climate_state_t *s = climate_state();
		if (s)
			s->drawn = s->generation - 1;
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
		trace_state_t *t = trace_state();
		if (t && t->tall)
			graph_draw_column(&obj->last_pos_x, true, TALL_TOP,
					  TALL_BOTTOM);
		else
			climate_column(&obj->last_pos_x, true, TALL_TOP,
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

	// the Graph screen's chart covers the mode and pressure support text
	if (graph_tall())
		return;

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

	// the Graph screen's chart covers the pressure readouts
	if (graph_tall())
		return;

	if (fixed_string_changed(old_left, base + 0x10, sizeof(old_left)) ||
	    fixed_string_changed(old_right, base + 0x15, sizeof(old_right)))
		gui_method_fc104_setup_and_invalidate(
			saved_hwin, 6, 0x19, 0xd6, 0x2d);
}
