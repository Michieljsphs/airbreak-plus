#include "stubs.h"
#include "common_code.h"

#include "my_asv.h"
#include "feat_triggercycle.h"

const float INSTANT_PS = 0.45f;

typedef struct {
  float last_ips; // Last inspiratory support
  float insp_ps; // PS on the last inspiratory tick
  float peak_ps; // PS when final_ips was set
  float eps; // EPS (cmH2O) - used to prevent instant jumps in pressure in case of autotriggering
  float ips_fa; // Flow-Assist IPS (cmH2O) - currently used to augment pretrigger effort
  float final_ips; // Peak inspiratory support, used for the expiratory downslope
} features_t;

STATIC void init_features(features_t *feat) {
  feat->last_ips = 0.0f;
  feat->insp_ps = 0.0f;
  feat->peak_ps = 0.0f;
  feat->eps = 0.0f;
  feat->ips_fa = 0.0f;
  feat->final_ips = 0.0f;
}


extern void pressure_limit_max_difference();
extern int variable_get_by_id(int var_id);
extern const unsigned short wrapper_limit_max_pdiff_toggle_var_id;
extern const unsigned short wrapper_limit_max_pdiff_triggercycle_var_id;
extern const unsigned short wrapper_limit_max_pdiff_asv_max_var_id;
extern const unsigned short wrapper_limit_max_pdiff_asv_sens_var_id;
extern const unsigned short wrapper_limit_max_pdiff_eps_var_id;
extern const unsigned short wrapper_limit_max_pdiff_exhale_shape_var_id;
extern const unsigned short wrapper_limit_max_pdiff_ps_ramp_var_id;
// Patch-time Start PS in 1/50 cmH2O, used while the var_id slot is 0xFFFF.
extern const unsigned short wrapper_limit_max_pdiff_ps_ramp_default;
extern const unsigned short wrapper_limit_max_pdiff_fl_boost_var_id;
extern const unsigned short wrapper_limit_max_pdiff_inhale_shape_var_id;
// Patch-time Inh. Shape level (0-7), used while the var_id slot is 0xFFFF.
extern const unsigned short wrapper_limit_max_pdiff_inhale_shape_default;
extern const unsigned short wrapper_limit_max_pdiff_ffl_var_id;
// Patch-time Ramp Hold: nonzero holds a fixed ramp for its first half.
extern const unsigned short wrapper_limit_max_pdiff_ramp_hold_default;
extern void therapy_variable_get(int **ref, int index);

STATIC bool custom_g8_toggle(unsigned short var_id, bool fallback) {
  return (var_id == 0xFFFFu) ? fallback : (variable_get_by_id((int)var_id) != 0);
}

STATIC int custom_var_raw(unsigned short var_id, int fallback) {
  return (var_id == 0xFFFFu) ? fallback : variable_get_by_id((int)var_id);
}

STATIC float custom_asv_sens_multiplier(void) {
  switch (custom_var_raw(wrapper_limit_max_pdiff_asv_sens_var_id, 2)) {
    case 0: return 0.50f;
    case 1: return 0.75f;
    case 3: return 1.25f;
    case 4: return 1.50f;
    case 2:
    default: return 1.00f;
  }
}

typedef enum {
  VAUTO_OFF,
  VAUTO_WAIT_INSPIRATION,
  VAUTO_ACTIVE,
} vauto_state_t;

typedef struct {
  therapy_worker prepare, finish;
  breath_tracking_t *tracking;
  triggercycle_t trc;
  asv_data_t asv;
  features_t features;
  int mode;
  vauto_state_t vauto_state;
  float asv_max, asv_sens, eps, exhale_shape, exhale_stretch;
  float start_ps; // Start PS (cmH2O) at the beginning of the ramp; negative = off
  float fl_boost_max; // FL Boost setting: support added at full flow limitation (cmH2O)
  float fl_level; // Per-breath smoothed flow-limitation index (0.0-1.0)
  float fl_ps; // FL Boost support for the current breath (cmH2O)
  float inhale_power; // Inh. Shape exponent; 1 keeps the stock inspiratory phase
  bool custom_enabled, custom_tc;
  volatile bool settings_dirty;
  bool reset;
} breath_controller_t;

static const therapy_worker_method prepare_methods[7];

STATIC breath_controller_t *find_breath_controller(void) {
  return (breath_controller_t *)therapy_worker_find(2, prepare_methods);
}

void custom_breath_settings_changed(void) {
  // Startup callbacks can precede worker creation. Do not allocate state here.
  breath_controller_t *s = find_breath_controller();
  if (s) { s->settings_dirty = true; }
}

STATIC void load_breath_settings(breath_controller_t *s) {
  // Clear before reading so a callback during the reload remains pending.
  s->settings_dirty = false;
  s->custom_enabled = custom_g8_toggle(wrapper_limit_max_pdiff_toggle_var_id, true);
  s->custom_tc = custom_g8_toggle(wrapper_limit_max_pdiff_triggercycle_var_id, true);
  s->asv_max = custom_var_raw(wrapper_limit_max_pdiff_asv_max_var_id, 0) / 50.0f;
  s->asv_sens = custom_asv_sens_multiplier();
  s->eps = custom_var_raw(wrapper_limit_max_pdiff_eps_var_id, 50) / 50.0f;
  // Exh. Shape levels 0-7 slide the quadratic term from -0.75 to 1.0. Levels
  // 8-14 keep level 7's shape but stretch the fall in time (stretch 1/7 .. 1),
  // so the pressure lets go later and less steeply. A value above 14 (a slot
  // that held another setting before) counts as level 0.
  unsigned exh = (unsigned)custom_var_raw(wrapper_limit_max_pdiff_exhale_shape_var_id, 0);
  if (exh > 14u) { exh = 0; }
  s->exhale_shape = -0.75f + 0.25f * (float)(exh > 7u ? 7u : exh);
  s->exhale_stretch = exh > 7u ? (float)(exh - 7u) / 7.0f : 0.0f;
  // Stored 0 is off; n > 0 is (n - 10) / 50 cmH2O, so 0.0 is a real ramp start.
  const int ps_raw = custom_var_raw(wrapper_limit_max_pdiff_ps_ramp_var_id,
                                    (int)wrapper_limit_max_pdiff_ps_ramp_default);
  s->start_ps = ps_raw > 0 ? (float)(ps_raw - 10) / 50.0f : -1.0f;
  s->fl_boost_max = wrapper_limit_max_pdiff_ffl_var_id == 0xFFFFu ? 0.0f :
                    custom_var_raw(wrapper_limit_max_pdiff_fl_boost_var_id, 0) / 50.0f;
  // Inh. Shape level 0-7 selects the exponent of 1 - (1 - phase)^n. A value
  // outside 0-7 (a slot that held another setting before) counts as level 0.
  // Exponents per level: 1 1.25 1.5 1.75 2 3 4 6.
  static const float inhale_powers[8] = {1.0f, 1.25f, 1.5f, 1.75f, 2.0f, 3.0f, 4.0f, 6.0f};
  const unsigned rise = (unsigned)custom_var_raw(wrapper_limit_max_pdiff_inhale_shape_var_id,
                                                 (int)wrapper_limit_max_pdiff_inhale_shape_default);
  s->inhale_power = rise > 7u ? 1.0f : inhale_powers[rise];
}

STATIC void init_breath_controller(breath_controller_t *s) {
  unsigned char *p = (unsigned char *)s;
  for (unsigned i = 0; i < sizeof(*s); ++i) { p[i] = 0; }
  init_triggercycle(&s->trc);
  init_asv_data(&s->asv);
  init_features(&s->features);
  s->settings_dirty = true;
  s->reset = true;
}

STATIC void breath_noop(therapy_worker *node) { }

STATIC void breath_stop(therapy_worker *node) {
  breath_controller_t *s = (breath_controller_t *)node;
  s->prepare.enabled = s->finish.enabled = 0;
  s->vauto_state = VAUTO_OFF;
  s->trc.trigger = s->trc.cycle = TC_STOCK;
  s->reset = true;
}

STATIC void breath_mode(therapy_worker *node) {
  breath_controller_t *s = (breath_controller_t *)node;
  // Lifecycle callbacks use the requested mode; I[6F] is published next tick.
  s->mode = ivars[0x12];
  s->prepare.enabled = s->finish.enabled = s->mode == MODE_VAUTO || s->mode == MODE_S;
  s->vauto_state = VAUTO_OFF;
  s->trc.trigger = s->trc.cycle = TC_STOCK;
  s->settings_dirty = true;
  s->reset = true;
}

STATIC void reset_vauto_state(breath_controller_t *s) {
  init_asv_data(&s->asv);
  init_features(&s->features);
  s->fl_level = 0.0f;
  s->fl_ps = 0.0f;
}

// FL Boost: the firmware's fuzzy flow-limitation index (FFL, 0.00-1.00) is
// sampled once per breath. A fast-attack, slow-release average ignores single
// flattened breaths, follows sustained flow limitation within a few breaths, and
// keeps support for a while after the airway opens so the boost does not
// oscillate on and off with its own effect.
#define FL_ATTACK 0.15f // per breath while FFL is above the average
#define FL_RELEASE 0.03f // per breath while FFL is below the average
#define FL_START 0.05f // average where FL Boost starts
#define FL_FULL 0.25f // average where FL Boost reaches the setting

STATIC void update_fl_boost(breath_controller_t *s) {
  if (!(s->fl_boost_max > 0.0f)) {
    s->fl_level = 0.0f;
    s->fl_ps = 0.0f;
    return;
  }
  float ffl = clamp01(variable_get_by_id((int)wrapper_limit_max_pdiff_ffl_var_id) / 100.0f);
  float rate = ffl > s->fl_level ? FL_ATTACK : FL_RELEASE;
  s->fl_level += (ffl - s->fl_level) * rate;
  s->fl_ps = s->fl_boost_max * remap01c(s->fl_level, FL_START, FL_FULL);
}

STATIC void breath_prepare(therapy_worker *node) {
  breath_controller_t *s = (breath_controller_t *)node;
  if (s->settings_dirty) { load_breath_settings(s); }
  if (s->reset) {
    init_triggercycle(&s->trc);
    reset_vauto_state(s);
    s->reset = false;
  }

  bool requested = s->mode == MODE_VAUTO && vauto_ps > 0.0f && s->custom_enabled;
  if (!requested) {
    if (s->vauto_state != VAUTO_OFF) { reset_vauto_state(s); }
    s->vauto_state = VAUTO_OFF;
  } else if (s->vauto_state == VAUTO_OFF) {
    s->vauto_state = VAUTO_WAIT_INSPIRATION;
  }

  bool enabled = ivars[0x71] != 1 && s->custom_tc;
  if (s->mode == MODE_VAUTO) {
    enabled &= s->vauto_state == VAUTO_ACTIVE;
  }
  prepare_triggercycle(&s->trc, &s->tracking->tr, &s->tracking->hist, enabled);
}

STATIC void breath_finish(therapy_worker *node) {
  breath_controller_t *s = (breath_controller_t *)((unsigned char *)node -
                              __builtin_offsetof(breath_controller_t, finish));
  const tracking_t *tr = &s->tracking->tr;
  if (s->vauto_state == VAUTO_WAIT_INSPIRATION &&
      tr->st_inhaling && tr->st_just_started) {
    s->vauto_state = VAUTO_ACTIVE;
  }
}

static const therapy_worker_method prepare_methods[7] = {
  breath_noop, breath_noop, breath_stop, breath_mode, breath_mode, breath_stop, breath_prepare
};
static const therapy_worker_method finish_methods[7] = {
  breath_noop, breath_noop, breath_noop, breath_noop, breath_noop, breath_noop, breath_finish
};

// Called once by the tracker while constructing the native worker list.
void custom_breath_attach_prepare(breath_tracking_t *tracking) {
  breath_controller_t *s = find_breath_controller();
  if (!s) {
    s = malloc(sizeof(*s));
    init_breath_controller(s);
    s->tracking = tracking;
    therapy_worker_append(&s->prepare, 2);
    s->prepare.methods = prepare_methods;
    s->prepare.enabled = 0;
  }
}

void custom_breath_attach_finish(breath_tracking_t *tracking) {
  breath_controller_t *s = find_breath_controller();
  if (!s->finish.methods) {
    therapy_worker_append(&s->finish, 2);
    s->finish.methods = finish_methods;
    s->finish.enabled = 0;
  }
}

// Assembly comparison hooks only read decisions prepared for this tick.
int custom_tc_decision(int cycle) {
  breath_controller_t *s = find_breath_controller();
  if (!s || !s->prepare.enabled || s->reset) { return TC_STOCK; }
  return cycle ? s->trc.cycle : s->trc.trigger;
}

// Reshapes PS in 0.0-1.0 format to differently shaped slopes with `mult` times the AUC, first increasing slope before magnitude
// Only using ^4 shape, because going to ^8 and above is very jarring and results in bad premature cycling
STATIC float reshape_vauto_ps(float ps1, float mult) {
  // ^2 - 1.330, ^6 - 1.707, ^8 - 1.770
  float inverse = 1.0f - ps1;
  float inverse_squared = inverse * inverse;
  float ps4 = 1.0f - inverse_squared * inverse_squared;  // ~1.594x the AUC
  ps4 = ps4 * 0.25f + ps1 * 0.75f; // 25%=1.1485x, 50%=~1.297x the AUC
  const float auc = 1.1485;
  if (mult <= 1.0) { 
    return ps1; 
  } else if ((mult > 1.0) && (mult <= 2.0)) {
    return remap(mult, 1.0f, 2.0f, ps1, ps4 * (2.0f / auc));
  } else {
    return ps4 * (mult / auc);
  }

  return ps1;
}


// The stock ramp is linear in time: F[2D], the ramped reference, rises from the
// ramp start reference F[05] to the target F[28], so how far it has come is also
// the elapsed fraction of the ramp. F[2E] is the remaining ramp time in minutes
// and is zero when no ramp runs, so a reference that settles a little short of
// F[28] (VAuto moves it, Ramp=Auto) cannot leave the support reduced for the
// rest of the night.
//
// Start PS: while the ramp runs, support rises from Start PS to the set PS in
// step with that progress. Only the support above EPAP is scaled, so EPAP
// follows the stock ramp and only IPAP is lower.
//
// Ramp Hold, a patch-time option: with a fixed Ramp Time the ramp holds its
// start pressure and Start PS for the first half of the ramp time, then both
// rise to normal over the second half. The stock ramp keeps running untouched;
// only the progress given to Start PS and the ramped reference given to the
// pressure limiter are remapped. Ramp=Auto (ramp time -1), ramps that fall from
// a higher start reference, and the start of the stock ramp (F[2D] still rising
// to F[05]) keep the stock ramp.
//
// Updates the PS command and the ramped reference in place, unchanged when no
// ramp runs, the ramp span is too small to measure, or the mode is not VAuto.
__attribute__((noinline))
STATIC void ramp_apply(const breath_controller_t *s, float *ps_cmd, float *ref) {
  const float remaining = fvars[0x2e];
  if (!s || s->mode != MODE_VAUTO ||
      !__builtin_isfinite(remaining) || !(remaining > 0.0f)) { return; }
  const float span = fvars[0x28] - fvars[0x05];
  const float abs_span = span < 0.0f ? -span : span;
  if (!__builtin_isfinite(span) || abs_span < 0.05f) { return; }
  float progress = clamp01((*ref - fvars[0x05]) / span);
  if (!__builtin_isfinite(progress)) { return; }
  if (wrapper_limit_max_pdiff_ramp_hold_default && span > 0.0f) {
    int *ramp_ticks;
    therapy_variable_get(&ramp_ticks, 3);
    if (*ramp_ticks != -1) {
      const bool rising = progress > 0.0f;
      progress = clamp01(progress * 2.0f - 1.0f);
      if (rising) { *ref = fvars[0x05] + span * progress; }
    }
  }
  if (!(vauto_ps > 0.0f) || !(s->start_ps >= 0.0f)) { return; }
  const float start = min(s->start_ps, vauto_ps);
  const float k = (start + (vauto_ps - start) * progress) / vauto_ps;
  const float support = *ps_cmd + vauto_ps / 2.0f; // support above EPAP
  // Only reduce positive support; never exceed the set PS.
  if (!(support > 0.0f) || !(k < 1.0f)) { return; }
  *ps_cmd = support * k - vauto_ps / 2.0f;
}

// Stock pressure limiter with the ramp applied to the PS command and reference.
STATIC void limit_pressure_stock(const breath_controller_t *s) {
  const float orig_ps = *cmd_ps;
  const float orig_ref = *cmd_epap_ramp;
  ramp_apply(s, cmd_ps, cmd_epap_ramp);
  pressure_limit_max_difference();
  *cmd_ps = orig_ps;
  *cmd_epap_ramp = orig_ref;
}

// 1 - (1 - x)^n on the clamped phase; n = 1 returns x unchanged. A fractional
// n blends the curves of the two whole exponents around it.
STATIC float inhale_phase(float x, float n) {
  if (!(n > 1.0f)) { return x; }
  const float rest = 1.0f - clamp01(x);
  int whole = (int)n;
  const float frac = n - (float)whole;
  float rest_n = rest;
  while (--whole > 0) { rest_n *= rest; }
  // rest_n is rest^floor(n); one more factor gives the next whole exponent.
  return 1.0f - rest_n * (1.0f - frac * (1.0f - rest));
}

void MAIN start() {
  breath_controller_t *s = find_breath_controller();
  if (!s || s->vauto_state != VAUTO_ACTIVE || !(vauto_ps > 0.0f)) {
    limit_pressure_stock(s);
    return;
  }

  tracking_t *tr = &s->tracking->tr;
  asv_data_t *asv = &s->asv;
  float asv_max = wrapper_limit_max_pdiff_asv_max_var_id == 0xFFFFu ?
                  2.0f * vauto_ps : s->asv_max;
  asv->asv_sens = s->asv_sens;
  update_asv_data(asv, tr, asv_max > 0.0f);

  features_t *feat = &s->features;
  if (feat->eps < -s->eps) { feat->eps = -s->eps; }

  float new_ps = *cmd_ps;

  float current_eps = s->eps;

  const float ps = *cmd_ps + vauto_ps/2.0f;
  const float ps1 = (ps/vauto_ps);

  if (tr->st_inhaling) {
    if (tr->st_just_started) {
      feat->final_ips = 0.0f;
      feat->peak_ps = vauto_ps;
      update_fl_boost(s);
    }
    // Inh. Shape bends the stock phase forward: 1 - (1 - phase)^n keeps its
    // start and end, and so its breath-by-breath timing, but reaches full
    // support sooner. Level 0 (n = 1) leaves the phase untouched.
    const float inhale1 = inhale_phase(ps1, s->inhale_power);
    // FL Boost rises along the same phase as the base shape and adds to it, so
    // it arrives exactly as fast as the rest of the inspiratory pressure.
    const float shape_ps = remap(inhale1, 0.0f, 1.0f, feat->eps, vauto_ps-INSTANT_PS) + INSTANT_PS;
    float base_ps = shape_ps + s->fl_ps * clamp01(inhale1);
    new_ps = base_ps;
    if (asv_max > 0.0f) {
      float new_ps1 = reshape_vauto_ps(inhale1, asv->asv_factor);
      float boosted_ps = remap(new_ps1, 0.0f, 1.0f, feat->eps, vauto_ps - INSTANT_PS) + INSTANT_PS*asv->asv_factor;
      // ASV Max stays relative to the unboosted shape: the larger of the two boosts wins.
      new_ps = max(base_ps, min(boosted_ps, shape_ps + asv_max));
    }

    feat->ips_fa = 0.0f;
    feat->eps = min(feat->eps + 0.01f * current_eps, 0.0f);

    if (new_ps > feat->final_ips) {
      feat->final_ips = new_ps;
      feat->peak_ps = vauto_ps;
    }
    feat->last_ips = new_ps;
    feat->insp_ps = vauto_ps;
  } else { // Exhaling
    if (tr->current.ti >= 0.7f) {
      current_eps = max(0.0f, current_eps - max(0.0f, feat->final_ips - feat->peak_ps) * 0.25f);
      if (tr->st_just_started) { feat->eps = -current_eps; }
      else {
        float fraction = tr->current.volume_max > 0.0f
            ? tr->current.volume / tr->current.volume_max
            : 0.0f;
        float eps1 = remap01c(fraction, 0.10f, 0.7f);
        eps1 = sqrtf(eps1);
        eps1 = min(eps1, remap01c(tr->current.te, max(1.2f, tr->recent.te * 0.8f), max(0.4f, tr->recent.te * 0.4f)));
        feat->eps = max(feat->eps, -current_eps * eps1);
      }
    }
    // Keep the completed inspiration's scale across positive PS edits.
    const float exp_scale = feat->insp_ps > 0.0f ? feat->insp_ps : vauto_ps;
    float xc = clamp01(ps / exp_scale);
    // Stretching: blend xc with its square, fourth and eighth root (the fall
    // takes 2, 4 and 8 times as long), then fade the stretch out smoothly below
    // phase 0.5 so the pressure still settles at EPAP before the next breath.
    float xs = xc;
    if (s->exhale_stretch > 0.0f) {
      const float q1 = sqrtf(xc);
      const float q2 = sqrtf(q1);
      const float q3 = sqrtf(q2);
      const float p3 = 3.0f * s->exhale_stretch;
      float root = p3 <= 1.0f ? xc + p3 * (q1 - xc)
                 : p3 <= 2.0f ? q1 + (p3 - 1.0f) * (q2 - q1)
                              : q2 + (p3 - 2.0f) * (q3 - q2);
      const float u = clamp01(xc * 2.0f);
      xs = xc + u * u * (3.0f - 2.0f * u) * (root - xc);
    }
    float new_ps1 = xs + s->exhale_shape * xs * (1.0f - xs);
    new_ps = remap(new_ps1, 0.0f, 1.0f, feat->eps, feat->final_ips);
    // min() would hide NaN/Inf from the final output check.
    if (__builtin_isfinite(new_ps)) { new_ps = min(new_ps, feat->last_ips); }

    // Pre-trigger assist only once this exhale has really breathed out: right
    // after cycling the flow is still above the trigger threshold, which would
    // otherwise add 0.2-0.4 cmH2O on top of the held peak.
    if (tr->st_pre_trigger > 0 && tr->current.exh_maxflow < -3.0f) {
      feat->ips_fa = min(tr->st_pre_trigger, 2) * 0.2f;
    }
    if (*flow_compensated <= 0.0f) { feat->ips_fa = 0.0f; }
    new_ps += feat->ips_fa;
  }

  // Convert support above EPAP back to the signed midpoint-relative waveform.
  new_ps = *cmd_ps + (new_ps - ps);

  if (!__builtin_isfinite(new_ps)) {
    s->vauto_state = VAUTO_OFF;
    s->reset = true;
    limit_pressure_stock(s);
    return;
  }

  const float orig_ps = *cmd_ps;
  const float orig_ref = *cmd_epap_ramp;
  float ref = orig_ref;
  ramp_apply(s, &new_ps, &ref);
  // Keep pre-FOT pressure at least 4 cmH2O, or the stock value if lower.
  const float pressure_floor = min(4.0f, ref + orig_ps);
  if (ref + new_ps < pressure_floor) {
    new_ps = pressure_floor - ref;
  }
  *cmd_ps = new_ps;
  *cmd_epap_ramp = ref;
  pressure_limit_max_difference(); // Execute the original function
  *cmd_ps = orig_ps;
  *cmd_epap_ramp = orig_ref;
}

#include "my_asv.c"
#include "feat_triggercycle.c"
