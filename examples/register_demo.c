#include <c25regs.h>

int saved_ar0 = 0;

int main() {
    c25_lar(AR0, 32);
    c25_larp(AR0);
    c25_mar_inc(AR0);
    saved_ar0 = c25_sar(AR0);
    return saved_ar0;
}
