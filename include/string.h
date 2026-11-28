#ifndef C25_STRING_H
#define C25_STRING_H
unsigned strlen(const char *s);
int strcmp(const char *a, const char *b);
char *strcpy(char *dest, const char *src);
char *strncpy(char *dest, const char *src, unsigned n);
char *strcat(char *dest, const char *src);
char *strchr(const char *s, int ch);
void *memcpy(void *dest, const void *src, unsigned n);
void *memmove(void *dest, const void *src, unsigned n);
void *memset(void *dest, int value, unsigned n);
int memcmp(const void *a, const void *b, unsigned n);
#endif
