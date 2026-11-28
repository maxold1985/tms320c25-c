#include <system21_c67.h>

volatile unsigned smoke_result = 0;

int main(void) {
    unsigned value = 21U;
    smoke_result = value * 2U;
    return 0;
}
