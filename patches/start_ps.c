#include "stubs.h"
#include "common_code.h"

// Start PS: while the stock ramp runs, the pressure support rises from the
// Start PS value to the set PS, in step with the ramp. EPAP follows the stock
// ramp untouched; only the support above EPAP is scaled, so only IPAP is lower.
//
// The payload takes the final pressure limiter's slot and runs after it, so
// it works with or without Custom VAuto: the previous handler (the stock
// limiter, or the Custom VAuto wrapper that ends in it) computes the command
// F[2A] = min(F[2D] + F[29], F[0D]) + F[34], and Start PS lowers the support
// in that command. Lowering never crosses EPAP or the upper cap.
//
// Modes:
//   VAuto: F[2D] is the ramped midpoint, EPAP = F[2D] - PS/2, PS = F[0B].
//   S, ST, T, PAC (also with EasyBreathe): F[28] is EPAP and F[2D] the ramped
//   EPAP; PS = IPAP - EPAP (F[0E] - F[0F]).
// Every other mode keeps the stock command: CPAP and APAP have no support,
// and iVAPS and ASV adjust their support breath by breath, which a ramp on the
// output would fight.
//
// Progress: the stock ramp is linear in time, F[2D] goes from the ramp start
// F[05] to the target F[28], so its position is the elapsed fraction of the
// ramp. F[2E] is the remaining ramp time and is zero when no ramp runs.

extern void pressure_limit_max_difference();
extern int variable_get_by_id(int var_id);
// Menu variable holding Start PS, or 0xFFFF without a menu row.
extern const unsigned short start_ps_var_id;
// Patch-time Start PS in the menu format, used while the var_id is 0xFFFF.
extern const unsigned short start_ps_default;
// The handler this payload replaced, called first.
extern const unsigned int start_ps_original_handler;

typedef void (*limiter_t)(void);

// Stored 0 is Off; n > 0 is (n - 10) / 50 cmH2O, so 0.0 is a real ramp start.
STATIC float start_ps_setting(void) {
  const int raw = start_ps_var_id == 0xFFFFu ? (int)start_ps_default :
                  variable_get_by_id((int)start_ps_var_id);
  return raw > 0 ? (float)(raw - 10) / 50.0f : -1.0f;
}

STATIC void start_ps_apply(void) {
  const float remaining = fvars[0x2e];
  if (!(remaining > 0.0f)) { return; } // no ramp running (or NaN)

  const int mode = *therapy_mode;
  const float ref = *cmd_epap_ramp;
  float ps, epap;
  if (mode == MODE_VAUTO) {
    ps = vauto_ps;
    epap = ref - ps * 0.5f;
  } else if (mode == MODE_S || mode == MODE_S_EB) {
    // The S waveform keeps F[28] at the EPAP setting; anything else is not
    // the layout this relies on.
    const float d = *cmd_epap - s_epap;
    if (!(d < 0.05f && d > -0.05f)) { return; }
    ps = s_ips;
    epap = ref;
  } else {
    return;
  }
  if (!(ps > 0.0f)) { return; }

  float start = start_ps_setting();
  if (!(start >= 0.0f)) { return; }
  start = min(start, ps);

  const float span = *cmd_epap - fvars[0x05];
  if (!__builtin_isfinite(span) || !(span > 0.05f || span < -0.05f)) { return; }
  const float progress = clamp01((ref - fvars[0x05]) / span);
  if (!__builtin_isfinite(progress)) { return; }

  const float k = (start + (ps - start) * progress) / ps;
  if (!(k < 1.0f)) { return; }

  const float fot = fvars[0x34];
  const float support = *cmd_ipap - fot - epap;
  // Only reduce positive support.
  if (!(support > 0.0f)) { return; }
  const float out = epap + support * k + fot;
  if (__builtin_isfinite(out)) { *cmd_ipap = out; }
}

void MAIN start(void) {
  if (start_ps_original_handler != 0xFFFFFFFFu) {
    ((limiter_t)start_ps_original_handler)();
  } else {
    pressure_limit_max_difference();
  }
  start_ps_apply();
}
