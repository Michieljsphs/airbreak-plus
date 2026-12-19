/* Stock standby Warm-up with an automatic plate temperature and a heated tube.
 *
 * Stock Warm-up heats the humidifier plate toward a fixed 40 degC (full power
 * until the plate is near it, then holding it) and keeps the tube heater off.
 * The patcher points the stock Warm-up tick at start(), which does the same
 * plate step with warmup_temp_auto() as the setpoint. It also heats the
 * tube to its Tube Temp
 * setpoint, so moist air from the warm water does not condense in a cold tube
 * before therapy starts.
 *
 * The tube needs a detected, enabled tube heater, as in therapy.
 * Therapy also needs the mask status clear (it reads 1 in
 * standby, which blocked the tube here) and at least 8 L/min of flow; Warm-up
 * skips both. The blower runs during Warm-up (about 25 L/min with an open
 * tube). The tube gets a proportional duty (no integral, so no overshoot), at
 * most half power, toward its Tube Temp with what the plate leaves over.
 *
 * The plate aims for its target at once, so the water heats as fast as it
 * can, but it gets ahead of the tube: the air then carries more moisture
 * than the cooler tube holds, and condenses. So the tube also has a claim the
 * plate must give way to: the duty toward the temperature at which the air
 * leaving the chamber is saturated (Humid Start's model, plate bound only),
 * never above Tube Temp. Saturation, not Target RH: the claim only prevents
 * condensation, and Target RH (up to 110 %) would allow it or (below 100 %)
 * take power from the water for nothing. While the air is dry enough that
 * claim is zero and the plate has all the power it wants. The setpoint comes from the stock
 * getter directly, not through the inputs vtable, so Humid Start (which hooks
 * that slot) does not see Warm-up.
 */
#include "s10_vars.h"
#include "humidity_model.h"

typedef unsigned char u8;

struct obj {
    void *const *vptr;
};

/* The heater output. Stock 0x080D2F1A splits budget_percent (default 100,
 * set from the humidifier power limit) between plate and tube. */
struct heater {
    void *const *vptr;
    int unknown[2];
    int budget_percent;
};

/* The humidifier state machine (SX567-0401: climate controller + 0xc8). */
struct warmup {
    /* mode: 1 standby, 2 therapy. timer_fired and tube_off are padding bytes
     * stock never touches (its constructor and methods use only state and
     * mode). tube_off: a Home hold switched the tube off for this rest; the
     * Cooldown Tube payload reads it at the same offset. */
    u8 state, mode, timer_fired, tube_off;
    struct obj *sensors;
    struct heater *heater;
    struct obj *inputs;
    struct obj *unused;
    struct obj *plate_pi;
    struct obj *tube_pi;
};

enum {
    HEATER_MODE = 0x14 / 4,
    HEATER_DUTY = 0x1c / 4,
    SENSOR_PLATE = 0x0c / 4,
    SENSOR_TUBE = 0x18 / 4,
    INPUT_HUMIDIFIER_ACTIVE = 0x20 / 4,
    INPUT_TUBE_HEAT_ENABLED = 0x24 / 4,
    SENSOR_AMBIENT_T = 0x10 / 4,
    SENSOR_AMBIENT_RH = 0x14 / 4,
    INPUT_CLIMATE_MODE = 0x34 / 4,
    INPUT_TARGET_RH = 0x44 / 4,
    /* Climate Auto with Tube Temp set to a number. */
    CLIMATE_AUTO_TUBE_NUMBER = 1,
    PI_RESET = 0x0c / 4,
    PI_STEP = 0x14 / 4,
    /* The heater mode stock Warm-up selects every tick. */
    WARMUP_HEATER_MODE = 0xd0,
    WARMUP_TEMP_MIN = 40,
    WARMUP_TEMP_MAX = 65,
    MODE_STANDBY = 1,
    /* State machine state of the rest (the drying blow after therapy or
     * Warm-up). */
    STATE_REST = 4,
    /* Warm-up Timer row: 0..47 = 12:00..23:45, 48 = Off, 49..96 = 00:00..11:45. */
    TIMER_OFF = 48,
    /* 22:00, used when a Home hold switches the timer on without a kept time. */
    TIMER_DEFAULT = 40,
    /* The kept time is saved with this added, so a value a reclaimed slot still
     * holds from its stock use (0 or 1) is not taken for 12:00. */
    TIMER_KEPT = 0x80,
    /* What a Home hold writes into the hand-over slot. Not 0 or 1, which a
     * reclaimed slot may still hold from its stock use, and not a kept
     * Warm-up Timer time (0x80 and up). */
    HOLD_REQUEST = 2,
    /* The humidifier state machine inside the climate controller. */
    CONTROLLER_WARMUP = 0xc8,
};

typedef float (*getf_t)(struct obj *);
typedef int (*geti_t)(struct obj *);
typedef void (*setmode_t)(void *, int);
typedef float (*pi_step_t)(struct obj *, float setpoint, float measured);
typedef void (*reset_t)(struct obj *);
typedef void (*duty_t)(void *, float plate, float tube);

extern int variable_get_by_id(int var_id);
extern void variable_set_by_id(int var_id, int value);
extern float climate_tube_setpoint_get(struct obj *inputs);
extern float climate_reference_temperature_get(struct obj *sensors);
extern const unsigned short warmup_timer_var_id;
extern void (*const warmup_update_original)(void *controller);
extern const unsigned short warmup_hold_var_id;
extern const unsigned short warmup_last_var_id;
extern int ivars[];   /* ivars[0x6f]: therapy mode, 0 when therapy is off */
extern int (*const warmup_blink)(int once);

/* Tube duty limit in Warm-up (0..1). */
#define WARMUP_TUBE_MAX_DUTY 0.5f
/* Tube duty per degC below its setpoint in Warm-up. A held tube needs about
 * 25-30 %, so it settles about 0.5 degC below the setpoint (0.25 left 1 degC). */
#define WARMUP_TUBE_GAIN 0.5f

#define METHOD(o, slot, type) ((type)(o)->vptr[slot])

/* Auto: the plate's rise over the room that gives the needed moisture, as a
 * multiple of the rise of the moisture's own saturation temperature. Chosen
 * so a 30 degC tube at 100 % RH in a 22 degC, 50 % room gives 65 degC, the
 * plate a test device settles at in therapy. */
#define WARMUP_AUTO_PLATE_SCALE (1.0f / 0.306f)
/* Room temperature Auto assumes for the plate's heat loss: the ambient
 * sensor sits in the housing and reads warm once the device has run, and the
 * plate target moves only about 0.5 degC per degC of room. */
#define WARMUP_AUTO_ROOM_T 20.0f

/* Auto plate target, degC: the plate temperature at which the chamber adds
 * the moisture the target RH needs at the tube reference temperature, from
 * the room's moisture and an assumed room temperature (the plate bound of humidity_model.h,
 * scaled to therapy). The reference is the Tube Temp setting, or with Tube
 * Temp Auto the stock table value for the humidity level. Kept to 40-65 degC;
 * a failed sensor (NaN) gives 40.
 */
static __attribute__((noinline)) float warmup_temp_auto(struct warmup *w)
{
    struct obj *sensors = w->sensors, *inputs = w->inputs;
    float tube = METHOD(inputs, INPUT_CLIMATE_MODE, geti_t)(inputs) == CLIMATE_AUTO_TUBE_NUMBER ?
                 climate_tube_setpoint_get(inputs) : climate_reference_temperature_get(sensors);
    /* The room's moisture, RH x saturation at the sensor's own temperature,
     * stays right while the housing warms the sensor. */
    float room_ah = METHOD(sensors, SENSOR_AMBIENT_RH, getf_t)(sensors) *
                    ah_sat(METHOD(sensors, SENSOR_AMBIENT_T, getf_t)(sensors));
    /* The room's saturation humidity plus what the air still needs. */
    float ah = METHOD(inputs, INPUT_TARGET_RH, getf_t)(inputs) * ah_sat(tube) +
               ah_sat(WARMUP_AUTO_ROOM_T) - room_ah;
    float dew = humidity_model_temperature(ah, 1.0f, WARMUP_AUTO_ROOM_T, 100.0f);
    float plate = WARMUP_AUTO_ROOM_T + (dew - WARMUP_AUTO_ROOM_T) * WARMUP_AUTO_PLATE_SCALE;
    if (!(plate >= WARMUP_TEMP_MIN))
        plate = WARMUP_TEMP_MIN;
    if (plate > WARMUP_TEMP_MAX)
        plate = WARMUP_TEMP_MAX;
    return plate;
}

/* Replaces the stock Warm-up tick, which runs once per second while warming
 * and holding.
 */
void start(struct warmup *w)
{
    struct obj *sensors = w->sensors;
    struct obj *inputs = w->inputs;
    METHOD(w->heater, HEATER_MODE, setmode_t)(w->heater, WARMUP_HEATER_MODE);
    float plate = METHOD(w->plate_pi, PI_STEP, pi_step_t)(
        w->plate_pi, warmup_temp_auto(w), METHOD(sensors, SENSOR_PLATE, getf_t)(sensors));
    float tube = 0.0f;
    float budget = w->heater->budget_percent * 0.01f;
    if (METHOD(inputs, INPUT_TUBE_HEAT_ENABLED, geti_t)(inputs)) {
        float measured = METHOD(sensors, SENSOR_TUBE, getf_t)(sensors);
        float set = climate_tube_setpoint_get(inputs);
        float ambient = METHOD(sensors, SENSOR_AMBIENT_T, getf_t)(sensors);
        /* The air leaving the chamber, and the tube temperature at which it
         * is saturated, no higher than the setting. */
        float room = METHOD(sensors, SENSOR_AMBIENT_RH, getf_t)(sensors) * ah_sat(ambient);
        float added = ah_sat(ambient + HUMIDITY_PLATE_COUPLING *
                             (METHOD(sensors, SENSOR_PLATE, getf_t)(sensors) - ambient)) -
                      ah_sat(ambient);
        if (added < 0.0f)
            added = 0.0f;
        float needed = humidity_model_temperature(
            room + added, 1.0f, 16.0f, set);
        /* Proportional only: the stock PI winds up behind the caps below
         * and then overshoots the setpoint. */
        tube = (set - measured) * WARMUP_TUBE_GAIN;
        /* Toward the setting the tube gets what the plate leaves over;
         * toward the needed temperature the plate gives way. */
        float spare = budget - plate;
        float claim = (needed - measured) * WARMUP_TUBE_GAIN;
        if (spare < claim)
            spare = claim;
        if (tube > spare)
            tube = spare;
        if (tube > WARMUP_TUBE_MAX_DUTY)
            tube = WARMUP_TUBE_MAX_DUTY;
        /* Also catches NaN from a failed sensor: the stock duty function
         * would turn NaN into full power. */
        if (!(tube >= 0.0f))
            tube = 0.0f;
    }
    if (plate > budget - tube)
        plate = budget - tube;
    /* Therapy's tube controller starts fresh after Warm-up. */
    METHOD(w->tube_pi, PI_RESET, reset_t)(w->tube_pi);
    METHOD(w->heater, HEATER_DUTY, duty_t)(w->heater, plate, tube);
}

/* Runs in front of the climate controller's update, which runs all the time.
 * Once a day, when the device clock reaches the Warm-up Timer time, it starts
 * the stock Warm-up the way Run Warmup does: in standby, with the humidifier
 * present, and only if Warm-up is not already running.
 */
void warmup_timer_update(void *controller)
{
    struct warmup *w = (struct warmup *)((u8 *)controller + CONTROLLER_WARMUP);
    unsigned timer = warmup_timer_var_id == 0xffffu ? TIMER_OFF
                                                    : (unsigned)variable_get_by_id(warmup_timer_var_id);
    if (timer != TIMER_OFF) {
        unsigned quarter = timer < TIMER_OFF ? timer + TIMER_OFF : timer - TIMER_OFF - 1;
        unsigned time = variable_get_by_id(VAR_ID_TIC);
        unsigned now = ((time >> 16) & 0xff) * 60 + ((time >> 8) & 0xff);
        if (now != quarter * 15) {
            w->timer_fired = 0;
        } else if (!w->timer_fired) {
            w->timer_fired = 1;
            if (w->mode == MODE_STANDBY &&
                    METHOD(w->inputs, INPUT_HUMIDIFIER_ACTIVE, geti_t)(w->inputs) &&
                    !variable_get_by_id(VAR_ID_WUP))
                variable_set_by_id(VAR_ID_WUP, 1);
        }
    }
    /* A Home hold outside therapy, handed over from the GUI task. In the
     * rest it switches the tube off until the rest ends (two blinks).
     * Otherwise it switches the Warm-up Timer off, keeping its time in a
     * hidden saved slot, or back on at that time (22:00 without a valid
     * one): one blink for on, two for off. */
    if (warmup_hold_var_id != 0xffffu) {
        unsigned request = (unsigned)variable_get_by_id(warmup_hold_var_id);
        if (request) {
            variable_set_by_id(warmup_hold_var_id, 0);
            int on = -1;
            if (request != HOLD_REQUEST) {
                /* A value left in the slot from before: drop it. */
            } else if (w->state == STATE_REST) {
                w->tube_off = 1;
                on = 0;
            } else if (warmup_timer_var_id != 0xffffu && warmup_last_var_id != 0xffffu) {
                on = timer == TIMER_OFF;
                if (on) {
                    timer = (unsigned)variable_get_by_id(warmup_last_var_id) - TIMER_KEPT;
                    if (timer > 2 * TIMER_OFF || timer == TIMER_OFF)
                        timer = TIMER_DEFAULT;
                } else {
                    variable_set_by_id(warmup_last_var_id, timer + TIMER_KEPT);
                    timer = TIMER_OFF;
                }
                variable_set_by_id(warmup_timer_var_id, timer);
            }
            if (on >= 0 && warmup_blink)
                warmup_blink(on);
        }
    }
    if (w->state != STATE_REST)
        w->tube_off = 0;
    warmup_update_original(controller);
}

/* Registered with button_hooks for a Home hold released after 2 s, run in
 * the GUI task. Outside therapy it hands the hold to warmup_timer_update in
 * the climate task, which knows the humidifier's state. During therapy it
 * does nothing, so the therapy screen's holds are left alone.
 */
int warmup_hold(unsigned event, unsigned held_ms)
{
    (void)event;
    (void)held_ms;
    if (ivars[0x6f])
        return 0;
    variable_set_by_id(warmup_hold_var_id, HOLD_REQUEST);
    return 1;
}
