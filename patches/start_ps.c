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
// Ramp Hold (patch-time) can hold the delivered ramp for its first 2 minutes.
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

// Patch-time Ramp Hold: nonzero holds a fixed ramp for its first 2 minutes.
extern const unsigned short start_ps_ramp_hold;
extern void therapy_variable_get(int **ref, int index);

typedef void (*limiter_t)(void);

// Stored 0 is Off; n > 0 is (n - 10) / 50 cmH2O, so 0.0 is a real ramp start.
STATIC float start_ps_setting(void) {
  const int raw = start_ps_var_id == 0xFFFFu ? (int)start_ps_default :
                  variable_get_by_id((int)start_ps_var_id);
  return raw > 0 ? (float)(raw - 10) / 50.0f : -1.0f;
}

// Set PS of the running mode, and the offset from the ramped reference F[2D]
// down to EPAP. False in modes Start PS leaves alone.
STATIC bool start_ps_mode(float *ps, float *epap_offset) {
  const int mode = *therapy_mode;
  if (mode == MODE_VAUTO) {
    *ps = vauto_ps;
    *epap_offset = vauto_ps * 0.5f;
    return true;
  }
  if (mode == MODE_S || mode == MODE_S_EB) {
    // The S waveform keeps F[28] at the EPAP setting; anything else is not
    // the layout this relies on.
    const float d = *cmd_epap - s_epap;
    if (!(d < 0.05f && d > -0.05f)) { return false; }
    *ps = s_ips;
    *epap_offset = 0.0f;
    return true;
  }
  return false;
}

// Share of the set PS the ramp delivers at the given progress, 1.0 or more
// when Start PS is off or does not lower anything.
STATIC float start_ps_factor(float ps, float progress) {
  if (!(ps > 0.0f)) { return 1.0f; }
  float start = start_ps_setting();
  if (!(start >= 0.0f)) { return 1.0f; }
  start = min(start, ps);
  return (start + (ps - start) * progress) / ps;
}

// Ramp state of the running mode: the set PS, the offset down to EPAP, the
// stock ramp progress and its fixed-ramp length state. False when no ramp
// runs or the mode keeps the stock command.
STATIC bool start_ps_ramp_state(float *ps, float *epap_offset, float *progress, float *span) {
  const float remaining = fvars[0x2e];
  *span = *cmd_epap - fvars[0x05];
  if (!(remaining > 0.0f) || !__builtin_isfinite(*span) || !(*span > 0.05f || *span < -0.05f) ||
      !start_ps_mode(ps, epap_offset)) {
    return false;
  }
  *progress = clamp01((*cmd_epap_ramp - fvars[0x05]) / *span);
  return __builtin_isfinite(*progress);
}

// Therapy-screen readout: share of the set PS delivered now, in permille,
// or 1000 when the stock value is on. Called outside the limiter, where
// the ramped reference F[2D] already carries Ramp Hold.
int start_ps_display_permille(void) {
  float ps = 0.0f, epap_offset = 0.0f, progress = 0.0f, span = 0.0f;
  if (!start_ps_ramp_state(&ps, &epap_offset, &progress, &span)) { return 1000; }
  const float k = start_ps_factor(ps, progress);
  if (!__builtin_isfinite(k) || !(k < 1.0f)) { return 1000; }
  const int permille = (int)(k * 1000.0f + 0.5f);
  return permille < 0 ? 0 : permille;
}

// Lowers the support in the finished command by the ramp progress.
STATIC void start_ps_apply(float ps, float epap_offset, float progress) {
  if (!(ps > 0.0f)) { return; }
  const float k = start_ps_factor(ps, progress);
  if (!(k < 1.0f)) { return; }

  const float epap = *cmd_epap_ramp - epap_offset;
  const float fot = fvars[0x34];
  const float support = *cmd_ipap - fot - epap;
  // Only reduce positive support.
  if (!(support > 0.0f)) { return; }
  const float out = epap + support * k + fot;
  if (__builtin_isfinite(out)) { *cmd_ipap = out; }
}

// Ramp Hold: with a fixed Ramp Time the ramp holds its start for the first
// 2 minutes, then rises to normal over the rest of the ramp time. The ramped
// reference F[2D] itself is rewritten every tick from the remaining ramp time
// (F[2E]), so the delivered pressure and the EPAP number on the screen, which
// reads F[2D], both follow the hold. The stock ramp keeps running underneath
// and is simply overwritten; both end at the normal pressure together.
// Ramp=Auto (ramp time -1), ramps that fall from a higher start, and the start
// of the stock ramp (F[2D] still rising to F[05]) keep the stock ramp.
void MAIN start(void) {
  const float orig_ref = *cmd_epap_ramp;
  float ps = 0.0f, epap_offset = 0.0f, progress = 0.0f;
  bool ramp = false, held = false;
  const float remaining = fvars[0x2e];
  const float span = *cmd_epap - fvars[0x05];
  if (remaining > 0.0f && __builtin_isfinite(span) && (span > 0.05f || span < -0.05f) &&
      start_ps_mode(&ps, &epap_offset)) {
    progress = clamp01((orig_ref - fvars[0x05]) / span);
    ramp = __builtin_isfinite(progress);
  }
  if (ramp && start_ps_ramp_hold && span > 0.0f) {
    int *ramp_ticks;
    therapy_variable_get(&ramp_ticks, 3);
    const float total = (float)*ramp_ticks / 6000.0f;  // Ramp Time in minutes, as F[2E]
    if (*ramp_ticks != -1 && total > 2.0f && remaining <= total + 0.5f &&
        orig_ref >= fvars[0x05] - 0.05f) {
      // Fixed 2 minute hold, then the rise over the rest of the ramp time.
      const float elapsed = total - remaining;
      progress = clamp01((elapsed - 2.0f) / (total - 2.0f));
      *cmd_epap_ramp = fvars[0x05] + span * progress;
      held = true;
    }
  }

  if (start_ps_original_handler != 0xFFFFFFFFu) {
    ((limiter_t)start_ps_original_handler)();
  } else {
    pressure_limit_max_difference();
  }

  if (ramp) { start_ps_apply(ps, epap_offset, progress); }
  if (!held) { *cmd_epap_ramp = orig_ref; }
}
