/* Stock standby Warm-up with a settable plate temperature and a heated tube.
 *
 * Stock Warm-up heats the humidifier plate toward a fixed 40 degC (full power
 * until the plate is near it, then holding it) and keeps the tube heater off.
 * The patcher points the stock Warm-up tick at start(), which does the same
 * plate step with warmup_temp_auto() (the default), or with the fixed
 * temperature --warmup-plate-temp sets, as the setpoint. It also heats the
 * tube to its Tube Temp
 * setpoint, so moist air from the warm water does not condense in a cold tube
 * before therapy starts.
 *
 * The tube needs a detected, enabled tube heater, as in therapy.
 * Therapy also needs the mask status clear (it reads 1 in
 * standby, which blocked the tube here) and at least 8 L/min of flow; Warm-up
 * skips both. The blower runs during Warm-up (about 25 L/min with an open
 * tube). The tube gets a proportional duty (no integral, so no overshoot) of
 * a base of 15 % plus a share per degC below its Tube Temp (less above it), at
 * most half power, from its own temperature only. The plate aims for its
 * target at once, so the water heats as fast as it can, and gets the power
 * the tube leaves: the tube never looks
 * at the plate's demand, because a tube that took what the plate left over
 * made the two swing. The setpoint comes from the stock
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
     * mode). tube_off: a Home hold or a dry plate stop switched the tube off
     * for this rest; the Cooldown Tube payload reads it at the same offset.
     * While warming,
     * timer_fired holds the dry plate check instead (see dry_plate()): the
     * timer cannot start a Warm-up that is already running. */
    u8 state, mode, timer_fired, tube_off;
    struct obj *sensors;
    struct heater *heater;
    struct obj *inputs;
    struct obj *other;  /* stock resets it with the others */
    struct obj *plate_pi;
    struct obj *tube_pi;
    struct obj *unknown;
    /* Started when warming (and the hold) begins. */
    struct obj *phase_timer;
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
    WARMUP_TEMP_MAX = 68,
    MODE_STANDBY = 1,
    /* State machine state while Warm-up heats toward its target (the hold
     * after it is 5). */
    STATE_WARMING = 3,
    /* Millisecond timer: expired(ms). */
    TIMER_EXPIRED = 0x0c / 4,
    /* Dry plate check: the plate is sampled this long into warming and
     * judged at DRY_JUDGE_MS. */
    DRY_SAMPLE_MS = 15000,
    DRY_JUDGE_MS = 30000,
    /* After a fast rise the plate must pass DRY_PLATE_C within this time
     * into warming; a dry plate from a cold room gets there in about 70 s. */
    DRY_LATE_MS = 180000,
    /* timer_fired while warming: 0 not sampled yet, DRY_DONE judged,
     * DRY_FAST rose too fast and waits for the plate to pass DRY_PLATE_C,
     * anything between the plate at the sample in 0.5 degC. */
    DRY_DONE = 0xff,
    DRY_FAST = 0xfe,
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
typedef int (*expired_t)(struct obj *, unsigned ms);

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
extern const unsigned short warmup_plate_fixed_c;

/* Tube duty limit in Warm-up (0..1). */
#define WARMUP_TUBE_MAX_DUTY 0.5f
/* The tube's duty in Warm-up is a base plus a share per degC below its
 * setpoint (negative above it, down to 0). The base is about what a held tube
 * needs (10-30 % depending on a sleeve), so the error settles within about a
 * degC of the setpoint whatever it needs. The gain is low enough that a
 * 0.1 degC step in the tube reading moves the duty by only 2 %. */
#define WARMUP_TUBE_BASE_DUTY 0.15f
#define WARMUP_TUBE_GAIN 0.2f

#define METHOD(o, slot, type) ((type)(o)->vptr[slot])

/* Dry plate: rise from 15 to 30 s into warming, per unit of plate duty, above
 * which the water tub is taken to be missing or empty. A dry plate rose
 * 0.63 degC/s at duty 0.43 (1.47 per duty); with water the plate rose at most
 * about 0.8 degC/s per duty in that window, and slower the longer it heats. */
#define DRY_RISE_PER_DUTY 16.5f
/* The check needs the plate still at full power (the PI saturated), so it is
 * skipped once the plate is this close to its target. */
#define DRY_TARGET_MARGIN 2.0f
#define DRY_MIN_DUTY 0.2f
/* A fast rise alone does not end Warm-up: the plate must also pass this,
 * which a plate with water does not do in Warm-up (its hard limit is 60). */
#define DRY_PLATE_C 60.0f

/* Hard limit on the plate target in Warm-up, applied last whatever the
 * Auto table asks for. The stock plate limiter starts at 63 degC, and a unit
 * whose plate reading drops while the heater runs jumps up when it kicks in. */
#define WARMUP_PLATE_HARD_MAX 60.0f
/* The highest plate duty stock therapy allows; Warm-up keeps to it too. */
#define WARMUP_PLATE_MAX_DUTY 0.85f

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
 * Temp Auto the stock table value for the humidity level. Kept to 40-68 degC;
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

/* Missing or empty water tub: a dry plate keeps rising at full speed, while
 * water takes up the heat and slows the rise within a minute. Returns 1 when
 * the plate rose too fast for its duty between 15 and 30 s into warming and
 * then, within 3 minutes of warming, passes 60 degC; it judges the rise once
 * per Warm-up. Before the sample the slot is cleared, which also
 * drops what the timer left in it.
 */
static int dry_plate(struct warmup *w, float measured,
                     float target, float duty)
{
    struct obj *timer = w->phase_timer;
    expired_t expired = METHOD(timer, TIMER_EXPIRED, expired_t);
    unsigned slot = w->timer_fired;
    if (w->state != STATE_WARMING || slot == DRY_DONE)
        return 0;
    if (slot == DRY_FAST) {
        int dry = measured > DRY_PLATE_C;
        if (dry || expired(timer, DRY_LATE_MS))
            w->timer_fired = DRY_DONE;
        /* No tube heat in the rest either: without the tub the tube sensor
         * may not see the heat, so it could run too hot. */
        if (dry)
            w->tube_off = 1;
        return dry;
    }
    if (!expired(timer, DRY_SAMPLE_MS)) {
        w->timer_fired = 0;
        w->tube_off = 0;
        return 0;
    }
    /* 1 is what the timer writes in its minute, not a sample. */
    if (slot < 2) {
        /* The sample is the temperature a dry plate passes by the judgement,
         * in whole degrees, from the duty now: the duty rises within the
         * window once the tube is warm, and a dry plate is still rising at
         * the old pace then. The conversion saturates and turns NaN into 0,
         * so a failed sensor leaves no sample and the check never judges. */
        w->timer_fired = duty >= DRY_MIN_DUTY ?
                         (u8)(measured + DRY_RISE_PER_DUTY * duty) : DRY_DONE;
        return 0;
    }
    if (!expired(timer, DRY_JUDGE_MS))
        return 0;
    w->timer_fired = measured < target - DRY_TARGET_MARGIN && measured > slot ?
                     DRY_FAST : DRY_DONE;
    return 0;
}

/* Replaces the stock Warm-up tick, which runs once per second while warming
 * and holding.
 */
void start(struct warmup *w)
{
    struct obj *sensors = w->sensors;
    struct obj *inputs = w->inputs;
    METHOD(w->heater, HEATER_MODE, setmode_t)(w->heater, WARMUP_HEATER_MODE);
    float target = warmup_plate_fixed_c ? (float)warmup_plate_fixed_c : warmup_temp_auto(w);
    if (target > WARMUP_PLATE_HARD_MAX)
        target = WARMUP_PLATE_HARD_MAX;
    float measured_plate = METHOD(sensors, SENSOR_PLATE, getf_t)(sensors);
    float plate = METHOD(w->plate_pi, PI_STEP, pi_step_t)(w->plate_pi, target, measured_plate);
    float tube = 0.0f;
    float budget = w->heater->budget_percent * 0.01f;
    if (METHOD(inputs, INPUT_TUBE_HEAT_ENABLED, geti_t)(inputs)) {
        float measured = METHOD(sensors, SENSOR_TUBE, getf_t)(sensors);
        float set = climate_tube_setpoint_get(inputs);
        /* Proportional only: the stock PI winds up behind the cap below
         * and then overshoots the setpoint. The tube depends on its own
         * temperature only, and the plate takes what it leaves: a tube that
         * also took what the plate leaves over made the two swing. */
        tube = WARMUP_TUBE_BASE_DUTY + (set - measured) * WARMUP_TUBE_GAIN;
        if (tube > WARMUP_TUBE_MAX_DUTY)
            tube = WARMUP_TUBE_MAX_DUTY;
        /* Also catches NaN from a failed sensor: the stock duty function
         * would turn NaN into full power. */
        if (!(tube >= 0.0f))
            tube = 0.0f;
    }
    if (plate > WARMUP_PLATE_MAX_DUTY)
        plate = WARMUP_PLATE_MAX_DUTY;
    if (plate > budget - tube)
        plate = budget - tube;
    /* Ends Warm-up as its Stop does, with both heaters off at once; the rest
     * (the drying blow) follows. Two blinks, as for the timer switched off. */
    if (dry_plate(w, measured_plate, target, plate)) {
        variable_set_by_id(VAR_ID_WUP, 0);
        plate = tube = 0.0f;
        if (warmup_blink)
            warmup_blink(0);
    }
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
            /* While warming the slot holds the dry plate check. */
            if (w->state != STATE_WARMING)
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
    /* Kept while warming too: a dry plate stop sets it for the rest that
     * follows, and warming clears it when it starts (see dry_plate()). */
    if (w->state != STATE_REST && w->state != STATE_WARMING)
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
