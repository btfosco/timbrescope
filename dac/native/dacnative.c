/*
 * dacnative.c: the compiled inner loops of Timbrescope's DAC measurements [design 5.5, 8.2, 14, Decision 10].
 *
 * C99, standard headers only, no use of Python's own interface: loaded with ctypes by dac/native/__init__.py.
 *
 * Built with: cc -O2 -std=c99 -fPIC -ffp-contract=off -fno-fast-math, plus -dynamiclib on macOS or -shared elsewhere.
 * (The cached library is named by this file's hash, so the flags are written here: change them in both places.)
 * Contraction must stay off: a fused multiply-add rounds once where Python rounds twice, and the bits would differ.
 *
 * 1. The two 1-bit modulator loops. dac/dsd/reference.py is THE definition; every expression below is that module's,
 *    evaluated in the same order in double precision (a + b + c is (a + b) + c), so the bits agree [design T28]. Its
 *    docstring gives the steps and the sources (the error-feedback loop of [Lipshitz & Vanderkooy 2001, Fig. 1, p.2],
 *    the integrator chain of [Reiss 2008, eq. 28], SplitMix64 for the dither).
 *    Counts are the reference's too, including how Python's max() and min() pick among their arguments (the first
 *    is kept unless a later one compares greater, or less), so even a run whose states reach inf or NaN agrees.
 * 2. The resampler's row kernel (the table of dac/clock/resample.py's kernel_table; the program's own method
 *    [design 8.2]): for each output position p, i = floor(p), u = p - i,
 *    y = sum over j of x[i - R + 1 + j] K(u, j), x outside [0, len) taken as zero, K interpolated between the rows
 *    of a table of the kernel at fractions (r - 1) / n_frac: linearly (order 1) or by four-point Lagrange (order 3,
 *    the standard cubic interpolation through four equally spaced rows).
 */
#include <math.h>
#include <stddef.h>
#include <stdint.h>

#define DACNATIVE_ABI 1
#define TRACE_BLOCK 4096        /* dac.dsd.reference.TRACE_BLOCK: samples per entry of state_trace_max */

#define SPLITMIX_GAMMA UINT64_C(0x9E3779B97F4A7C15)
#define SPLITMIX_MUL1 UINT64_C(0xBF58476D1CE4E5B9)
#define SPLITMIX_MUL2 UINT64_C(0x94D049BB133111EB)

int dacnative_abi(void) { return DACNATIVE_ABI; }

int dacnative_trace_block(void) { return TRACE_BLOCK; }

/* SplitMix64 (Steele, Lea and Flood, 2014; written out in dac/dsd/reference.py): the next state, and
 * u = (z >> 11) * 2^-53 (a 53-bit integer converts to double exactly). */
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

/* For a test: n uniforms from SplitMix64 started at seed. */
void dacnative_splitmix(uint64_t seed, int64_t n, double *out)
{
    uint64_t s = seed;
    int64_t i;
    for (i = 0; i < n; i++)
        out[i] = splitmix_uniform(&s);
}

/* Python's max(seq) over n >= 1 doubles: the first, replaced by each later one that compares greater. */
static double py_max(const double *a, int64_t n)
{
    double m = a[0];
    int64_t k;
    for (k = 1; k < n; k++)
        if (a[k] > m)
            m = a[k];
    return m;
}

/* Python's min(seq), the same way with "less". */
static double py_min(const double *a, int64_t n)
{
    double m = a[0];
    int64_t k;
    for (k = 1; k < n; k++)
        if (a[k] < m)
            m = a[k];
    return m;
}

/* Whether any of n states is not a number: such a block's largest is infinity (dac.dsd.reference, state_trace_max). */
static int any_nan(const double *a, int64_t n)
{
    int64_t k;
    for (k = 0; k < n; k++)
        if (isnan(a[k]))
            return 1;
    return 0;
}

/*
 * The error-feedback loop (reference._run_error_feedback). sos: ns sections of (b0, b1, b2, a1, a2). s1, s2:
 * scratch of ns doubles each (zeroed here). bits: n bytes. trace: ceil(n / TRACE_BLOCK) doubles.
 * Returns 0, or -1 for arguments it cannot use.
 */
int dacnative_error_feedback(const double *x, int64_t n, const double *sos, int64_t ns, double gain, double step,
                             double pp, uint64_t seed, uint8_t *bits, double *trace, double *s1, double *s2,
                             int64_t *overloads_out, double *max_state_out, double *q_max_out)
{
    const double half = step * 0.5;
    const double amp = pp * step;
    const int use_d = pp != 0.0;
    uint64_t rng = seed;
    double e_prev = 0.0, q_max = 0.0, max_state = 0.0, block_max = 0.0;
    int64_t overloads = 0, i, j, nt = 0;

    if (n < 0 || ns < 1)
        return -1;
    for (j = 0; j < ns; j++) {
        s1[j] = 0.0;
        s2[j] = 0.0;
    }
    for (i = 0; i < n; i++) {
        double u = e_prev, h, d, w, y, aw, m, cand[4];
        for (j = 0; j < ns; j++) {
            const double *c = sos + 5 * j;      /* b0, b1, b2, a1, a2 */
            double out = c[0] * u + s1[j];
            s1[j] = c[1] * u - c[3] * out + s2[j];
            s2[j] = c[2] * u - c[4] * out;
            u = out;
        }
        h = gain * u;
        if (use_d)
            d = amp * (splitmix_uniform(&rng) - 0.5);
        else
            d = 0.0;
        w = x[i] - h + d;
        if (w >= 0.0) {
            y = half;
            bits[i] = 1;
        } else {
            y = -half;
            bits[i] = 0;
        }
        e_prev = y - w + d;
        aw = (w < 0.0) ? -w : w;
        if (aw > q_max)
            q_max = aw;
        if (aw > step)
            overloads += 1;
        /* m = max(max(s1), -min(s1), max(s2), -min(s2)) */
        cand[0] = py_max(s1, ns);
        cand[1] = -py_min(s1, ns);
        cand[2] = py_max(s2, ns);
        cand[3] = -py_min(s2, ns);
        m = py_max(cand, 4);
        if (m > block_max)
            block_max = m;
        if ((i + 1) % TRACE_BLOCK == 0) {
            if (any_nan(s1, ns) || any_nan(s2, ns))
                block_max = INFINITY;
            trace[nt++] = block_max;
            if (block_max > max_state)
                max_state = block_max;
            block_max = 0.0;
        }
    }
    if (n % TRACE_BLOCK) {
        if (any_nan(s1, ns) || any_nan(s2, ns))
            block_max = INFINITY;
        trace[nt++] = block_max;
        if (block_max > max_state)
            max_state = block_max;
    }
    *overloads_out = overloads;
    *max_state_out = max_state;
    *q_max_out = q_max;
    return 0;
}

/*
 * The chain loop (reference._run_chain). c, g, clip: order doubles each (clip inf: no clipper). s: scratch of
 * order + 1 doubles (zeroed here; s[order] is the absent state after the last and stays 0.0). clips: order counts.
 * Returns 0, or -1 for arguments it cannot use.
 */
int dacnative_chain(const double *x, int64_t n, const double *c, const double *g, const double *clip, int64_t order,
                    double b0, double step, double pp, uint64_t seed, uint8_t *bits, double *trace, double *s,
                    int64_t *clips, int64_t *overloads_out, double *max_state_out, double *q_max_out)
{
    const double half = step * 0.5;
    const double amp = pp * step;
    const int use_d = pp != 0.0;
    uint64_t rng = seed;
    double q_max = 0.0, max_state = 0.0, block_max = 0.0;
    int64_t overloads = 0, i, k, nt = 0;
    int any_clip = 0;

    if (n < 0 || order < 1)
        return -1;
    for (k = 0; k <= order; k++)
        s[k] = 0.0;
    for (k = 0; k < order; k++) {
        clips[k] = 0;
        if (!isinf(clip[k]))
            any_clip = 1;
    }
    for (i = 0; i < n; i++) {
        double v, d, q, y, t, aq, m, cand[2];
        v = c[0] * s[0];
        for (k = 1; k < order; k++)
            v = v + c[k] * s[k];
        if (use_d)
            d = amp * (splitmix_uniform(&rng) - 0.5);
        else
            d = 0.0;
        q = v + d;
        if (q >= 0.0) {
            y = half;
            bits[i] = 1;
        } else {
            y = -half;
            bits[i] = 0;
        }
        for (k = order - 1; k >= 1; k--) {
            t = s[k] + s[k - 1];
            if (g[k] != 0.0)
                t = t - g[k] * s[k + 1];
            if (any_clip && !isinf(clip[k])) {
                const double cl = clip[k];
                if (t > cl) {
                    t = cl;
                    clips[k] += 1;
                } else if (t < -cl) {
                    t = -cl;
                    clips[k] += 1;
                }
            }
            s[k] = t;
        }
        t = s[0] + b0 * x[i] - y;
        if (g[0] != 0.0)
            t = t - g[0] * s[1];
        if (any_clip && !isinf(clip[0])) {
            const double cl = clip[0];
            if (t > cl) {
                t = cl;
                clips[0] += 1;
            } else if (t < -cl) {
                t = -cl;
                clips[0] += 1;
            }
        }
        s[0] = t;
        aq = (q < 0.0) ? -q : q;
        if (aq > q_max)
            q_max = aq;
        if (aq > step)
            overloads += 1;
        /* m = max(max(s), -min(s)) over s[0..order], the trailing 0.0 included as the reference has it */
        cand[0] = py_max(s, order + 1);
        cand[1] = -py_min(s, order + 1);
        m = py_max(cand, 2);
        if (m > block_max)
            block_max = m;
        if ((i + 1) % TRACE_BLOCK == 0) {
            if (any_nan(s, order + 1))
                block_max = INFINITY;
            trace[nt++] = block_max;
            if (block_max > max_state)
                max_state = block_max;
            block_max = 0.0;
        }
    }
    if (n % TRACE_BLOCK) {
        if (any_nan(s, order + 1))
            block_max = INFINITY;
        trace[nt++] = block_max;
        if (block_max > max_state)
            max_state = block_max;
    }
    *overloads_out = overloads;
    *max_state_out = max_state;
    *q_max_out = q_max;
    return 0;
}

/*
 * The resampler's row kernel (dac/clock/resample.py; [design 8.2]). x: nx input samples. pos: np output positions
 * in fractional input
 * frames (finite; the caller checks). table: (n_frac + 4) rows of 2 * reach taps, row r the kernel at fraction
 * (r - 1) / n_frac. order 1: linear between rows r0 = floor(u n_frac) + 1 and r0 + 1; order 3: four-point Lagrange
 * over rows r0 - 1 .. r0 + 2 at u n_frac. Returns 0, or -1 for arguments it cannot use.
 */
int dacnative_resample_rows(const double *x, int64_t nx, const double *pos, int64_t np, const double *table,
                            int64_t n_frac, int64_t reach, int order, double *out)
{
    const int64_t taps = 2 * reach;
    int64_t o;

    if (nx < 0 || np < 0 || n_frac < 1 || reach < 1 || (order != 1 && order != 3))
        return -1;
    for (o = 0; o < np; o++) {
        const double p = pos[o];
        const double fl = floor(p);
        const double u = p - fl;                  /* exact, in [0, 1) */
        const double sf = u * (double)n_frac;
        const double rf = floor(sf);
        const double t = sf - rf;                 /* where between row r0 and r0 + 1 */
        const int64_t r0 = (int64_t)rf + 1;       /* 1 .. n_frac + 1: rows r0 - 1 .. r0 + 2 lie in the table */
        const int64_t base = (int64_t)fl - reach + 1;
        int64_t jlo = 0, jhi = taps, j;
        double acc = 0.0;

        if (base < 0)
            jlo = -base;
        if (base + taps > nx)
            jhi = nx - base;
        if (order == 1) {
            const double w0 = 1.0 - t, w1 = t;
            const double *t0 = table + r0 * taps, *t1 = t0 + taps;
            for (j = jlo; j < jhi; j++)
                acc += x[base + j] * (w0 * t0[j] + w1 * t1[j]);
        } else {
            const double wm = -t * (t - 1.0) * (t - 2.0) / 6.0;
            const double w0 = (t + 1.0) * (t - 1.0) * (t - 2.0) / 2.0;
            const double w1 = -(t + 1.0) * t * (t - 2.0) / 2.0;
            const double w2 = (t + 1.0) * t * (t - 1.0) / 6.0;
            const double *tm = table + (r0 - 1) * taps, *t0 = tm + taps, *t1 = t0 + taps, *t2 = t1 + taps;
            for (j = jlo; j < jhi; j++)
                acc += x[base + j] * (wm * tm[j] + w0 * t0[j] + w1 * t1[j] + w2 * t2[j]);
        }
        out[o] = acc;
    }
    return 0;
}
