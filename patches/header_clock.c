/* Replace Home and on-therapy page titles with the device time. With the
 * Warm-up Timer on, Home also shows a small alarm clock after its title.
 */
#include "s10_vars.h"

typedef unsigned short u16;
typedef unsigned int u32;

#define CLOCK_HIDDEN 0xfffu

/* ZML numbers the four therapy pages consecutively on both families. */
#if defined(CDX_VER_0204) || defined(CDX_VER_0205)
#define THERAPY_PAGE_FIRST 9
#else
#define THERAPY_PAGE_FIRST 8
#define TIMER_ICON 1
#endif

struct root_screen {
    u32 methods;
    u32 window_methods;
    u32 window;
    short title;
    /* Stock leaves the two alignment bytes after title unused. */
    u16 clock_time : 12;
    u16 clock_update_count : 3;
    u16 timer_icon : 1;
};

extern const u16 header_clock_var_id;
extern int variable_get_by_id(int var_id);
extern struct root_screen *gui_root_screen_get(void);
extern struct root_screen *gui_root_screen_init(struct root_screen *root);
extern void gui_root_screen_layout_right_widgets(struct root_screen *root, int changed);
extern void gui_disp_string_at_utf8(const char *text, int x, int y);
extern int gui_get_string_width(const char *text);
extern void WM_InvalidateRect(u32 window, const short *rect);
extern int snprintf(char *buffer, unsigned size, const char *format, ...);

#ifdef TIMER_ICON
/* The Warm-up Timer row, 0xffff without one: 48 is Off, 0..96 the times. */
extern const u16 header_warmup_timer_var_id;
/* Window coordinates; clips to the window's visible parts. Not the
 * function next to GUI_Clear: that one is GUI_ClearRect (draw mode REV), which
 * fills in the background colour. */
extern void GUI_FillRect(int x0, int y0, int x1, int y1);
/* The root paint sets the title colour through the text renderer only; the
 * fill colour is whatever was drawn last (usually black), so set it here. */
extern void GUI_SetColor(unsigned color);
extern const unsigned *gui_theme_get(void);   /* word 0: title colour */
extern unsigned char *gui_context;            /* +0x30: current colour */

#define TIMER_OFF 48u
#define ICON_SIZE 13
#define ICON_GAP 4
/* Top of the icon in the 33-pixel header: level with the title's capitals. */
#define ICON_TOP 9
/* Room for title, gap and icon: the title starts at x=10 and the stock
 * humidifier icon at about x=192. A wider title (.1 climate at 100 %) shows
 * no icon rather than touching it. */
#define ICON_ROOM 181

/* 13x13 alarm clock, bit 12 is the left column. */
static const u16 timer_icon_rows[ICON_SIZE] = {
    0x0c06, 0x1df7, 0x1a0b, 0x0444, 0x0842, 0x0842, 0x0872,
    0x0802, 0x0802, 0x0404, 0x060c, 0x01f0, 0x0404,
};

static int timer_icon_shown(const struct root_screen *root)
{
    if (header_warmup_timer_var_id == 0xffffu || root->title != 0 ||
            variable_get_by_id(VAR_ID_ZML) != 0)
        return 0;
    unsigned timer = variable_get_by_id(header_warmup_timer_var_id);
    return timer <= 2 * TIMER_OFF && timer != TIMER_OFF;
}

/* Drawn in the theme's title colour, right after the title text, one run of
 * set pixels at a time. */
static void timer_icon_draw(int x)
{
    unsigned old = *(unsigned *)(gui_context + 0x30);
    GUI_SetColor(*gui_theme_get());
    for (int row = 0; row < ICON_SIZE; ++row) {
        unsigned bits = timer_icon_rows[row];
        for (int col = 0; col < ICON_SIZE; ++col) {
            if (!(bits & (0x1000u >> col)))
                continue;
            int end = col;
            while (end + 1 < ICON_SIZE && (bits & (0x1000u >> (end + 1))))
                ++end;
            GUI_FillRect(x + col, ICON_TOP + row, x + end, ICON_TOP + row);
            col = end;
        }
    }
    GUI_SetColor(old);
}
#endif

static u16 current_clock(const struct root_screen *root)
{
    if (header_clock_var_id != 0xffffu &&
            !variable_get_by_id(header_clock_var_id))
        return CLOCK_HIDDEN;

    unsigned page = variable_get_by_id(VAR_ID_ZML);
    if (!((page == 0 && root->title == 0) ||
          (page >= THERAPY_PAGE_FIRST && page < THERAPY_PAGE_FIRST + 4 &&
           (root->title == 7 || root->title == 8))))
        return CLOCK_HIDDEN;

    unsigned time = variable_get_by_id(VAR_ID_TIC);
    unsigned hour = (time >> 16) & 0xff;
    unsigned minute = (time >> 8) & 0xff;
    if (hour >= 24 || minute >= 60)
        return CLOCK_HIDDEN;
    return (hour << 6) | minute;
}

static void format_clock(char *text, unsigned time)
{
    snprintf(text, 6, "%02u:%02u", time >> 6, time & 0x3f);
}

/* Only the first title draw call is hooked; page numbers and icons stay stock. */
void start(const char *text, int x, int y)
{
    struct root_screen *root = gui_root_screen_get();
    char clock[6];
    root->clock_time = current_clock(root);
    if (root->clock_time != CLOCK_HIDDEN) {
        format_clock(clock, root->clock_time);
        text = clock;
    }
#ifdef TIMER_ICON
    /* header_clock_update keeps timer_icon current. Drawn before the title:
     * the text renderer leaves the colour at its last blended shade and the
     * clip at the text, so anything after it comes out black and cut off. */
    if (root->timer_icon) {
        int width = gui_get_string_width(text);
        if (width + ICON_GAP + ICON_SIZE <= ICON_ROOM)
            timer_icon_draw(x + width + ICON_GAP);
    }
#endif
    gui_disp_string_at_utf8(text, x, y);
}

int header_clock_title_width(const char *text)
{
    struct root_screen *root = gui_root_screen_get();
    char clock[6];
    if (root->clock_time != CLOCK_HIDDEN) {
        format_clock(clock, root->clock_time);
        text = clock;
    }
    return gui_get_string_width(text);
}

struct root_screen *header_clock_init(struct root_screen *root)
{
    gui_root_screen_init(root);
    root->clock_time = CLOCK_HIDDEN;
    root->clock_update_count = 0;
    root->timer_icon = 0;
    return root;
}

void header_clock_update(struct root_screen *root, int changed)
{
    gui_root_screen_layout_right_widgets(root, changed);
    /* Every 8th update: the 3-bit count wraps to 0. */
    if (++root->clock_update_count)
        return;
    u16 time = current_clock(root);
    int changed_title = time != root->clock_time;
#ifdef TIMER_ICON
    int icon = timer_icon_shown(root);
    changed_title |= icon != root->timer_icon;
    root->timer_icon = icon;
#endif
    if (changed_title) {
        const short rect[4] = {0, 0, 239, 32};
        root->clock_time = time;
        WM_InvalidateRect(root->window, rect);
    }
}
