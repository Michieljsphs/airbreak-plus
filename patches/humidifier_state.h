#ifndef HUMIDIFIER_STATE_H
#define HUMIDIFIER_STATE_H

/* The stock humidifier state machine inside the climate controller
 * (SX567-0401: controller + 0xc8, set-state 0x080DAA08, dispatcher
 * 0x080DAE10). Payloads that read or write it share this layout. The patcher
 * enables them only on versions whose state machine was checked against it.
 */
struct obj;
struct heater;

struct humidifier_state {
    /* mode: 1 standby, 2 therapy. The two padding bytes after it are never
     * touched by stock (its constructor and methods use only state and mode);
     * payloads use them:
     * timer_fired: warmup_temp. Outside warming, 1 = the Warm-up Timer fired
     *   this minute; while warming, the dry plate check (see dry_plate()).
     * tube_off: a Home hold or a dry plate stop switched the tube off for the
     *   rest; set by warmup_temp, read by the Cooldown Tube payload. */
    unsigned char state, mode, timer_fired, tube_off;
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
    /* Offset of the state machine in the climate controller. */
    HUMIDIFIER_STATE_OFFSET = 0xc8,
    HUMIDIFIER_MODE_STANDBY = 1,
    /* Warm-up heating toward its target; the hold after it is 5. */
    HUMIDIFIER_STATE_WARMING = 3,
    /* The rest: the drying blow after therapy or Warm-up. */
    HUMIDIFIER_STATE_REST = 4,
};

#endif
