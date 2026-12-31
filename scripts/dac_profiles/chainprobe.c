/*
 * chainprobe.c: the DSD chain loop's update as dac/native/dacnative.c has it (dacnative_chain, which is
 * dac/dsd/reference.py's definition), with what the profile tables need and the program's loop does not report:
 * each state's largest magnitude (after its clipper), the sample and state of the first clip, and a stop at the first
 * clip on one of the first `early` states (the run is void then, and nothing after it counts).
 *
 * Every expression is dacnative_chain_piece's, in the same order, so the bits and counts agree with it bit for bit up
 * to the stop (tests/test_dac_profile_scripts.py and tests/test_dsd_pieces.py hold that). A run may be given in pieces,
 * as there: `probe_run` is what goes on from one to the next. Built by profile_probe.py with the program's own compiler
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

/* What a run carries from piece to piece. All zero at its start but the dither generator (the seed) and first_i,
 * first_k and void_i (-1). */
typedef struct {
    double s[64];               /* the states; s[order] is the absent state after the last and stays 0.0 */
    double smax[64];            /* each state's largest magnitude, after its clipper */
    int64_t clips[64];
    uint64_t rng;
    int64_t index;              /* samples run so far */
    int64_t first_i, first_k;   /* the first clip's sample and state, -1 when none */
    int64_t void_i;             /* the sample of the first early clip, -1 when none: the run is not void */
    int64_t overloads;          /* quantiser overloads, |q| > step */
} probe_run;

int chainprobe_size(void) { return (int)sizeof(probe_run); }

/*
 * x: the next n inputs; c, g, clip: order doubles each (clip inf: no clipper); order at most 63. bits: n bytes, or NULL
 * when they are not wanted. Returns the samples run of this piece: n, or one past the first early clip, after which
 * the run is over; -1 for arguments it cannot use.
 */
int64_t chainprobe(const double *x, int64_t n, const double *c, const double *g, const double *clip, int64_t order,
                   double b0, double step, double pp, int64_t early, uint8_t *bits, probe_run *r)
{
    double *s = r->s;
    const double half = step * 0.5, amp = pp * step;
    uint64_t rng = r->rng;
    const int64_t start = r->index;
    int64_t i, k;

    if (n < 0 || order < 1 || order > 63 || r->void_i >= 0)
        return -1;
    for (i = 0; i < n; i++) {
        double v = c[0] * s[0], d, q, y, t;
        for (k = 1; k < order; k++)
            v = v + c[k] * s[k];
        d = pp != 0.0 ? amp * (splitmix_uniform(&rng) - 0.5) : 0.0;
        q = v + d;
        y = q >= 0.0 ? half : -half;
        if (bits)
            bits[i] = q >= 0.0;
        if ((q < 0 ? -q : q) > step)
            r->overloads += 1;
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
                r->clips[k] += 1;
                /* the first clip: the earliest sample, and on it the lowest state */
                if (r->first_i < 0) {
                    r->first_i = start + i;
                    r->first_k = k;
                } else if (r->first_i == start + i && k < r->first_k) {
                    r->first_k = k;
                }
                if (k < early && r->void_i < 0)
                    r->void_i = start + i;
            }
            s[k] = t;
            if ((t < 0 ? -t : t) > r->smax[k])
                r->smax[k] = t < 0 ? -t : t;
        }
        if (r->void_i >= 0) {
            i += 1;
            break;
        }
    }
    r->rng = rng;
    r->index = start + i;
    return i;
}
