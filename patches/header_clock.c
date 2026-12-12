/* Replace Home and on-therapy page titles with the device time, or with a
 * climate readout on Home and the therapy pages. With the Warm-up Timer on,
 * Home also shows a small alarm clock after its title.
 */
#include "s10_vars.h"

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;

#define CLOCK_HIDDEN 0xfffu
/* Clock values stay below 24 << 6; climate values are a flagged checksum. */
#define CLIMATE_FLAG 0x800u
#define TITLE_LEN 24
#define TEMP_LEN 8

/* ZML numbers the four therapy pages consecutively on both families. */
#if defined(CDX_VER_0204) || defined(CDX_VER_0205)
#define THERAPY_PAGE_FIRST 9
#else
#define THERAPY_PAGE_FIRST 8
#define HEADER_CLIMATE 1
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
#define HEADER_CHOICE_CLIMATE 2
extern const u8 header_climate_enabled;
extern const u8 header_climate_always;
extern const u8 header_climate_decimal;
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
/* The icon takes the theme's title colour, the one the palette patch edits. */
extern void GUI_SetColor(unsigned color);
extern const unsigned *gui_theme_get(void);   /* word 0: title colour */
extern unsigned char *gui_context;            /* +0x30: current colour */

#define TIMER_OFF 48u
#define ICON_SIZE 13
#define ICON_GAP 4
/* Top of the icon in the 33-pixel header: level with the title's capitals. */
#define ICON_TOP 9
/* Room for title, gap and icon: the title starts at x=10 and the stock
 * humidifier icon at about x=192. A wider title shows no icon rather than
 * touching it. */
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

#ifdef HEADER_CLIMATE
#include "humidity_model.h"

/* Display temperature in tenths from a raw degC * 10 value, rounded to whole
 * degrees unless the decimal is shown.
 */
static int display_temp(int raw, int fahrenheit, int decimal)
{
    if (fahrenheit)
        raw = (raw * 9 + (raw < 0 ? -2 : 2)) / 5 + 320;
    if (!decimal)
        raw = (raw + (raw < 0 ? -5 : 5)) / 10 * 10;
    return raw;
}

static void temp_text(char *buffer, int tenths, int decimal)
{
    const char *sign = tenths < 0 ? "-" : "";
    if (tenths < 0)
        tenths = -tenths;
    if (decimal)
        snprintf(buffer, TEMP_LEN, "%s%d.%d", sign, tenths / 10, tenths % 10);
    else
        snprintf(buffer, TEMP_LEN, "%s%d", sign, tenths / 10);
}

/* Tube and plate temperatures and the estimated RH at the tube temperature,
 * using the same chamber estimate as humid_start (humidity_model.h): the room
 * air plus the smaller of the plate and heater-power bounds on the moisture
 * the chamber adds. With the end cap fitted the plate shows "--" and counts
 * as room temperature, so the chamber adds nothing and the RH is the room air
 * at the tube temperature. plate_decimal is off while Home shows the timer
 * icon, so the decimal readout still leaves it room.
 */
static u16 current_climate(char *text, int plate_decimal)
{
    int humidifier = variable_get_by_id(VAR_ID_HUM);
    int tube_present = variable_get_by_id(VAR_ID_HTB);
    int fahrenheit = variable_get_by_id(VAR_ID_TMU);
    int ambient_raw = variable_get_by_id(VAR_ID_HAT);
    int plate_raw = humidifier ? variable_get_by_id(VAR_ID_HPT) : ambient_raw;
    int tube_raw = tube_present ? variable_get_by_id(VAR_ID_HTT) : ambient_raw;

    struct humidity_coeffs coeffs;
    humidity_coeffs_read(&coeffs);
    float outlet = humidity_outlet(&coeffs,
                                   plate_raw * 0.1f, ambient_raw * 0.1f,
                                   variable_get_by_id(VAR_ID_HAH) * 0.001f,
                                   variable_get_by_id(VAR_ID_PPA) * 0.01f,
                                   variable_get_by_id(VAR_ID_AFL) * 0.01f,
                                   HUMIDITY_PLATE_COUPLING);
    int rh = (int)(100.0f * outlet / ah_sat(tube_raw * 0.1f) + 0.5f);
    if (rh < 0)
        rh = 0;

    int tube = display_temp(tube_raw, fahrenheit, header_climate_decimal);
    int plate = display_temp(plate_raw, fahrenheit, plate_decimal);
    if (text) {
        char tube_text[TEMP_LEN], plate_text[TEMP_LEN];
        temp_text(tube_text, tube, header_climate_decimal);
        temp_text(plate_text, plate, plate_decimal);
        snprintf(text, TITLE_LEN, "%s\xc2\xb0 %s\xc2\xb0 %d%%",
                 tube_present ? tube_text : "--",
                 humidifier ? plate_text : "--", rh);
    }
    unsigned sum = ((unsigned)tube * 31u + (unsigned)plate * 7u + (unsigned)rh +
                    (tube_present ? 0x400u : 0u)) & 0x7ffu;
    return CLIMATE_FLAG | (sum == 0x7ffu ? 0u : sum);
}
#endif

/* Returns the title value for this page and formats it when text is set. */
static u16 current_title(const struct root_screen *root, char *text)
{
    unsigned page = variable_get_by_id(VAR_ID_ZML);
    int home = page == 0 && root->title == 0;
    int therapy = page >= THERAPY_PAGE_FIRST && page < THERAPY_PAGE_FIRST + 4 &&
                  (root->title == 7 || root->title == 8);
#ifdef HEADER_CLIMATE
    /* Header setting: 0 Off, 1 Clock, 2 Climate. No setting: climate. */
    if ((home || therapy || header_climate_always) && header_climate_enabled &&
            (header_clock_var_id == 0xffffu ||
             variable_get_by_id(header_clock_var_id) == HEADER_CHOICE_CLIMATE)) {
        u16 climate = current_climate(text, header_climate_decimal && !root->timer_icon);
        if (climate != CLOCK_HIDDEN)
            return climate;
    }
#endif
    if (!(home || therapy))
        return CLOCK_HIDDEN;
    if (header_clock_var_id != 0xffffu &&
            !variable_get_by_id(header_clock_var_id))
        return CLOCK_HIDDEN;

    unsigned time = variable_get_by_id(VAR_ID_TIC);
    unsigned hour = (time >> 16) & 0xff;
    unsigned minute = (time >> 8) & 0xff;
    if (hour >= 24 || minute >= 60)
        return CLOCK_HIDDEN;
    if (text)
        snprintf(text, 6, "%02u:%02u", hour, minute);
    return (hour << 6) | minute;
}

/* Only the first title draw call is hooked; page numbers and icons stay stock. */
void start(const char *text, int x, int y)
{
    struct root_screen *root = gui_root_screen_get();
    char title[TITLE_LEN];
    root->clock_time = current_title(root, title);
    if (root->clock_time != CLOCK_HIDDEN)
        text = title;
#ifdef TIMER_ICON
    /* header_clock_update keeps timer_icon current. Drawn before the title,
     * while the paint's colour and clip are still its own. */
    if (root->timer_icon) {
        int width = gui_get_string_width(text);
        if (width + ICON_GAP + ICON_SIZE <= ICON_ROOM)
            timer_icon_draw(x + width + ICON_GAP);
    }
#endif
    gui_disp_string_at_utf8(text, x, y);
}

#ifdef HEADER_CLIMATE
/* The page counter ("1/3") drawn after the title: left out beside the climate
 * readout, which needs the room. The title draw above runs first.
 */
void header_climate_page_draw(const char *text, int x, int y)
{
    struct root_screen *root = gui_root_screen_get();
    if (root->clock_time != CLOCK_HIDDEN && (root->clock_time & CLIMATE_FLAG))
        return;
    gui_disp_string_at_utf8(text, x, y);
}
#endif

int header_clock_title_width(const char *text)
{
    struct root_screen *root = gui_root_screen_get();
    char title[TITLE_LEN];
    if (root->clock_time != CLOCK_HIDDEN &&
            current_title(root, title) != CLOCK_HIDDEN)
        text = title;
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
#ifdef TIMER_ICON
    int icon = timer_icon_shown(root);
    int changed_icon = icon != root->timer_icon;
    root->timer_icon = icon;
#else
    int changed_icon = 0;
#endif
    /* The climate value includes the plate decimal the icon turns off. */
    u16 value = current_title(root, 0);
    if (value != root->clock_time || changed_icon) {
        const short rect[4] = {0, 0, 239, 32};
        root->clock_time = value;
        WM_InvalidateRect(root->window, rect);
    }
}
