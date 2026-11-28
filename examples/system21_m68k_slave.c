/* No hosted libc; loaded into the slave CPU's private RAM. */
volatile unsigned short smoke_result;
volatile unsigned short initialized_value = 43;
int main(void) {
    smoke_result = initialized_value;
    return smoke_result;
}
