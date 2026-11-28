int port = 0x100;

int main() {
    int i = 0;
    int value = 1;

    while (i < 8) {
        value = value * 2;
        i = i + 1;
    }

    if (value == 256) {
        port = value;
    } else {
        port = 0;
    }

    return port;
}
