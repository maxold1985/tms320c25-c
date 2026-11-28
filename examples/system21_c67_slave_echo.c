#include <system21_c67_slave.h>
volatile unsigned smoke_result;
int main(void) {
    unsigned word = 0;
    int attempts = 100;
    while (attempts > 0) {
        if (s21_slave_try_read(&word)) {
            smoke_result = word;
            return 0;
        }
        attempts -= 1;
    }
    return 1;
}
