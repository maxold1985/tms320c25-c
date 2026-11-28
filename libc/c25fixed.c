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

/* Unsigned magnitude avoids signed overflow for LONG_MIN. */
unsigned long q30_magnitude(long x) {
    if (x < 0L) return 0UL - (unsigned long)x;
    return (unsigned long)x;
}

q30_t q30_mul(q30_t a, q30_t b) {
    unsigned long x = q30_magnitude(a);
    unsigned long y = q30_magnitude(b);
    unsigned long ph = 0UL;
    unsigned long pl = 0UL;
    unsigned long xh = 0UL;
    unsigned long old;
    int neg = (a < 0L) != (b < 0L);
    int i = 0;
    while (i < 32) {
        if ((y & 1UL) != 0UL) {
            old = pl;
            pl += x;
            ph += xh;
            if (pl < old) ph += 1UL;
        }
        xh = (xh << 1) | (x >> 31);
        x = x << 1;
        y = y >> 1;
        i += 1;
    }
    if (ph >= 0x20000000UL) {
        if (neg) return Q30_MIN;
        return Q30_MAX;
    }
    pl = (ph << 2) | (pl >> 30);
    if (neg) return (long)(0UL - pl);
    return (long)pl;
}

q30_t q30_div(q30_t a, q30_t b) {
    unsigned long x = q30_magnitude(a);
    unsigned long y = q30_magnitude(b);
    unsigned long q;
    unsigned long r;
    int neg = (a < 0L) != (b < 0L);
    int i = 0;
    if (y == 0UL) {
        if (a < 0L) return Q30_MIN;
        if (a == 0L) return 0L;
        return Q30_MAX;
    }
    q = x / y;
    if (q >= 2UL) {
        if (neg) return Q30_MIN;
        return Q30_MAX;
    }
    r = x % y;
    while (i < 30) {
        r = r << 1;
        q = q << 1;
        if (r >= y) {
            r -= y;
            q += 1UL;
        }
        i += 1;
    }
    if (neg) return (long)(0UL - q);
    return (long)q;
}
