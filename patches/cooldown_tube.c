/* Heat the tube during the blower's drying run after therapy.
 *
 * When therapy stops with the humidifier on, the humidifier state machine
 * rests for 30 minutes (the same rest follows a standby Warm-up). The blower
 * keeps running to dry the tube, but every tick of the rest sets heater mode
 * 0xd0 and both heater duties to 0. The patcher points the end of that tick
 * here: the plate stays off, as stock, and the tube is driven toward its
 * Tube Temp setting, so the moving air carries the moisture out instead of
 * condensing in a cold tube.
 *
 * It heats the tube with or without airflow. After a standby Warm-up the rest
 * also lets the still steaming water cool, and a warm tube keeps that moisture
 * from condensing before therapy starts. Logs showed the flow sensor reading
 * at least 3 L/min in that rest too, so gating on flow only made it chance.
 * While air flows (at least 3 L/min, on the flow sensor therapy checks before
 * it heats the tube) the tube may take up to half power; without airflow
 * nothing cools it, so it gets less.
 *
 * The tube needs a detected, enabled tube heater, as in therapy. The mask
 * status that therapy also checks is skipped: the mask is off by now. The
 * duty is proportional (no integral, so no overshoot).
 * The setpoint comes from the stock getter directly, not through the inputs
 * vtable, so Humid Start (which hooks that slot) does not see the rest.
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
    u8 state, mode, pad[2];
    struct obj *sensors;
    struct obj *heater;
    struct obj *inputs;
    struct obj *unused;
    struct obj *plate_pi;
    struct obj *tube_pi;
};

enum {
    HEATER_MODE = 0x14 / 4,
    HEATER_DUTY = 0x1c / 4,
    SENSOR_TUBE = 0x18 / 4,
    /* Flow in L/s; therapy multiplies it by 60 and wants at least 8 L/min. */
    SENSOR_FLOW = 0x24 / 4,
    INPUT_TUBE_HEAT_ENABLED = 0x24 / 4,
    PI_RESET = 0x0c / 4,
    /* The heater mode the stock rest selects every tick. */
    REST_HEATER_MODE = 0xd0,
};

/* Least flow that counts as the blower drying the tube, L/min. Lower than
 * therapy's 8 so a slow drying run still counts. */
#define COOLDOWN_MIN_FLOW 3.0f
/* Tube duty limit (0..1) while air flows. */
#define COOLDOWN_TUBE_MAX_DUTY 0.5f
/* Tube duty limit (0..1) without airflow. */
#define COOLDOWN_TUBE_MAX_DUTY_STILL 0.3f
/* Tube duty per degC below its setpoint. */
#define COOLDOWN_TUBE_GAIN 0.25f

typedef float (*getf_t)(struct obj *);
typedef int (*geti_t)(struct obj *);
typedef void (*setmode_t)(struct obj *, int);
typedef void (*duty_t)(struct obj *, float plate, float tube);
typedef void (*reset_t)(struct obj *);

extern float climate_tube_setpoint_get(struct obj *inputs);

#define METHOD(o, slot, type) ((type)(o)->vptr[slot])

/* Replaces the end of the stock rest tick, which runs once per tick while the
 * state machine rests. Returns straight to the tick's caller.
 */
void start(struct rest *w)
{
    struct obj *sensors = w->sensors;
    struct obj *inputs = w->inputs;
    METHOD(w->heater, HEATER_MODE, setmode_t)(w->heater, REST_HEATER_MODE);
    float tube = 0.0f;
    if (METHOD(inputs, INPUT_TUBE_HEAT_ENABLED, geti_t)(inputs)) {
        float measured = METHOD(sensors, SENSOR_TUBE, getf_t)(sensors);
        float limit = METHOD(sensors, SENSOR_FLOW, getf_t)(sensors) * 60.0f >= COOLDOWN_MIN_FLOW ?
                      COOLDOWN_TUBE_MAX_DUTY : COOLDOWN_TUBE_MAX_DUTY_STILL;
        tube = (climate_tube_setpoint_get(inputs) - measured) * COOLDOWN_TUBE_GAIN;
        if (tube > limit)
            tube = limit;
        /* Also catches NaN from a failed tube sensor: the stock duty
         * function would turn NaN into full power. */
        if (!(tube >= 0.0f))
            tube = 0.0f;
    }
    /* Therapy's tube controller starts fresh after the rest. */
    METHOD(w->tube_pi, PI_RESET, reset_t)(w->tube_pi);
    METHOD(w->heater, HEATER_DUTY, duty_t)(w->heater, 0.0f, tube);
}
