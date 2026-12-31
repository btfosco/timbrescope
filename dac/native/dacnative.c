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
 * 3. The audio device's callback (dac/sink/coreaudio.py; the program's own): a ring of 32-bit float frames that
 *    Python fills ahead (one writer, one reader, no lock: positions published with __atomic release stores and read
 *    with acquire loads), the callback that copies frames out of it into the device's buffers and fills silence
 *    when the ring runs short, and a listener that counts the overloads the device reports. Nothing in the callback
 *    allocates, locks or calls Python. Its signature is Core Audio's AudioDeviceIOProc, with AudioBufferList
 *    mirrored below in standard types (CoreAudioBaseTypes.h lays it out with natural alignment). The suite drains
 *    the same ring through dacnative_ring_pull, the very function the callback calls.
 */
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define DACNATIVE_ABI 4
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
 * The chain loop (reference._run_chain), one piece of a run: n inputs from where the state left off. c, g, clip:
 * order doubles each (clip inf: no clipper). s: order + 1 doubles, the states (s[order] is the absent state after the
 * last and stays 0.0). st: what else the loop carries from piece to piece, all zero at the start of a run but the
 * dither generator's state (the seed). clips: order counts, carried too. trace: this piece's entries, one for each
 * block of TRACE_BLOCK samples of the RUN that ends in it, and with `last` one for a short block at the run's end; at
 * most (n / TRACE_BLOCK) + 2. The bits and counts of a run are the same however it is cut into pieces.
 * Returns the number of entries written to trace, or -1 for arguments it cannot use.
 */
typedef struct {
    uint64_t rng;               /* the dither generator */
    int64_t index;              /* samples run so far */
    int64_t overloads;
    double q_max, max_state;
    double block_max;           /* the largest state so far in the block under way */
} chain_state;

int dacnative_chain_state_size(void) { return (int)sizeof(chain_state); }

int64_t dacnative_chain_piece(const double *x, int64_t n, const double *c, const double *g, const double *clip,
                              int64_t order, double b0, double step, double pp, uint8_t *bits, double *trace,
                              double *s, int64_t *clips, chain_state *st, int last)
{
    const double half = step * 0.5;
    const double amp = pp * step;
    const int use_d = pp != 0.0;
    uint64_t rng = st->rng;
    double q_max = st->q_max, max_state = st->max_state, block_max = st->block_max;
    int64_t overloads = st->overloads, at = st->index, i, k, nt = 0;
    int any_clip = 0;

    if (n < 0 || order < 1 || at < 0)
        return -1;
    for (k = 0; k < order; k++)
        if (!isinf(clip[k]))
            any_clip = 1;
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
        at += 1;
        if (at % TRACE_BLOCK == 0) {
            if (any_nan(s, order + 1))
                block_max = INFINITY;
            trace[nt++] = block_max;
            if (block_max > max_state)
                max_state = block_max;
            block_max = 0.0;
        }
    }
    if (last && at % TRACE_BLOCK) {
        if (any_nan(s, order + 1))
            block_max = INFINITY;
        trace[nt++] = block_max;
        if (block_max > max_state)
            max_state = block_max;
    }
    st->rng = rng;
    st->index = at;
    st->overloads = overloads;
    st->q_max = q_max;
    st->max_state = max_state;
    st->block_max = block_max;
    return nt;
}

/*
 * The chain loop, a whole run in one call. s: scratch of order + 1 doubles (zeroed here); trace: ceil(n / TRACE_BLOCK)
 * doubles; clips: order counts. Returns 0, or -1 for arguments it cannot use.
 */
int dacnative_chain(const double *x, int64_t n, const double *c, const double *g, const double *clip, int64_t order,
                    double b0, double step, double pp, uint64_t seed, uint8_t *bits, double *trace, double *s,
                    int64_t *clips, int64_t *overloads_out, double *max_state_out, double *q_max_out)
{
    chain_state st = {0};
    int64_t k;

    if (n < 0 || order < 1)
        return -1;
    st.rng = seed;
    for (k = 0; k <= order; k++)
        s[k] = 0.0;
    for (k = 0; k < order; k++)
        clips[k] = 0;
    if (dacnative_chain_piece(x, n, c, g, clip, order, b0, step, pp, bits, trace, s, clips, &st, 1) < 0)
        return -1;
    *overloads_out = st.overloads;
    *max_state_out = st.max_state;
    *q_max_out = st.q_max;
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

/*
 * 3. The audio device's ring and callback.
 *
 * Positions w (frames written) and r (frames read) only ever grow; the writer publishes w after the frames are in
 * place, the reader publishes r after it has copied them out. The counts are written by the reader alone (the
 * overloads by the listener alone) and read by Python at any time.
 */
typedef struct {
    float *buf;              /* capacity * channels floats, interleaved */
    int64_t capacity;        /* frames */
    int64_t channels;
    int64_t w;               /* frames written (writer) */
    int64_t r;               /* frames read (reader) */
    int64_t ended;           /* the writer has no more frames (silence after them is not an underrun) */
    int64_t delivered;       /* frames copied out of the ring */
    int64_t silent;          /* frames filled with silence because the ring was short before the end */
    int64_t underruns;       /* callbacks that found the ring short before the end */
    int64_t overloads;       /* overloads the device reported */
    int64_t callbacks;       /* callbacks made */
    int64_t faults;          /* callbacks handed another buffer layout than the one started for (silence written) */
    int64_t listening;       /* the overload listener is registered (else overloads are not counted) */
    int64_t nbuf;            /* the layout the callback was started for: buffers, and channels of each */
    uint32_t chans[16];
} dac_ring;

/* Core Audio's AudioBuffer and AudioBufferList, in standard types. */
typedef struct { uint32_t channels; uint32_t bytes; void *data; } dac_audio_buffer;
typedef struct { uint32_t count; dac_audio_buffer buffers[1]; } dac_audio_buffer_list;

void *dacnative_ring_new(int64_t capacity, int64_t channels)
{
    dac_ring *g;
    if (capacity < 1 || channels < 1 || channels > 64)
        return NULL;
    g = (dac_ring *)calloc(1, sizeof(dac_ring));
    if (g == NULL)
        return NULL;
    g->buf = (float *)calloc((size_t)(capacity * channels), sizeof(float));
    if (g->buf == NULL) {
        free(g);
        return NULL;
    }
    g->capacity = capacity;
    g->channels = channels;
    return g;
}

void dacnative_ring_free(void *ring)
{
    dac_ring *g = (dac_ring *)ring;
    if (g == NULL)
        return;
    free(g->buf);
    free(g);
}

/* The buffer layout the callback is started for: nbuf buffers, chans[b] channels each. Returns 0, or -1. */
int dacnative_ring_layout(void *ring, int64_t nbuf, const uint32_t *chans)
{
    dac_ring *g = (dac_ring *)ring;
    int64_t b;
    if (g == NULL || nbuf < 0 || nbuf > 16 || (nbuf > 0 && chans == NULL))
        return -1;
    for (b = 0; b < nbuf; b++)
        g->chans[b] = chans[b];
    g->nbuf = nbuf;
    return 0;
}

void dacnative_ring_set_listening(void *ring, int64_t on)
{
    dac_ring *g = (dac_ring *)ring;
    if (g != NULL)
        __atomic_store_n(&g->listening, on ? 1 : 0, __ATOMIC_RELEASE);
}

/* Room for this many frames now (the writer's view). */
int64_t dacnative_ring_space(void *ring)
{
    dac_ring *g = (dac_ring *)ring;
    int64_t r;
    if (g == NULL)
        return -1;
    r = __atomic_load_n(&g->r, __ATOMIC_ACQUIRE);
    return g->capacity - (g->w - r);
}

/* Write up to n frames of interleaved floats; returns how many went in (as many as there is room for). */
int64_t dacnative_ring_write(void *ring, const float *frames, int64_t n)
{
    dac_ring *g = (dac_ring *)ring;
    int64_t r, w, room, k, a, first;
    if (g == NULL || n < 0 || (n > 0 && frames == NULL))
        return -1;
    r = __atomic_load_n(&g->r, __ATOMIC_ACQUIRE);
    w = g->w;
    room = g->capacity - (w - r);
    k = n < room ? n : room;
    if (k <= 0)
        return 0;
    a = w % g->capacity;
    first = g->capacity - a;
    if (first > k)
        first = k;
    memcpy(g->buf + a * g->channels, frames, (size_t)(first * g->channels) * sizeof(float));
    if (k > first)
        memcpy(g->buf, frames + first * g->channels, (size_t)((k - first) * g->channels) * sizeof(float));
    __atomic_store_n(&g->w, w + k, __ATOMIC_RELEASE);
    return k;
}

void dacnative_ring_end(void *ring)
{
    dac_ring *g = (dac_ring *)ring;
    if (g != NULL)
        __atomic_store_n(&g->ended, 1, __ATOMIC_RELEASE);
}

/* The counts, in order: written, read, delivered, silent, underruns, overloads, callbacks, ended, faults, listening.
 * The end mark is loaded before the write position: an end seen means every frame before it is seen too. */
void dacnative_ring_counts(void *ring, int64_t *out)
{
    dac_ring *g = (dac_ring *)ring;
    if (g == NULL || out == NULL)
        return;
    out[7] = __atomic_load_n(&g->ended, __ATOMIC_ACQUIRE);
    out[0] = __atomic_load_n(&g->w, __ATOMIC_ACQUIRE);
    out[1] = __atomic_load_n(&g->r, __ATOMIC_ACQUIRE);
    out[2] = __atomic_load_n(&g->delivered, __ATOMIC_ACQUIRE);
    out[3] = __atomic_load_n(&g->silent, __ATOMIC_ACQUIRE);
    out[4] = __atomic_load_n(&g->underruns, __ATOMIC_ACQUIRE);
    out[5] = __atomic_load_n(&g->overloads, __ATOMIC_ACQUIRE);
    out[6] = __atomic_load_n(&g->callbacks, __ATOMIC_ACQUIRE);
    out[8] = __atomic_load_n(&g->faults, __ATOMIC_ACQUIRE);
    out[9] = __atomic_load_n(&g->listening, __ATOMIC_ACQUIRE);
}

/*
 * The reader: fill nbuf buffers of frames frames each, buffer b holding chans[b] interleaved channels, from the
 * ring's channels in order (ring channel c goes to the c-th device channel counted across the buffers; device
 * channels past the ring's get silence). Returns the frames that came from the ring.
 */
static int64_t ring_pull(dac_ring *g, float **bufs, const uint32_t *chans, uint32_t nbuf, int64_t frames)
{
    /* the end mark first: when it is seen, the last write before it is seen too (no uncounted gap) */
    int64_t ended = __atomic_load_n(&g->ended, __ATOMIC_ACQUIRE);
    int64_t w = __atomic_load_n(&g->w, __ATOMIC_ACQUIRE);
    int64_t r = g->r;
    int64_t have = w - r, k = have < frames ? have : frames, i;
    uint32_t b;
    if (k < 0)
        k = 0;
    for (i = 0; i < frames; i++) {
        int64_t c0 = 0;
        const float *src = (i < k) ? g->buf + ((r + i) % g->capacity) * g->channels : NULL;
        for (b = 0; b < nbuf; b++) {
            uint32_t c;
            float *dst = bufs[b] + i * (int64_t)chans[b];
            for (c = 0; c < chans[b]; c++) {
                int64_t rc = c0 + c;
                dst[c] = (src != NULL && rc < g->channels) ? src[rc] : 0.0f;
            }
            c0 += chans[b];
        }
    }
    __atomic_store_n(&g->r, r + k, __ATOMIC_RELEASE);
    __atomic_store_n(&g->delivered, g->delivered + k, __ATOMIC_RELEASE);
    if (k < frames && !ended) {
        __atomic_store_n(&g->silent, g->silent + (frames - k), __ATOMIC_RELEASE);
        __atomic_store_n(&g->underruns, g->underruns + 1, __ATOMIC_RELEASE);
    }
    __atomic_store_n(&g->callbacks, g->callbacks + 1, __ATOMIC_RELEASE);
    return k;
}

/* For the suite and the fake device: one callback's worth into a single interleaved buffer of `chans` channels. */
int64_t dacnative_ring_pull(void *ring, float *out, int64_t frames, int64_t chans)
{
    float *bufs[1];
    uint32_t ch[1];
    if (ring == NULL || out == NULL || frames < 0 || chans < 1)
        return -1;
    bufs[0] = out;
    ch[0] = (uint32_t)chans;
    return ring_pull((dac_ring *)ring, bufs, ch, 1, frames);
}

#define DAC_MAX_BUFFERS 16
#define DAC_OVERLOAD_SELECTOR 0x6F766572u        /* 'over': kAudioDeviceProcessorOverload */

/* Silence into every buffer of the list (none skipped, none past the list), as far as each says it holds. */
static void silence_all(dac_audio_buffer_list *list)
{
    uint32_t b;
    for (b = 0; b < list->count; b++)
        if (list->buffers[b].data != NULL)
            memset(list->buffers[b].data, 0, list->buffers[b].bytes);
}

/* Core Audio's AudioDeviceIOProc. Every output buffer is float32 (the device's callback format, read back before the
 * callback is started), laid out as the ring was told (dacnative_ring_layout). On any other layout (another count
 * of buffers or channels, a null buffer, byte sizes that disagree with one another or with whole float frames) it
 * writes silence to every buffer it is given and counts a fault, which fails the play. */
int32_t dacnative_ioproc(uint32_t device, const void *now, const void *input, const void *input_time,
                         void *output, const void *output_time, void *client)
{
    dac_ring *g = (dac_ring *)client;
    dac_audio_buffer_list *list = (dac_audio_buffer_list *)output;
    float *bufs[DAC_MAX_BUFFERS];
    uint32_t chans[DAC_MAX_BUFFERS];
    uint32_t n, b;
    int64_t frames = -1;
    int bad = 0;
    (void)device; (void)now; (void)input; (void)input_time; (void)output_time;
    if (list == NULL)
        return 0;
    if (g == NULL) {
        silence_all(list);
        return 0;
    }
    n = list->count;
    if (n == 0 || n > DAC_MAX_BUFFERS || (int64_t)n != g->nbuf)
        bad = 1;
    for (b = 0; !bad && b < n; b++) {
        int64_t f;
        uint32_t ch = list->buffers[b].channels, bytes = list->buffers[b].bytes;
        if (list->buffers[b].data == NULL || ch == 0 || ch != g->chans[b] || bytes % (ch * sizeof(float)) != 0) {
            bad = 1;
            break;
        }
        f = (int64_t)(bytes / (ch * sizeof(float)));
        if (frames >= 0 && f != frames) {
            bad = 1;
            break;
        }
        frames = f;
        bufs[b] = (float *)list->buffers[b].data;
        chans[b] = ch;
    }
    if (bad) {
        silence_all(list);
        __atomic_add_fetch(&g->faults, 1, __ATOMIC_ACQ_REL);
        return 0;
    }
    if (frames > 0)
        ring_pull(g, bufs, chans, n, frames);
    return 0;
}

/* For the suite: the callback handed a buffer list of nbuf interleaved float buffers, chans[b] channels and bytes[b]
 * bytes each (data[b] may be NULL), as Core Audio would hand it. Returns 0. */
int dacnative_ioproc_test(void *ring, int64_t nbuf, const uint32_t *chans, const uint32_t *bytes, float **data)
{
    struct { uint32_t count; dac_audio_buffer buffers[DAC_MAX_BUFFERS + 4]; } list;
    int64_t b;
    if (nbuf < 0 || nbuf > DAC_MAX_BUFFERS + 4)
        return -1;
    list.count = (uint32_t)nbuf;
    for (b = 0; b < nbuf; b++) {
        list.buffers[b].channels = chans[b];
        list.buffers[b].bytes = bytes[b];
        list.buffers[b].data = data[b];
    }
    return dacnative_ioproc(0, NULL, NULL, NULL, &list, NULL, ring);
}

/* Core Audio's AudioObjectPropertyListenerProc, added for the device's overload property alone. */
int32_t dacnative_overload_listener(uint32_t object, uint32_t count, const void *addresses, void *client)
{
    dac_ring *g = (dac_ring *)client;
    const uint32_t *a = (const uint32_t *)addresses;      /* AudioObjectPropertyAddress: selector, scope, element */
    uint32_t k;
    (void)object;
    if (g == NULL || a == NULL)
        return 0;
    for (k = 0; k < count; k++)
        if (a[3 * k] == DAC_OVERLOAD_SELECTOR) {           /* only the property it was added for */
            __atomic_add_fetch(&g->overloads, 1, __ATOMIC_ACQ_REL);
            break;
        }
    return 0;
}

/* For a test of the listener without a device: called for property `selector`. */
void dacnative_ring_overload(void *ring, uint32_t selector)
{
    uint32_t addr[3];
    addr[0] = selector;
    addr[1] = 0x676C6F62u;                                 /* 'glob' */
    addr[2] = 0;
    dacnative_overload_listener(0, 1, addr, ring);
}
