#ifndef C25_STDINT_H
#define C25_STDINT_H

/* No exact 8-bit type on this target. Legacy numeric limit macros retained. */
#define INT8_MIN -128
#define INT8_MAX 127
#define UINT8_MAX 255
#define INT16_MIN (-32767-1)
#define INT16_MAX 32767
#define UINT16_MAX 65535U
typedef long int32_t;
typedef unsigned long uint32_t;
#define INT32_MIN (-2147483647L-1L)
#define INT32_MAX 2147483647L
#define UINT32_MAX 4294967295UL
#endif
