#ifndef C25_SOFTFLOAT_H
#define C25_SOFTFLOAT_H

/* IEEE 754 binary32 bit patterns, not native C float expressions. */
typedef unsigned long sf32_t;
#define SF32_POS_ZERO 0UL
#define SF32_NEG_ZERO 0x80000000UL
#define SF32_POS_INF 0x7f800000UL
#define SF32_NEG_INF 0xff800000UL
#define SF32_NAN 0x7fc00000UL

sf32_t sf32_add(sf32_t a, sf32_t b);
sf32_t sf32_sub(sf32_t a, sf32_t b);
sf32_t sf32_mul(sf32_t a, sf32_t b);
sf32_t sf32_div(sf32_t a, sf32_t b);
sf32_t sf32_from_i32(long x);
long sf32_to_i32(sf32_t x);
int sf32_compare(sf32_t a, sf32_t b);
sf32_t sf32_from_u32(unsigned long x);
unsigned long sf32_to_u32(sf32_t x);
int sf32_test(sf32_t a, sf32_t b, int op);
#endif
