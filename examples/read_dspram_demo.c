int value = 0;

int main(void) {
    value = read_dspram(0x8002);
    return value;
}
