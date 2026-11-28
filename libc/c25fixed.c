#include "c25fixed.h"

q15_t q15_sat(long value) {
    if (value > 32767L) return 32767;
    if (value < -32768L) return -32768;
    return (int)value;
}
q15_t q15_add(q15_t a, q15_t b) {
    return q15_sat((long)a + (long)b);
}
q15_t q15_sub(q15_t a, q15_t b) {
    return q15_sat((long)a - (long)b);
}
q15_t q15_mul(q15_t a, q15_t b) {
    return q15_sat(((long)a * (long)b) >> 15);
}
q15_t q15_div(q15_t a, q15_t b) {
    if (b == 0) {
        if (a < 0) return -32768;
        if (a == 0) return 0;
        return 32767;
    }
    return q15_sat(((long)a * 32768L) / (long)b);
}
q30_t q30_from_q15(q15_t value) {
    return (long)value * 32768L;
}
q15_t q15_from_q30(q30_t value) {
    return q15_sat(value >> 15);
}
q30_t q30_add(q30_t a, q30_t b) {
    if (b > 0L && a > Q30_MAX - b) return Q30_MAX;
    if (b < 0L && a < Q30_MIN - b) return Q30_MIN;
    return a + b;
}
q30_t q30_sub(q30_t a, q30_t b) {
    if (b < 0L && a > Q30_MAX + b) return Q30_MAX;
    if (b > 0L && a < Q30_MIN + b) return Q30_MIN;
    return a - b;
}
