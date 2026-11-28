        LDPK    0

        ; selecionar/limpar estado do render
        LACK    0x10
        OUT     PA8

wait_render:
        IN      PA9
        ANDK    0x0001
        BNZ     wait_render

        LACK    0x11
        OUT     PA8

        ; enviar sequência para render device
        LACK    0x10
        OUT     PAF

        ; aqui AR0 aponta para pacote de 0x1c words
        LAR     AR0, packet

        RPTK    0x1b
        OUT     *, PAC

        LACK    0x11
        OUT     PAF

        LACK    0x10
        OUT     PA9
        LACK    0x11
        OUT     PA9

.data
packet: .struct
zcode_lo: .word 0x03A2
zcode_hi: .word 0x0001
color: .word 0xBD00
flags: .word 0x13A2
v0_u: .word 0x0100
v0_v: .word 0x009C
v0_sx: .word 0x0072
v0_sy: .word 0xF307
v0_i: .word 0x602B
v0_zpos: .word 0x9F28
v1_u: .word 0x00BF
v1_v: .word 0x0060
v1_sx: .word 0x0040
v1_sy: .word 0xF3EC
v1_i: .word 0x602B
v1_zpos: .word 0xAD48
v2_u: .word 0x00FB
v2_v: .word 0x00CA
v2_sx: .word 0x0075
v2_sy: .word 0xF205
v2_i: .word 0x602B
v2_zpos: .word 0x93E8
v3_u: .word 0x00FB
v3_v: .word 0x00CA
v3_sx: .word 0x0075
v3_sy: .word 0xF205
v3_i: .word 0x602B
v3_zpos: .word 0x93E8
.endstruct
