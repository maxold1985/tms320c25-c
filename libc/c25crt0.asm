.text
.global _start
_start:
    DINT
    SSXM
    ROVM
    SPM 0
    CALL main
__crt_halt:
    B __crt_halt
