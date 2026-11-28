int out = 0;

int main(void) {
    asm("LACK 7\nSACL out");
    __asm__ volatile ("LACK 3");
    return out;
}
