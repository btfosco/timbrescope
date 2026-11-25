/*
 * chainprobe.c: the DSD chain loop's update as dac/native/dacnative.c has it (dacnative_chain, which is
 * dac/dsd/reference.py's definition), with what the profile tables need and the program's loop does not report:
 * each state's largest magnitude (after its clipper), the sample and state of the first clip, and a stop at the first
 * clip on one of the first `early` states (the run is void then, and nothing after it counts).
 *
 * Every expression is dacnative_chain's, in the same order, so the bits and counts agree with it bit for bit up to
 * the stop (tests/test_dac_profile_scripts.py holds that). Built by profile_probe.py with the program's own compiler
 * flags (dac.native.CFLAGS): contraction off, so no fused multiply-add rounds differently.
 */
#include <math.h>
#include <stdint.h>

#define SPLITMIX_GAMMA UINT64_C(0x9E3779B97F4A7C15)
#define SPLITMIX_MUL1 UINT64_C(0xBF58476D1CE4E5B9)
#define SPLITMIX_MUL2 UINT64_C(0x94D049BB133111EB)

static double splitmix_uniform(uint64_t *state)
{
    uint64_t z;
    *state += SPLITMIX_GAMMA;
    z = *state;
    z = (z ^ (z >> 30)) * SPLITMIX_MUL1;
    z = (z ^ (z >> 27)) * SPLITMIX_MUL2;
    z = z ^ (z >> 31);
    return (double)(z >> 11) * 0x1p-53;
}

/*
 * x: n inputs; c, g, clip: order doubles each (clip inf: no clipper); order at most 63. Outputs: bits (n), smax and
 * clips (order each), the first clip's sample and state (-1 when none), the sample of the first early clip (-1 when
 * none: the run is not void) and the quantiser overloads (|q| > step). Returns the samples run: n, or one past the
 * first early clip; -1 for arguments it cannot use.
 */
int64_t chainprobe(const double *x, int64_t n, const double *c, const double *g, const double *clip, int64_t order,
                   double b0, double step, double pp, uint64_t seed, int64_t early, uint8_t *bits, double *smax,
                   int64_t *clips, int64_t *first_i, int64_t *first_k, int64_t *void_i, int64_t *overloads)
{
    double s[64];
    const double half = step * 0.5, amp = pp * step;
    uint64_t rng = seed;
    int64_t i, k;

    if (n < 0 || order < 1 || order > 63)
        return -1;
    for (k = 0; k <= order; k++)
        s[k] = 0.0;
    for (k = 0; k < order; k++) {
        clips[k] = 0;
        smax[k] = 0.0;
    }
    *first_i = -1;
    *first_k = -1;
    *void_i = -1;
    *overloads = 0;
    for (i = 0; i < n; i++) {
        double v = c[0] * s[0], d, q, y, t;
        for (k = 1; k < order; k++)
            v = v + c[k] * s[k];
        d = pp != 0.0 ? amp * (splitmix_uniform(&rng) - 0.5) : 0.0;
        q = v + d;
        if (q >= 0.0) {
            y = half;
            bits[i] = 1;
        } else {
            y = -half;
            bits[i] = 0;
        }
        if ((q < 0 ? -q : q) > step)
            *overloads += 1;
        /* the later states first, each from the one before it as it was, then the first integrator */
        for (k = order - 1; k >= 0; k--) {
            if (k >= 1) {
                t = s[k] + s[k - 1];
                if (g[k] != 0.0)
                    t = t - g[k] * s[k + 1];
            } else {
                t = s[0] + b0 * x[i] - y;
                if (g[0] != 0.0)
                    t = t - g[0] * s[1];
            }
            if (!isinf(clip[k]) && (t > clip[k] || t < -clip[k])) {
                t = t > 0 ? clip[k] : -clip[k];
                clips[k] += 1;
                /* the first clip: the earliest sample, and on it the lowest state */
                if (*first_i < 0) {
                    *first_i = i;
                    *first_k = k;
                } else if (*first_i == i && k < *first_k) {
                    *first_k = k;
                }
                if (k < early && *void_i < 0)
                    *void_i = i;
            }
            s[k] = t;
            if ((t < 0 ? -t : t) > smax[k])
                smax[k] = t < 0 ? -t : t;
        }
        if (*void_i >= 0)
            return i + 1;
    }
    return n;
}
