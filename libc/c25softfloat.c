#include "c25softfloat.h"

/* Binary32, round to nearest ties to even. No FP status flags. */
/* Helpers are separate functions to keep software stack frames small. */
unsigned long sf32_jam(unsigned long v, int n) {
    unsigned long lost;
    if (n <= 0) return v;
    if (n >= 32) {
        if (v != 0UL) return 1UL;
        return 0UL;
    }
    lost = v & ((1UL << n) - 1UL);
    v = v >> n;
    if (lost != 0UL) v = v | 1UL;
    return v;
}

int sf32_exp(sf32_t x) {
    return (int)((x >> 23) & 255UL);
}

unsigned long sf32_sig(sf32_t x) {
    unsigned long v = x & 0x007fffffUL;
    if (sf32_exp(x) != 0) v = v | 0x00800000UL;
    return v;
}

int sf32_is_nan(sf32_t x) {
    return (x & 0x7fffffffUL) > SF32_POS_INF;
}

/* sig has three low rounding bits; its normal leading bit is bit 26. */
sf32_t sf32_pack(unsigned long sign, int exp, unsigned long sig) {
    unsigned long tail;
    unsigned long mant;
    if (sig == 0UL) return sign;
    if (exp <= 0) {
        sig = sf32_jam(sig, 1-exp);
        exp = 1;
    }
    tail = sig & 7UL;
    mant = sig >> 3;
    if (tail > 4UL || (tail == 4UL && (mant & 1UL) != 0UL))
        mant += 1UL;
    if (mant >= 0x01000000UL) {
        mant = mant >> 1;
        exp += 1;
    }
    if (exp >= 255) return sign | SF32_POS_INF;
    if (mant < 0x00800000UL) exp = 0;
    return sign | ((unsigned long)exp << 23) | (mant & 0x007fffffUL);
}

sf32_t sf32_add(sf32_t a, sf32_t b) {
    unsigned long ma = a & 0x7fffffffUL;
    unsigned long mb = b & 0x7fffffffUL;
    unsigned long tmp;
    unsigned long x;
    unsigned long y;
    unsigned long sign;
    int ea;
    int eb;
    if (sf32_is_nan(a) || sf32_is_nan(b)) return SF32_NAN;
    if (ma == SF32_POS_INF) {
        if (mb == SF32_POS_INF && a != b) return SF32_NAN;
        return a;
    }
    if (mb == SF32_POS_INF) return b;
    if (ma == 0UL && mb == 0UL) return a & b;
    if (ma < mb) {
        tmp = a; a = b; b = tmp;
    }
    if ((b & 0x7fffffffUL) == 0UL) return a;
    sign = a & 0x80000000UL;
    ea = sf32_exp(a);
    eb = sf32_exp(b);
    x = sf32_sig(a) << 3;
    y = sf32_sig(b) << 3;
    if (ea == 0) ea = 1;
    if (eb == 0) eb = 1;
    y = sf32_jam(y, ea-eb);
    if (((a ^ b) & 0x80000000UL) == 0UL) {
        x += y;
        if (x >= 0x08000000UL) {
            x = sf32_jam(x, 1);
            ea += 1;
        }
    } else {
        x -= y;
        if (x == 0UL) return 0UL;
        while (x < 0x04000000UL && ea > 1) {
            x = x << 1;
            ea -= 1;
        }
    }
    return sf32_pack(sign, ea, x);
}

sf32_t sf32_sub(sf32_t a, sf32_t b) {
    return sf32_add(a, b ^ 0x80000000UL);
}

/* Normalize significand and return adjusted encoded exponent via pointer. */
unsigned long sf32_norm(sf32_t a, int *exp) {
    unsigned long x = sf32_sig(a);
    int e = sf32_exp(a);
    if (e == 0) {
        e = 1;
        while (x < 0x00800000UL) {
            x = x << 1;
            e -= 1;
        }
    }
    *exp = e;
    return x;
}

/* Exact 24 x 24 product using 12-bit partial products. */
unsigned long sf32_product(unsigned long x, unsigned long y, int *exp) {
    unsigned long a = x & 4095UL;
    unsigned long b = x >> 12;
    unsigned long c = y & 4095UL;
    unsigned long d = y >> 12;
    unsigned long mid = a*d + b*c;
    unsigned long lo = a*c;
    unsigned long hi = b*d + (mid >> 12);
    unsigned long tmp = lo;
    unsigned long sig;
    lo += (mid & 4095UL) << 12;
    hi += lo >> 24;
    lo = lo & 0x00ffffffUL;
    /* Product represented as hi*2^24 + lo. */
    sig = (hi << 4) | (lo >> 20);
    if ((lo & 0x000fffffUL) != 0UL) sig = sig | 1UL;
    if (sig >= 0x08000000UL) {
        sig = sf32_jam(sig, 1);
        *exp = *exp + 1;
    }
    return sig;
}

sf32_t sf32_mul(sf32_t a, sf32_t b) {
    unsigned long ma = a & 0x7fffffffUL;
    unsigned long mb = b & 0x7fffffffUL;
    unsigned long sign = (a ^ b) & 0x80000000UL;
    unsigned long x;
    unsigned long y;
    int ea;
    int eb;
    int e;
    if (sf32_is_nan(a) || sf32_is_nan(b)) return SF32_NAN;
    if (ma == SF32_POS_INF || mb == SF32_POS_INF) {
        if (ma == 0UL || mb == 0UL) return SF32_NAN;
        return sign | SF32_POS_INF;
    }
    if (ma == 0UL || mb == 0UL) return sign;
    x = sf32_norm(a, &ea);
    y = sf32_norm(b, &eb);
    e = ea + eb - 127;
    x = sf32_product(x, y, &e);
    return sf32_pack(sign, e, x);
}

sf32_t sf32_div(sf32_t a, sf32_t b) {
    unsigned long ma = a & 0x7fffffffUL;
    unsigned long mb = b & 0x7fffffffUL;
    unsigned long sign = (a ^ b) & 0x80000000UL;
    unsigned long x;
    unsigned long y;
    unsigned long q = 0UL;
    int ea;
    int eb;
    int e;
    int i = 0;
    if (sf32_is_nan(a) || sf32_is_nan(b)) return SF32_NAN;
    if ((ma == 0UL && mb == 0UL) ||
        (ma == SF32_POS_INF && mb == SF32_POS_INF)) return SF32_NAN;
    if (ma == SF32_POS_INF || mb == 0UL) return sign | SF32_POS_INF;
    if (ma == 0UL || mb == SF32_POS_INF) return sign;
    x = sf32_norm(a, &ea);
    y = sf32_norm(b, &eb);
    e = ea-eb+127;
    if (x < y) {
        x = x << 1;
        e -= 1;
    }
    while (i < 27) {
        q = q << 1;
        if (x >= y) {
            x -= y;
            q = q | 1UL;
        }
        x = x << 1;
        i += 1;
    }
    if (x != 0UL) q = q | 1UL;
    return sf32_pack(sign, e, q);
}

sf32_t sf32_from_i32(long value) {
    unsigned long sign = 0UL;
    unsigned long x = (unsigned long)value;
    int e = 153;
    if (value < 0L) {
        sign = 0x80000000UL;
        x = 0UL - x;
    }
    if (x == 0UL) return 0UL;
    while (x >= 0x08000000UL) {
        x = sf32_jam(x, 1);
        e += 1;
    }
    while (x < 0x04000000UL) {
        x = x << 1;
        e -= 1;
    }
    return sf32_pack(sign, e, x);
}

/* Truncate toward zero; saturate on overflow; NaN returns zero. */
long sf32_to_i32(sf32_t x) {
    int e = sf32_exp(x) - 127;
    unsigned long m;
    if (sf32_is_nan(x)) return 0L;
    if (e < 0) return 0L;
    if (e >= 31) {
        if ((x & 0x80000000UL) != 0UL) return -2147483647L-1L;
        return 2147483647L;
    }
    m = sf32_sig(x);
    if (e >= 23) m = m << (e-23);
    else m = m >> (23-e);
    if ((x & 0x80000000UL) != 0UL) return (long)(0UL-m);
    return (long)m;
}

/* -1, 0, +1, or 2 (unordered). */
int sf32_compare(sf32_t a, sf32_t b) {
    if (sf32_is_nan(a) || sf32_is_nan(b)) return 2;
    if (a == b || ((a | b) & 0x7fffffffUL) == 0UL) return 0;
    if ((a & 0x80000000UL) != (b & 0x80000000UL)) {
        if ((a & 0x80000000UL) != 0UL) return -1;
        return 1;
    }
    if ((a & 0x80000000UL) != 0UL) {
        if (a > b) return -1;
        return 1;
    }
    if (a < b) return -1;
    return 1;
}


sf32_t sf32_from_u32(unsigned long x) {
    int e = 153;
    if (x == 0UL) return 0UL;
    while (x >= 0x08000000UL) {
        x = sf32_jam(x, 1);
        e += 1;
    }
    while (x < 0x04000000UL) {
        x = x << 1;
        e -= 1;
    }
    return sf32_pack(0UL, e, x);
}

/* Defined library policy: saturate out-of-range values, NaN maps to zero. */
unsigned long sf32_to_u32(sf32_t x) {
    int e = sf32_exp(x) - 127;
    unsigned long m;
    if (sf32_is_nan(x) || (x & 0x80000000UL) != 0UL || e < 0) return 0UL;
    if (e >= 32) return 0xffffffffUL;
    m = sf32_sig(x);
    if (e >= 23) return m << (e-23);
    return m >> (23-e);
}

int sf32_test(sf32_t a, sf32_t b, int op) {
    int c = sf32_compare(a, b);
    if (op == 0) return c == 0;
    if (op == 1) return c != 0;
    if (c == 2) return 0;
    if (op == 2) return c < 0;
    if (op == 3) return c <= 0;
    if (op == 4) return c > 0;
    return c >= 0;
}
