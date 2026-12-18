/* Heat the tube during the blower's drying run after therapy.
 *
 * When therapy stops with the humidifier on, the humidifier state machine
 * rests for 30 minutes (the same rest follows a standby Warm-up). The blower
 * keeps running to dry the tube, but every tick of the rest sets heater mode
 * 0xd0 and both heater duties to 0. The patcher points the end of that tick
 * here: the plate stays off, as stock, and while air flows (at least
 * 3 L/min, on the flow sensor therapy checks before it heats the tube: BFF,
 * blower flow filtered, live also outside therapy) the tube is driven toward
 * its Tube Temp setting, so the moving air carries the moisture out instead
 * of condensing in a cold tube. The same rest follows a standby Warm-up, and
 * the blower runs there too: logs show the tube heating in it. (In a rest
 * BFF read about 25 L/min with an open tube.)
 *
 * The tube needs a detected, enabled tube heater, as in therapy. The mask
 * status that therapy also checks is skipped: the mask is off by now. The
 * duty is proportional (no integral, so no overshoot) and at most half power.
 * The setpoint comes from the stock getter directly, not through the inputs
 * vtable, so Humid Start (which hooks that slot) does not see the rest.
 *
 * With the end cap in (no humidifier attached, which the End Cap patch lets
 * the rest run through) and the tube heated, the tube is dry sooner and no
 * moisture is added, so the rest ends after 15 minutes instead of 30: the
 * tick asks the stock timer whether 15 minutes are up and, if so, takes the
 * same exit as the stock timeout (state 2, then Standby). With the tub in the
 * rest runs its full 30 minutes, as the blower then also protects the motor.
 *
 * A Home hold during the rest (with Warm-up's Home hold) switches the tube
 * off until the rest ends; the rest then runs its full 30 minutes.
 *
 * Every tick also resets therapy's tube controller, as Warm-up does. Therapy
 * restarted from the rest otherwise picked up the controller's old state: the
 * tube stayed at 0 % for about 4 minutes and then crept up, where therapy
 * started after a Warm-up heats it within seconds.
 */

typedef unsigned char u8;

struct obj {
    void *const *vptr;
};

/* The humidifier state machine (SX567-0401: climate controller + 0xc8). */
struct rest {
    /* tube_off: a padding byte stock never touches. The Warm-up payload's
     * Home hold sets it to switch the tube off for this rest and clears it
     * when the rest ends. */
    u8 state, mode, pad, tube_off;
    struct obj *sensors;
    struct obj *heater;
    struct obj *inputs;
    struct obj *unused;
    struct obj *plate_pi;
    struct obj *tube_pi;
    struct obj *unused2;
    struct obj *timer;
};

enum {
    HEATER_MODE = 0x14 / 4,
    HEATER_DUTY = 0x1c / 4,
    SENSOR_TUBE = 0x18 / 4,
    /* Flow in L/s; therapy multiplies it by 60 and wants at least 8 L/min. */
    SENSOR_FLOW = 0x24 / 4,
    INPUT_HUMIDIFIER_ATTACHED = 0x20 / 4,
    INPUT_TUBE_HEAT_ENABLED = 0x24 / 4,
    /* timer slot 3: has this many milliseconds elapsed since the state began */
    TIMER_ELAPSED = 0x0c / 4,
    /* State the stock rest switches to when its 30 minutes are up. */
    REST_DONE_STATE = 2,
    PI_RESET = 0x0c / 4,
    /* The heater mode the stock rest selects every tick. */
    REST_HEATER_MODE = 0xd0,
};

/* Least flow that counts as the blower drying the tube, L/min. Lower than
 * therapy's 8 so a slow drying run still counts. */
#define COOLDOWN_MIN_FLOW 3.0f
/* Rest length with the end cap in and the tube heated, ms. */
#define COOLDOWN_ENDCAP_REST_MS 900000
/* Tube duty limit (0..1). */
#define COOLDOWN_TUBE_MAX_DUTY 0.5f
/* Tube duty per degC below its setpoint. */
#define COOLDOWN_TUBE_GAIN 0.25f

typedef float (*getf_t)(struct obj *);
typedef int (*geti_t)(struct obj *);
typedef void (*setmode_t)(struct obj *, int);
typedef void (*duty_t)(struct obj *, float plate, float tube);
typedef void (*reset_t)(struct obj *);
typedef int (*elapsed_t)(struct obj *, unsigned ms);

extern float climate_tube_setpoint_get(struct obj *inputs);
/* The state machine's state change (the stock rest ends through it). */
extern void humidifier_rest_set_state(struct rest *w, int state);

#define METHOD(o, slot, type) ((type)(o)->vptr[slot])

/* Replaces the end of the stock rest tick, which runs once per tick while the
 * state machine rests. Returns straight to the tick's caller.
 */
void start(struct rest *w)
{
    struct obj *sensors = w->sensors;
    struct obj *inputs = w->inputs;
    int tube_heat = METHOD(inputs, INPUT_TUBE_HEAT_ENABLED, geti_t)(inputs) && !w->tube_off;
    if (tube_heat && !METHOD(inputs, INPUT_HUMIDIFIER_ATTACHED, geti_t)(inputs) &&
            METHOD(w->timer, TIMER_ELAPSED, elapsed_t)(w->timer, COOLDOWN_ENDCAP_REST_MS)) {
        humidifier_rest_set_state(w, REST_DONE_STATE);
        return;
    }
    METHOD(w->heater, HEATER_MODE, setmode_t)(w->heater, REST_HEATER_MODE);
    float tube = 0.0f;
    if (tube_heat &&
            METHOD(sensors, SENSOR_FLOW, getf_t)(sensors) * 60.0f >= COOLDOWN_MIN_FLOW) {
        float measured = METHOD(sensors, SENSOR_TUBE, getf_t)(sensors);
        tube = (climate_tube_setpoint_get(inputs) - measured) * COOLDOWN_TUBE_GAIN;
        if (tube > COOLDOWN_TUBE_MAX_DUTY)
            tube = COOLDOWN_TUBE_MAX_DUTY;
        /* Also catches NaN from a failed tube sensor: the stock duty
         * function would turn NaN into full power. */
        if (!(tube >= 0.0f))
            tube = 0.0f;
    }
    /* Therapy's tube controller starts fresh after the rest. */
    METHOD(w->tube_pi, PI_RESET, reset_t)(w->tube_pi);
    METHOD(w->heater, HEATER_DUTY, duty_t)(w->heater, 0.0f, tube);
}
