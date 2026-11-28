#include <stdlib.h>
#include <limits.h>

#define START -5

int result = 0;

int main() {
    result = max(abs(START), 3);
    if (result < INT_MAX) {
        return result;
    }
    return 0;
}
