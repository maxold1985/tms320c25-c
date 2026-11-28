#ifndef C25_FIXED_H
#define C25_FIXED_H

/* Q1.15: one signed word. Q2.30: signed two-word long. */
typedef int q15_t;
typedef long q30_t;

#define Q15_MIN (-32768)
#define Q15_MAX 32767
#define Q30_MIN (-2147483647L-1L)
#define Q30_MAX 2147483647L

q15_t q15_sat(long value);
q15_t q15_add(q15_t a, q15_t b);
q15_t q15_sub(q15_t a, q15_t b);
q15_t q15_mul(q15_t a, q15_t b);
q15_t q15_div(q15_t a, q15_t b);
q30_t q30_from_q15(q15_t value);
q15_t q15_from_q30(q30_t value);
q30_t q30_add(q30_t a, q30_t b);
q30_t q30_sub(q30_t a, q30_t b);

q30_t q30_mul(q30_t a, q30_t b);
q30_t q30_div(q30_t a, q30_t b);

#endif
