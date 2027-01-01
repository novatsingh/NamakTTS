// What the Mac gets from its matrix unit and from Accelerate, for x86-64 with AVX2, FMA and F16C: the 16-bit
// matrix product, the 32-bit one, and the real transforms. Same names and contracts, so the Blood side is the
// same on both. Nothing here uses AVX-512.
#include <immintrin.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define AVX2 __attribute__((target("avx2,fma,f16c")))

// Says so and stops on a processor without AVX2, before any of it runs.
__attribute__((constructor)) static void need_avx2(void) {
    __builtin_cpu_init();
    if (__builtin_cpu_supports("avx2") && __builtin_cpu_supports("fma") && __builtin_cpu_supports("f16c")) return;
    fputs("this program needs a processor with AVX2, FMA and F16C\n", stderr);
    exit(1);
}

// Room that grows to the largest call and is kept, so that nothing is allocated per sentence.
static float *room(float **kept, size_t *size, size_t want) {
    if (*size < want) {
        free(*kept);
        if (posix_memalign((void **)kept, 64, want * sizeof(float))) abort();
        *size = want;
    }
    return *kept;
}

// out = a * w + bias for `blocks` blocks of 32 rows, as `voca_mul16` in matrix.c: `a` is lines of 16-bit
// numbers `a_step` apart, one for each of `k` inputs, and with `taps` over 1 each row also sees the rows after
// it; `w` has a row of `n` weights for each input and tap, `w_step` apart; `out` is lines (`turned`) or rows,
// `out_step` apart. The sums are kept in 32 bits and rounded to 16 at the end.
//
// Four rows and 24 results at a time: twelve sums in registers, each input's weights turned to 32 bits once
// and used for all four rows.
AVX2 void voca_mul16(const uint16_t *a, uint64_t a_step, uint64_t k, uint64_t taps, const uint16_t *w, uint64_t w_step,
                     const uint16_t *bias, uint64_t n, uint16_t *out, uint64_t out_step, uint64_t turned, uint64_t blocks) {
    static __thread float *kept;
    static __thread size_t size;
    const uint64_t inputs = k * taps;
    float *in = room(&kept, &size, inputs * 32);
    for (uint64_t b = 0; b < blocks; b++) {
        // This block's inputs in 32 bits: a line of 32 rows for each input and tap.
        for (uint64_t t = 0; t < taps; t++)
            for (uint64_t i = 0; i < k; i++) {
                const uint16_t *line = a + i * a_step + b * 32 + t;
                float *to = in + (t * k + i) * 32;
                for (int r = 0; r < 32; r += 8) _mm256_store_ps(to + r, _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(line + r))));
            }
        for (uint64_t c = 0; c < n; c += 24) {
            const int some = n - c >= 24 ? 3 : (int)((n - c + 7) / 8);
            for (int r = 0; r < 32; r += 4) {
                __m256 sum[4][3];
                for (int g = 0; g < some; g++) {
                    __m256 from = bias ? _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(bias + c + 8 * g))) : _mm256_setzero_ps();
                    for (int q = 0; q < 4; q++) sum[q][g] = from;
                }
                const uint16_t *row = w + c;
                const float *line = in + r;
                if (some == 3) {
                    for (uint64_t i = 0; i < inputs; i++, row += w_step, line += 32) {
                        const __m256 w0 = _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)row));
                        const __m256 w1 = _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(row + 8)));
                        const __m256 w2 = _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(row + 16)));
                        for (int q = 0; q < 4; q++) {
                            const __m256 x = _mm256_broadcast_ss(line + q);
                            sum[q][0] = _mm256_fmadd_ps(x, w0, sum[q][0]);
                            sum[q][1] = _mm256_fmadd_ps(x, w1, sum[q][1]);
                            sum[q][2] = _mm256_fmadd_ps(x, w2, sum[q][2]);
                        }
                    }
                } else {
                    for (uint64_t i = 0; i < inputs; i++, row += w_step, line += 32)
                        for (int g = 0; g < some; g++) {
                            const __m256 w0 = _mm256_cvtph_ps(_mm_loadu_si128((const __m128i *)(row + 8 * g)));
                            for (int q = 0; q < 4; q++) sum[q][g] = _mm256_fmadd_ps(_mm256_broadcast_ss(line + q), w0, sum[q][g]);
                        }
                }
                for (int q = 0; q < 4; q++)
                    for (int g = 0; g < some; g++) {
                        uint16_t half[8];
                        _mm_storeu_si128((__m128i *)half, _mm256_cvtps_ph(sum[q][g], _MM_FROUND_TO_NEAREST_INT | _MM_FROUND_NO_EXC));
                        const uint64_t first = c + 8 * g, count = n - first < 8 ? n - first : 8, at = b * 32 + r + q;
                        if (turned) for (uint64_t j = 0; j < count; j++) out[(first + j) * out_step + at] = half[j];
                        else memcpy(out + at * out_step + first, half, count * 2);
                    }
            }
        }
    }
}

// Whether more than half of the numbers in `m` rows of `k` are zero, as they are after a ReLU.
AVX2 static int mostly_zero(const float *a, int lda, int m, int k) {
    long zeros = 0;
    for (int r = 0; r < m; r++) {
        const float *x = a + (size_t)r * lda;
        for (int i = 0; i + 8 <= k; i += 8)
            zeros += __builtin_popcount(_mm256_movemask_ps(_mm256_cmp_ps(_mm256_loadu_ps(x + i), _mm256_setzero_ps(), _CMP_EQ_OQ)));
    }
    return 2 * zeros > (long)m * k;
}

// For each pattern of eight numbers in use, their places in order.
static uint8_t in_use[256][8];
__attribute__((constructor)) static void fill_in_use(void) {
    for (int mask = 0; mask < 256; mask++) {
        int count = 0;
        for (int i = 0; i < 8; i++) if (mask >> i & 1) in_use[mask][count++] = (uint8_t)i;
    }
}

// Writes the places of the numbers of `x` that are not zero to `at` and the numbers themselves to `val`, in
// order, and returns how many. Both need room for 8 more than `k`, which is a multiple of 8.
AVX2 static int used(const float *x, int k, int32_t *at, float *val) {
    int count = 0;
    const __m256 zero = _mm256_setzero_ps();
    for (int i = 0; i < k; i += 8) {
        const __m256 v = _mm256_loadu_ps(x + i);
        const int mask = _mm256_movemask_ps(_mm256_cmp_ps(v, zero, _CMP_NEQ_UQ));
        const __m256i order = _mm256_cvtepu8_epi32(_mm_loadl_epi64((const __m128i *)in_use[mask]));
        _mm256_storeu_si256((__m256i *)(at + count), _mm256_add_epi32(order, _mm256_set1_epi32(i)));
        _mm256_storeu_ps(val + count, _mm256_permutevar8x32_ps(v, order));
        count += __builtin_popcount(mask);
    }
    return count;
}

// c += a * b where most of `a` is zero: only the inputs that are not zero, each adding its row of weights to 32
// results kept in registers. Two rows side by side, each over its own inputs, so that one row's sums do not
// wait for themselves. A sum takes its inputs in the same order as with the zeros, so it comes out the same.
AVX2 static void sparse(int m, int n, int k, const float *a, int lda, const float *b, int ldb, float *c, int ldc) {
    static __thread int32_t *at;
    static __thread float *val;
    static __thread int size;
    if (size < k) {
        free(at); free(val);
        at = malloc(sizeof(int32_t) * 2 * (size_t)(k + 8)); val = malloc(sizeof(float) * 2 * (size_t)(k + 8));
        size = k;
    }
    const int32_t *a0 = at, *a1 = at + k + 8;
    const float *v0 = val, *v1 = val + k + 8;
    for (int r = 0; r < m; r += 2) {
        const int two = r + 1 < m;
        const int n0 = used(a + (size_t)r * lda, k, at, val);
        const int n1 = two ? used(a + (size_t)(r + 1) * lda, k, at + k + 8, val + k + 8) : 0;
        const int both = n0 < n1 ? n0 : n1;
        for (int j = 0; j < n; j += 32) {
            const float *bj = b + j;
            float *to = c + (size_t)r * ldc + j;
            if (n - j >= 32) {
                __m256 p0 = _mm256_setzero_ps(), p1 = p0, p2 = p0, p3 = p0, q0 = p0, q1 = p0, q2 = p0, q3 = p0;
                for (int t = 0; t < both; t++) {
                    const float *w0 = bj + (size_t)a0[t] * ldb, *w1 = bj + (size_t)a1[t] * ldb;
                    const __m256 x0 = _mm256_broadcast_ss(v0 + t), x1 = _mm256_broadcast_ss(v1 + t);
                    p0 = _mm256_fmadd_ps(x0, _mm256_loadu_ps(w0), p0); p1 = _mm256_fmadd_ps(x0, _mm256_loadu_ps(w0 + 8), p1);
                    p2 = _mm256_fmadd_ps(x0, _mm256_loadu_ps(w0 + 16), p2); p3 = _mm256_fmadd_ps(x0, _mm256_loadu_ps(w0 + 24), p3);
                    q0 = _mm256_fmadd_ps(x1, _mm256_loadu_ps(w1), q0); q1 = _mm256_fmadd_ps(x1, _mm256_loadu_ps(w1 + 8), q1);
                    q2 = _mm256_fmadd_ps(x1, _mm256_loadu_ps(w1 + 16), q2); q3 = _mm256_fmadd_ps(x1, _mm256_loadu_ps(w1 + 24), q3);
                }
                for (int t = both; t < n0; t++) {
                    const float *w = bj + (size_t)a0[t] * ldb;
                    const __m256 x = _mm256_broadcast_ss(v0 + t);
                    p0 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w), p0); p1 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 8), p1);
                    p2 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 16), p2); p3 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 24), p3);
                }
                for (int t = both; t < n1; t++) {
                    const float *w = bj + (size_t)a1[t] * ldb;
                    const __m256 x = _mm256_broadcast_ss(v1 + t);
                    q0 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w), q0); q1 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 8), q1);
                    q2 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 16), q2); q3 = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 24), q3);
                }
                _mm256_storeu_ps(to, _mm256_add_ps(p0, _mm256_loadu_ps(to))); _mm256_storeu_ps(to + 8, _mm256_add_ps(p1, _mm256_loadu_ps(to + 8)));
                _mm256_storeu_ps(to + 16, _mm256_add_ps(p2, _mm256_loadu_ps(to + 16))); _mm256_storeu_ps(to + 24, _mm256_add_ps(p3, _mm256_loadu_ps(to + 24)));
                if (two) {
                    to += ldc;
                    _mm256_storeu_ps(to, _mm256_add_ps(q0, _mm256_loadu_ps(to))); _mm256_storeu_ps(to + 8, _mm256_add_ps(q1, _mm256_loadu_ps(to + 8)));
                    _mm256_storeu_ps(to + 16, _mm256_add_ps(q2, _mm256_loadu_ps(to + 16))); _mm256_storeu_ps(to + 24, _mm256_add_ps(q3, _mm256_loadu_ps(to + 24)));
                }
            } else {
                // A last 8, 16 or 24 results, a row after the other.
                const int some = (n - j) / 8;
                for (int q = 0; q <= two; q++, to += ldc) {
                    const int32_t *list = q ? a1 : a0;
                    const float *vals = q ? v1 : v0;
                    __m256 sum[3];
                    for (int g = 0; g < some; g++) sum[g] = _mm256_setzero_ps();
                    for (int t = 0; t < (q ? n1 : n0); t++) {
                        const float *w = bj + (size_t)list[t] * ldb;
                        const __m256 x = _mm256_broadcast_ss(vals + t);
                        for (int g = 0; g < some; g++) sum[g] = _mm256_fmadd_ps(x, _mm256_loadu_ps(w + 8 * g), sum[g]);
                    }
                    for (int g = 0; g < some; g++) _mm256_storeu_ps(to + 8 * g, _mm256_add_ps(sum[g], _mm256_loadu_ps(to + 8 * g)));
                }
            }
        }
    }
}

// Adds to `m` rows of `c`, 24 results wide or `some` of them, `alpha` times the rows of `a` times the weights
// in `pack`: 24 for each of `k` inputs, side by side, so that they stay in the nearest cache while every row
// uses them. Four rows at a time, the twelve sums in registers.
AVX2 static void block(const float *pack, int k, int some, const float *a, int lda, int m, float alpha, float *c, int ldc) {
    for (int r = 0; r < m; r += 4) {
        // Past the last row, the last row again: worked out and not kept.
        const float *x[4];
        for (int q = 0; q < 4; q++) x[q] = a + (size_t)(r + q < m ? r + q : m - 1) * lda;
        __m256 sum[4][3];
        for (int q = 0; q < 4; q++) for (int g = 0; g < 3; g++) sum[q][g] = _mm256_setzero_ps();
        const float *w = pack;
        if (some > 16) {
            for (int i = 0; i < k; i++, w += 24) {
                const __m256 w0 = _mm256_loadu_ps(w), w1 = _mm256_loadu_ps(w + 8), w2 = _mm256_loadu_ps(w + 16);
                for (int q = 0; q < 4; q++) {
                    const __m256 v = _mm256_broadcast_ss(x[q] + i);
                    sum[q][0] = _mm256_fmadd_ps(v, w0, sum[q][0]);
                    sum[q][1] = _mm256_fmadd_ps(v, w1, sum[q][1]);
                    sum[q][2] = _mm256_fmadd_ps(v, w2, sum[q][2]);
                }
            }
        } else {
            // A last eight or sixteen results.
            for (int i = 0; i < k; i++, w += 24) {
                const __m256 w0 = _mm256_loadu_ps(w), w1 = _mm256_loadu_ps(w + 8);
                for (int q = 0; q < 4; q++) {
                    const __m256 v = _mm256_broadcast_ss(x[q] + i);
                    sum[q][0] = _mm256_fmadd_ps(v, w0, sum[q][0]);
                    sum[q][1] = _mm256_fmadd_ps(v, w1, sum[q][1]);
                }
            }
        }
        for (int q = 0; q < 4 && r + q < m; q++) {
            float *to = c + (size_t)(r + q) * ldc;
            if (some == 24) {
                const __m256 by = _mm256_set1_ps(alpha);
                for (int g = 0; g < 3; g++) _mm256_storeu_ps(to + 8 * g, _mm256_fmadd_ps(by, sum[q][g], _mm256_loadu_ps(to + 8 * g)));
            } else {
                float got[24];
                for (int g = 0; g < 3; g++) _mm256_storeu_ps(got + 8 * g, sum[q][g]);
                for (int e = 0; e < some; e++) to[e] += alpha * got[e];
            }
        }
    }
}

// c = alpha * a * b + beta * c for matrices in rows, as BLAS has it. Only what the package calls: `b` as it is
// or turned, `a` as it is. The weights of 24 results at a time are put side by side for `block`.
AVX2 void cblas_sgemm(int order, int turn_a, int turn_b, int m, int n, int k, float alpha, const float *a, int lda,
                      const float *b, int ldb, float beta, float *c, int ldc) {
    if (order != 101 || turn_a != 111) abort();
    static __thread float *kept;
    static __thread size_t size;
    float *pack = room(&kept, &size, (size_t)k * 24);
    if (beta != 1.0f) for (int r = 0; r < m; r++) for (int j = 0; j < n; j++) c[(size_t)r * ldc + j] *= beta;
    for (int j = 0; j < n; j += 24) {
        const int some = n - j < 24 ? n - j : 24;
        if (some < 24) memset(pack, 0, (size_t)k * 24 * sizeof(float));
        if (turn_b == 111) for (int i = 0; i < k; i++) memcpy(pack + i * 24, b + (size_t)i * ldb + j, (size_t)some * sizeof(float));
        else for (int e = 0; e < some; e++) for (int i = 0; i < k; i++) pack[i * 24 + e] = b[(size_t)(j + e) * ldb + i];
        block(pack, k, some, a, lda, m, alpha, c + j, ldc);
    }
}

// out = a * w + bias for `m` rows of `k` inputs and `n` results, in rows. `w` is `k` rows of `n` weights, and
// `packed` the same weights as `block` reads them, laid out once when the model was read: for each 24 results,
// `k` rows of 24, the last ones filled up with zeros.
AVX2 void voca_mul32(uint64_t m, uint64_t n, uint64_t k, const float *a, uint64_t lda, const float *w, const float *packed,
                     const float *bias, float *out, uint64_t ldc) {
    for (uint64_t r = 0; r < m; r++) memcpy(out + r * ldc, bias, n * sizeof(float));
    if (n % 8 == 0 && k % 8 == 0 && k >= 64 && mostly_zero(a, (int)lda, (int)m, (int)k)) {
        sparse((int)m, (int)n, (int)k, a, (int)lda, w, (int)n, out, (int)ldc);
        return;
    }
    for (uint64_t j = 0; j < n; j += 24)
        block(packed + j * k, (int)k, n - j < 24 ? (int)(n - j) : 24, a, (int)lda, (int)m, 1.0f, out + j, (int)ldc);
}

// A 64-bit number to the nearest 16-bit one. The compiler calls this for every 16-bit constant each time it is
// used, and its library's version takes a hundred steps; this one takes a few, with the same rounding.
AVX2 _Float16 __truncdfhf2(double x) {
    const __m128i half = _mm_cvtps_ph(_mm_set_ss((float)x), _MM_FROUND_TO_NEAREST_INT | _MM_FROUND_NO_EXC);
    uint16_t bits = (uint16_t)_mm_extract_epi16(half, 0);
    // Rounding to 32 bits first can land on the wrong side of a tie: try the neighbour the other way.
    const double got = _mm_cvtss_f32(_mm_cvtph_ps(half));
    if (got != x && (bits & 0x7c00) != 0x7c00) {
        const uint16_t other = (uint16_t)(((got < x) == (got >= 0 || bits == 0x8000)) ? bits + 1 : bits - 1);
        const double next = _mm_cvtss_f32(_mm_cvtph_ps(_mm_cvtsi32_si128(other)));
        const double a = fabs(got - x), b = fabs(next - x);
        if (b < a || (b == a && (other & 1) == 0)) bits = other;
    }
    _Float16 out;
    memcpy(&out, &bits, 2);
    return out;
}

// Whether 16-bit arithmetic is native here. It is not: each step would go through 32 bits and back.
uint64_t voca_narrow(void) { return 0; }

// There is one thread here whatever is asked.
int BLASSetThreading(unsigned mode) { (void)mode; return 0; }

// A real transform of `2 * m` samples, as vDSP's: forward it takes the even and the odd samples and gives twice
// the spectrum's real and imaginary parts for `m` parts, with the last part's real number where the first's
// imaginary one would be; backward it takes that and gives the even and odd samples, times `2 * m`.
//
// Inside it is a complex transform of `m` numbers, real and imaginary parts apart, eight at a time, in stages
// that each read one pair of arrays and write another and take the numbers four by four. That leaves them in
// their natural order with no reordering step, so that the step to and from the real spectrum is vector code too.
typedef struct {
    int m, forward;
    // The cosines and sines of every `m`th of a turn. The sines carry the direction's sign.
    float *cos, *sin;
    // For the stages whose runs are 1 and 4 long: one, two and three times the turn of each place in the first
    // quarter, as those stages read them.
    float *near_cos[2][3], *near_sin[2][3];
    // The quarter turns of the real spectrum's parts.
    float *part_cos, *part_sin;
    // Two pairs of arrays to work in.
    float *re[2], *im[2];
} Plan;

void *vDSP_DFT_zrop_CreateSetup(void *before, uint64_t length, int direction) {
    (void)before;
    const int m = (int)(length / 2), quarter = m / 4;
    if (m < 16 || (m & (m - 1))) abort();
    Plan *p = malloc(sizeof(Plan));
    p->m = m;
    p->forward = direction > 0;
    const double sign = direction > 0 ? 1 : -1;
    float *all;
    if (posix_memalign((void **)&all, 64, sizeof(float) * 11 * (size_t)m)) abort();
    p->cos = all; p->sin = all + m; p->part_cos = all + 2 * m; p->part_sin = all + 3 * m;
    for (int j = 0; j < m; j++) {
        p->cos[j] = (float)cos(2 * M_PI * j / m);
        p->sin[j] = (float)(sign * sin(2 * M_PI * j / m));
        p->part_cos[j] = (float)cos(M_PI * j / m);
        p->part_sin[j] = (float)sin(M_PI * j / m);
    }
    for (int t = 0; t < 2; t++) {
        p->re[t] = all + (4 + 2 * t) * m; p->im[t] = all + (5 + 2 * t) * m;
        const int run = t ? 4 : 1;
        for (int k = 0; k < 3; k++) {
            p->near_cos[t][k] = all + 8 * m + (t * 6 + k * 2) * quarter;
            p->near_sin[t][k] = p->near_cos[t][k] + quarter;
            for (int j = 0; j < quarter; j++) {
                const int at = (k + 1) * (j / run * run);
                p->near_cos[t][k][j] = p->cos[at];
                p->near_sin[t][k][j] = p->sin[at];
            }
        }
    }
    return p;
}

// Writes 32 numbers: runs of `run` (1 or 4) from each of the four in turn.
AVX2 static inline void deal(int run, __m256 a, __m256 b, __m256 c, __m256 d, float *to) {
    if (run == 1) {
        const __m256 ab = _mm256_unpacklo_ps(a, b), ab2 = _mm256_unpackhi_ps(a, b), cd = _mm256_unpacklo_ps(c, d), cd2 = _mm256_unpackhi_ps(c, d);
        a = _mm256_shuffle_ps(ab, cd, 0x44); b = _mm256_shuffle_ps(ab, cd, 0xEE);
        c = _mm256_shuffle_ps(ab2, cd2, 0x44); d = _mm256_shuffle_ps(ab2, cd2, 0xEE);
    }
    _mm256_storeu_ps(to, _mm256_permute2f128_ps(a, b, 0x20));
    _mm256_storeu_ps(to + 8, _mm256_permute2f128_ps(c, d, 0x20));
    _mm256_storeu_ps(to + 16, _mm256_permute2f128_ps(a, b, 0x31));
    _mm256_storeu_ps(to + 24, _mm256_permute2f128_ps(c, d, 0x31));
}

// One stage, from `x` to `y`: the numbers a, b, c, d a quarter of the array apart become a + b + c + d,
// (a - ib - c + id) turned once, (a - b + c - d) turned twice and (a + ib - c - id) turned three times, written
// one after another in runs of `run`. With the runs growing fourfold from 1 that is the transform, in order.
AVX2 static void four(const Plan *p, int run, const float *xr, const float *xi, float *yr, float *yi) {
    const int quarter = p->m / 4, step = run < 8 ? 8 : run, t = run == 4;
    // Backward, i becomes -i.
    const __m256 flip = p->forward ? _mm256_setzero_ps() : _mm256_set1_ps(-0.0f);
    for (int at = 0; at < quarter; at += step) {
        __m256 c1, s1, c2, s2, c3, s3;
        if (run < 8) {
            c1 = _mm256_loadu_ps(p->near_cos[t][0] + at); s1 = _mm256_loadu_ps(p->near_sin[t][0] + at);
            c2 = _mm256_loadu_ps(p->near_cos[t][1] + at); s2 = _mm256_loadu_ps(p->near_sin[t][1] + at);
            c3 = _mm256_loadu_ps(p->near_cos[t][2] + at); s3 = _mm256_loadu_ps(p->near_sin[t][2] + at);
        } else {
            c1 = _mm256_broadcast_ss(p->cos + at); s1 = _mm256_broadcast_ss(p->sin + at);
            c2 = _mm256_broadcast_ss(p->cos + 2 * at); s2 = _mm256_broadcast_ss(p->sin + 2 * at);
            c3 = _mm256_broadcast_ss(p->cos + 3 * at); s3 = _mm256_broadcast_ss(p->sin + 3 * at);
        }
        for (int q = at; q < at + step; q += 8) {
            const __m256 ar = _mm256_loadu_ps(xr + q), ai = _mm256_loadu_ps(xi + q);
            const __m256 br = _mm256_loadu_ps(xr + q + quarter), bi = _mm256_loadu_ps(xi + q + quarter);
            const __m256 cr = _mm256_loadu_ps(xr + q + 2 * quarter), ci = _mm256_loadu_ps(xi + q + 2 * quarter);
            const __m256 dr = _mm256_loadu_ps(xr + q + 3 * quarter), di = _mm256_loadu_ps(xi + q + 3 * quarter);
            const __m256 acr = _mm256_add_ps(ar, cr), aci = _mm256_add_ps(ai, ci), bdr = _mm256_add_ps(br, dr), bdi = _mm256_add_ps(bi, di);
            const __m256 er = _mm256_sub_ps(ar, cr), ei = _mm256_sub_ps(ai, ci);
            // i (b - d).
            const __m256 fr = _mm256_xor_ps(_mm256_sub_ps(di, bi), flip), fi = _mm256_xor_ps(_mm256_sub_ps(br, dr), flip);
            const __m256 gr = _mm256_sub_ps(acr, bdr), gi = _mm256_sub_ps(aci, bdi);
            const __m256 hr = _mm256_sub_ps(er, fr), hi = _mm256_sub_ps(ei, fi), kr = _mm256_add_ps(er, fr), ki = _mm256_add_ps(ei, fi);
            // Each times cos - i sin.
            const __m256 r0 = _mm256_add_ps(acr, bdr), i0 = _mm256_add_ps(aci, bdi);
            const __m256 r1 = _mm256_fmadd_ps(hr, c1, _mm256_mul_ps(hi, s1)), i1 = _mm256_fmsub_ps(hi, c1, _mm256_mul_ps(hr, s1));
            const __m256 r2 = _mm256_fmadd_ps(gr, c2, _mm256_mul_ps(gi, s2)), i2 = _mm256_fmsub_ps(gi, c2, _mm256_mul_ps(gr, s2));
            const __m256 r3 = _mm256_fmadd_ps(kr, c3, _mm256_mul_ps(ki, s3)), i3 = _mm256_fmsub_ps(ki, c3, _mm256_mul_ps(kr, s3));
            if (run < 8) {
                deal(run, r0, r1, r2, r3, yr + 4 * q);
                deal(run, i0, i1, i2, i3, yi + 4 * q);
            } else {
                float *tr = yr + 3 * at + q, *ti = yi + 3 * at + q;
                _mm256_storeu_ps(tr, r0); _mm256_storeu_ps(tr + run, r1); _mm256_storeu_ps(tr + 2 * run, r2); _mm256_storeu_ps(tr + 3 * run, r3);
                _mm256_storeu_ps(ti, i0); _mm256_storeu_ps(ti + run, i1); _mm256_storeu_ps(ti + 2 * run, i2); _mm256_storeu_ps(ti + 3 * run, i3);
            }
        }
    }
}

// All the stages, from `xr` and `xi` to `out_re` and `out_im`, through the plan's arrays in between, the
// first of them into pair `to`. Where `m` is not a power of four, a last stage takes the numbers two by two.
AVX2 static void stages(const Plan *p, const float *xr, const float *xi, float *out_re, float *out_im, int to) {
    const int m = p->m, half = m / 2;
    int run = 1;
    for (; 4 * run <= m; run *= 4, to ^= 1) {
        const int last = 4 * run == m;
        float *yr = last ? out_re : p->re[to], *yi = last ? out_im : p->im[to];
        four(p, run, xr, xi, yr, yi);
        xr = yr; xi = yi;
    }
    if (run == m) return;
    for (int q = 0; q < half; q += 8) {
        const __m256 ar = _mm256_loadu_ps(xr + q), ai = _mm256_loadu_ps(xi + q), br = _mm256_loadu_ps(xr + q + half), bi = _mm256_loadu_ps(xi + q + half);
        _mm256_storeu_ps(out_re + q, _mm256_add_ps(ar, br)); _mm256_storeu_ps(out_re + q + half, _mm256_sub_ps(ar, br));
        _mm256_storeu_ps(out_im + q, _mm256_add_ps(ai, bi)); _mm256_storeu_ps(out_im + q + half, _mm256_sub_ps(ai, bi));
    }
}

AVX2 void vDSP_DFT_Execute(const void *plan, const float *in_re, const float *in_im, float *out_re, float *out_im) {
    const Plan *p = plan;
    const int m = p->m;
    const __m256i back = _mm256_setr_epi32(7, 6, 5, 4, 3, 2, 1, 0);
    const __m256 minus = _mm256_set1_ps(-0.0f);
    if (p->forward) {
        // The even samples and i times the odd ones, as one complex signal of half the length. With E and O the
        // spectra of the two, its spectrum is Z[k] = E[k] + i O[k], and that of the whole is E[k] + w^k O[k].
        float *re = p->re[1], *im = p->im[1];
        // It ends in the second pair of arrays, so the stage before the last must write the first pair: with
        // an odd number of stages the first one writes the second.
        stages(p, in_re, in_im, re, im, (__builtin_ctz(m) + 1) / 2 & 1);
        out_re[0] = 2 * (re[0] + im[0]);
        out_im[0] = 2 * (re[0] - im[0]);
        // Z[k] and the conjugate of Z[m - k] give part k and, mirrored, part m - k: eight k upwards with the
        // eight they mirror, which run downwards. The middle part is written from both sides.
        for (int k = 1; k < m / 2; k += 8) {
            const __m256 ar = _mm256_loadu_ps(re + k), ai = _mm256_loadu_ps(im + k);
            const __m256 br = _mm256_permutevar8x32_ps(_mm256_loadu_ps(re + m - k - 7), back);
            const __m256 bi = _mm256_xor_ps(_mm256_permutevar8x32_ps(_mm256_loadu_ps(im + m - k - 7), back), minus);
            const __m256 sr = _mm256_add_ps(ar, br), si = _mm256_add_ps(ai, bi), dr = _mm256_sub_ps(ar, br), di = _mm256_sub_ps(ai, bi);
            const __m256 c = _mm256_loadu_ps(p->part_cos + k), s = _mm256_loadu_ps(p->part_sin + k);
            const __m256 t1 = _mm256_fmsub_ps(c, di, _mm256_mul_ps(s, dr)), t2 = _mm256_fmadd_ps(c, dr, _mm256_mul_ps(s, di));
            _mm256_storeu_ps(out_re + k, _mm256_add_ps(sr, t1));
            _mm256_storeu_ps(out_im + k, _mm256_sub_ps(si, t2));
            // For m - k the two swap and conjugate.
            _mm256_storeu_ps(out_re + m - k - 7, _mm256_permutevar8x32_ps(_mm256_sub_ps(sr, t1), back));
            _mm256_storeu_ps(out_im + m - k - 7, _mm256_permutevar8x32_ps(_mm256_xor_ps(_mm256_add_ps(si, t2), minus), back));
        }
    } else {
        float *re = p->re[1], *im = p->im[1];
        const float first = in_re[0], last = in_im[0];
        for (int k = 1; k < m / 2; k += 8) {
            const __m256 ar = _mm256_loadu_ps(in_re + k), ai = _mm256_loadu_ps(in_im + k);
            const __m256 br = _mm256_permutevar8x32_ps(_mm256_loadu_ps(in_re + m - k - 7), back);
            const __m256 bi = _mm256_xor_ps(_mm256_permutevar8x32_ps(_mm256_loadu_ps(in_im + m - k - 7), back), minus);
            const __m256 sr = _mm256_add_ps(ar, br), si = _mm256_add_ps(ai, bi), dr = _mm256_sub_ps(ar, br), di = _mm256_sub_ps(ai, bi);
            const __m256 c = _mm256_loadu_ps(p->part_cos + k), s = _mm256_loadu_ps(p->part_sin + k);
            const __m256 u1 = _mm256_fmadd_ps(s, dr, _mm256_mul_ps(c, di)), u2 = _mm256_fmsub_ps(c, dr, _mm256_mul_ps(s, di));
            _mm256_storeu_ps(re + k, _mm256_sub_ps(sr, u1));
            _mm256_storeu_ps(im + k, _mm256_add_ps(si, u2));
            _mm256_storeu_ps(re + m - k - 7, _mm256_permutevar8x32_ps(_mm256_add_ps(sr, u1), back));
            _mm256_storeu_ps(im + m - k - 7, _mm256_permutevar8x32_ps(_mm256_sub_ps(u2, si), back));
        }
        re[0] = first + last;
        im[0] = first - last;
        stages(p, re, im, out_re, out_im, 0);
    }
}
