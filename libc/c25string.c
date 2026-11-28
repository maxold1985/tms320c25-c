#include "string.h"

unsigned strlen(const char *s) {
    unsigned n = 0U;
    while (s[n] != 0) n += 1U;
    return n;
}

int strcmp(const char *a, const char *b) {
    unsigned i = 0U;
    while (a[i] == b[i] && a[i] != 0) i += 1U;
    if ((unsigned)a[i] < (unsigned)b[i]) return -1;
    if ((unsigned)a[i] > (unsigned)b[i]) return 1;
    return 0;
}

char *strcpy(char *dest, const char *src) {
    unsigned i = 0U;
    while (src[i] != 0) {
        dest[i] = src[i];
        i += 1U;
    }
    dest[i] = 0;
    return dest;
}

char *strncpy(char *dest, const char *src, unsigned n) {
    unsigned i = 0U;
    while (i < n && src[i] != 0) {
        dest[i] = src[i];
        i += 1U;
    }
    while (i < n) {
        dest[i] = 0;
        i += 1U;
    }
    return dest;
}

char *strcat(char *dest, const char *src) {
    unsigned i = 0U;
    unsigned j = 0U;
    while (dest[i] != 0) i += 1U;
    while (src[j] != 0) {
        dest[i] = src[j];
        i += 1U;
        j += 1U;
    }
    dest[i] = 0;
    return dest;
}

char *strchr(const char *s, int ch) {
    unsigned i = 0U;
    while (s[i] != ch) {
        if (s[i] == 0) return (char *)0;
        i += 1U;
    }
    return (char *)(s + i);
}

void *memcpy(void *dest, const void *src, unsigned n) {
    char *d = (char *)dest;
    const char *s = (const char *)src;
    unsigned i = 0U;
    while (i < n) {
        d[i] = s[i];
        i += 1U;
    }
    return dest;
}

void *memmove(void *dest, const void *src, unsigned n) {
    char *d = (char *)dest;
    const char *s = (const char *)src;
    unsigned i = 0U;
    if ((unsigned)d > (unsigned)s) {
        i = n;
        while (i != 0U) {
            i -= 1U;
            d[i] = s[i];
        }
    } else {
        while (i < n) {
            d[i] = s[i];
            i += 1U;
        }
    }
    return dest;
}

void *memset(void *dest, int value, unsigned n) {
    char *d = (char *)dest;
    unsigned i = 0U;
    while (i < n) {
        d[i] = value;
        i += 1U;
    }
    return dest;
}

int memcmp(const void *a, const void *b, unsigned n) {
    const char *x = (const char *)a;
    const char *y = (const char *)b;
    unsigned i = 0U;
    while (i < n) {
        if ((unsigned)x[i] < (unsigned)y[i]) return -1;
        if ((unsigned)x[i] > (unsigned)y[i]) return 1;
        i += 1U;
    }
    return 0;
}
