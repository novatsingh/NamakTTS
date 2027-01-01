// Matrix products in 16-bit floats on the processor's matrix unit (SME2), which Blood cannot reach yet.
//
// The unit adds the outer product of a column of 32 numbers and a row of 32 to a 32-by-32 tile, about once a
// nanosecond for each of its two tiles: some ten times what a core's own vector unit does. So the inputs come
// "turned": one line for each input channel, holding that channel's number for every row.
#include <arm_sme.h>
#include <arm_neon.h>
#include <stdint.h>
#include <sys/sysctl.h>

// out = a * w + bias for `blocks` blocks of 32 rows, with `n` results each.
//   a:    line `i` of tap `t` starts at `a + i * a_step + t` and holds input `i` of every row. With `taps` over 1
//         this is a convolution: row `r` also sees the rows after it.
//   w:    row `t * k + i` starts at `w + (t * k + i) * w_step` and holds the weight of that input for each result.
//         It is read in 64s, so `n` rounded up to 64 must be readable.
//   bias: `n` rounded up to 64 numbers, or null for none.
//   out:  turned, result `j` of block `b` is 32 numbers at `out + j * out_step + b * 32`; otherwise row `r` of
//         block `b` is `n` numbers at `out + (b * 32 + r) * out_step`.
__attribute__((target("sme2,sme-f16f16"))) __arm_new("za") __arm_locally_streaming
static void mul16_sme(const float16_t *a, uint64_t a_step, uint64_t k, uint64_t taps, const float16_t *w, uint64_t w_step,
                const float16_t *bias, uint64_t n, float16_t *out, uint64_t out_step, uint64_t turned, uint64_t blocks) {
    const svbool_t all = svptrue_b16();
    const svfloat16_t ones = svdup_f16(1.0f);
    for (uint64_t b = 0; b < blocks; b++) {
        for (uint64_t c = 0; c < n; c += 64) {
            svzero_za();
            const float16_t *row = w + c;
            for (uint64_t t = 0; t < taps; t++) {
                const float16_t *line = a + b * 32 + t;
                for (uint64_t i = 0; i < k; i++) {
                    svfloat16_t column = svld1_f16(all, line);
                    svmopa_za16_f16_m(0, all, all, column, svld1_f16(all, row));
                    svmopa_za16_f16_m(1, all, all, column, svld1_f16(all, row + 32));
                    line += a_step;
                    row += w_step;
                }
            }
            if (bias) {
                svmopa_za16_f16_m(0, all, all, ones, svld1_f16(all, bias + c));
                svmopa_za16_f16_m(1, all, all, ones, svld1_f16(all, bias + c + 32));
            }
            uint64_t left = n - c;
            if (turned) {
                float16_t *to = out + c * out_step + b * 32;
                for (uint64_t j = 0; j < 32 && j < left; j++) svst1_ver_za16(0, j, all, to + j * out_step);
                for (uint64_t j = 32; j < 64 && j < left; j++) svst1_ver_za16(1, j - 32, all, to + j * out_step);
            } else {
                float16_t *to = out + b * 32 * out_step + c;
                svbool_t first = svwhilelt_b16((uint64_t)0, left), second = svwhilelt_b16((uint64_t)32, left);
                for (uint64_t r = 0; r < 32; r++) {
                    svst1_hor_za16(0, r, first, to + r * out_step);
                    svst1_hor_za16(1, r, second, to + r * out_step + 32);
                }
            }
        }
    }
}

// The same on the ordinary vector unit, for Macs before the M4: 16 rows and 8 results at a time.
__attribute__((target("fullfp16")))
static void mul16_neon(const float16_t *a, uint64_t a_step, uint64_t k, uint64_t taps, const float16_t *w, uint64_t w_step,
                       const float16_t *bias, uint64_t n, float16_t *out, uint64_t out_step, uint64_t turned, uint64_t blocks) {
    for (uint64_t r = 0; r < blocks * 32; r += 16)
        for (uint64_t c = 0; c < n; c += 8) {
            float16x8_t s[8][2];
            for (int j = 0; j < 8; j++) s[j][0] = s[j][1] = vdupq_n_f16(0);
            const float16_t *row = w + c;
            for (uint64_t t = 0; t < taps; t++) {
                const float16_t *line = a + r + t;
                for (uint64_t i = 0; i < k; i++, line += a_step, row += w_step) {
                    const float16x8_t x = vld1q_f16(line), y = vld1q_f16(line + 8), v = vld1q_f16(row);
#define ADD(j) s[j][0] = vfmaq_laneq_f16(s[j][0], x, v, j); s[j][1] = vfmaq_laneq_f16(s[j][1], y, v, j);
                    ADD(0) ADD(1) ADD(2) ADD(3) ADD(4) ADD(5) ADD(6) ADD(7)
#undef ADD
                }
            }
            // Last, as above, so that both ways give the same sound to the bit.
            if (bias) for (int j = 0; j < 8; j++) for (int h = 0; h < 2; h++) s[j][h] = vaddq_f16(s[j][h], vdupq_n_f16(bias[c + j]));
            for (uint64_t j = 0; j < 8 && c + j < n; j++) {
                float16_t got[16];
                vst1q_f16(got, s[j][0]);
                vst1q_f16(got + 8, s[j][1]);
                if (turned) for (int q = 0; q < 16; q++) out[(c + j) * out_step + r + q] = got[q];
                else for (int q = 0; q < 16; q++) out[(r + q) * out_step + c + j] = got[q];
            }
        }
}

static int has(const char *name) {
    int yes = 0;
    size_t size = sizeof yes;
    return sysctlbyname(name, &yes, &size, 0, 0) == 0 && yes;
}

static int matrix_unit;
__attribute__((constructor)) static void look(void) {
    matrix_unit = has("hw.optional.arm.FEAT_SME2") && has("hw.optional.arm.FEAT_SME_F16F16");
}

void voca_mul16(const float16_t *a, uint64_t a_step, uint64_t k, uint64_t taps, const float16_t *w, uint64_t w_step,
                const float16_t *bias, uint64_t n, float16_t *out, uint64_t out_step, uint64_t turned, uint64_t blocks) {
    (matrix_unit ? mul16_sme : mul16_neon)(a, a_step, k, taps, w, w_step, bias, n, out, out_step, turned, blocks);
}

// Whether 16-bit arithmetic is native here, so that the 16-bit way is the fast one for everything.
uint64_t voca_narrow(void) { return 1; }

// The 32-bit product for processors without this one's matrix unit, in x86.c. Here Accelerate does it.
void voca_mul32(void) { __builtin_trap(); }
