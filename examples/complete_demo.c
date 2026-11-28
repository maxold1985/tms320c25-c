int table[4];
int result = 0;

int add(int a, int b) {
    return a + b;
}

int main() {
    int i = 0;
    table[0] = 1;
    table[1] = 0;

    for (i = 0; i < 4; i = i + 1) {
        table[1] += add(i, table[0]);
        if (table[1] > 8) {
            break;
        }
    }

    do {
        result = result + 1;
        i = i - 1;
    } while (i && result < 3);

    return table[1] | result;
}
