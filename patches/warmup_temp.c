/* Plate temperature for the stock standby Warm-up.
 *
 * Stock Warm-up heats the humidifier plate toward a fixed 40 degC, at full
 * power until the plate is near it, then holds it there with the tube heater
 * off. The patcher replaces that fixed setpoint with a call to start
 * (warmup_temp_abi.S), which returns the value chosen here, so a hotter
 * setting leaves the water warmer when therapy starts.
 */
extern int variable_get_by_id(int var_id);
extern const unsigned short warmup_temp_var_id;
extern const unsigned short warmup_temp_fallback_c;

enum {
    WARMUP_TEMP_MIN = 40,
    WARMUP_TEMP_MAX = 65,
};

/* Called once per second while Warm-up runs; returns degC. */
float warmup_temp_get(void)
{
    int degc = warmup_temp_fallback_c;
    if (warmup_temp_var_id != 0xffffu) {
        int value = variable_get_by_id(warmup_temp_var_id);
        /* A reclaimed slot can still hold another feature's value after a
         * flash; outside the menu range the patched default applies.
         */
        if (value >= WARMUP_TEMP_MIN && value <= WARMUP_TEMP_MAX)
            degc = value;
    }
    return (float)degc;
}
