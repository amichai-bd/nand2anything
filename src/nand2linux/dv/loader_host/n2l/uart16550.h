/* Host-only MMIO replacement. Never on the production include path. */
#ifndef LOADER_TEST_UART_H
#define LOADER_TEST_UART_H
#include <stdint.h>
#define N2L_UART16550_LSR_DR 1u
#define N2L_UART16550_LSR_OE 2u
#define N2L_UART16550_LSR_THRE 32u
#define N2L_UART16550_LSR_TEMT 64u
#define N2L_UART16550_FCR_TRIGGER_1 0u
uint8_t test_lsr(void);
uint8_t test_rbr(void);
uint8_t *test_thr(void);
void n2l_uart16550_init(uint32_t baud, uint8_t trigger);
void n2l_uart16550_set_divisor(uint16_t divisor);
#define N2L_UART16550_LSR test_lsr()
#define N2L_UART16550_RBR test_rbr()
#define N2L_UART16550_THR (*test_thr())
#endif
