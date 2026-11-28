#ifndef C25REGS_H
#define C25REGS_H

#define AR0 0
#define AR1 1
#define AR2 2
#define AR3 3
#define AR4 4
#define AR5 5
#define AR6 6
#define AR7 7

#define DRR 0
#define DXR 1
#define TIM 2
#define PRD 3
#define IMR 4
#define GREG 5

#define C25_DRR 0
#define C25_DXR 1
#define C25_TIM 2
#define C25_PRD 3
#define C25_IMR 4
#define C25_GREG 5

int c25_lar(int ar, int value);
int c25_sar(int ar);
int c25_larp(int ar);
int c25_mar(int ar);
int c25_mar_inc(int ar);
int c25_mar_dec(int ar);
int c25_mmr_read(int reg);
int c25_mmr_write(int reg, int value);
#endif
