/* Public 16550 console UART accessors: the eight byte registers of the
 * 8250/16550 model at N2L_UART16550_BASE (ns16550a layout, reg-shift 0),
 * the divisor latch, a Linux-earlycon-shaped init, and polled putc/puts/getc.
 * Offsets, the FIFO depth, and the input clock come from the generated
 * memory_map.h; the RTL contract is wiki/src/rtl/MAS/MAS_uart16550.md. In
 * simulation the transmitter is immediate (SIM_FAST_TX), so the THRE polls
 * below never spin; they stay for a real 16550. */
#ifndef N2L_UART16550_H
#define N2L_UART16550_H

#include <stdint.h>

#include <n2l/memory_map.h>

#define N2L_UART16550_REG(offset) \
    (*(volatile uint8_t *)(N2L_UART16550_BASE + ((offset) << N2L_UART16550_REG_SHIFT)))

#define N2L_UART16550_RBR N2L_UART16550_REG(N2L_UART16550_RBR_THR_DLL_OFFSET)
#define N2L_UART16550_THR N2L_UART16550_REG(N2L_UART16550_RBR_THR_DLL_OFFSET)
#define N2L_UART16550_DLL N2L_UART16550_REG(N2L_UART16550_RBR_THR_DLL_OFFSET)
#define N2L_UART16550_IER N2L_UART16550_REG(N2L_UART16550_IER_DLM_OFFSET)
#define N2L_UART16550_DLM N2L_UART16550_REG(N2L_UART16550_IER_DLM_OFFSET)
#define N2L_UART16550_IIR N2L_UART16550_REG(N2L_UART16550_IIR_FCR_OFFSET)
#define N2L_UART16550_FCR N2L_UART16550_REG(N2L_UART16550_IIR_FCR_OFFSET)
#define N2L_UART16550_LCR N2L_UART16550_REG(N2L_UART16550_LCR_OFFSET)
#define N2L_UART16550_MCR N2L_UART16550_REG(N2L_UART16550_MCR_OFFSET)
#define N2L_UART16550_LSR N2L_UART16550_REG(N2L_UART16550_LSR_OFFSET)
#define N2L_UART16550_MSR N2L_UART16550_REG(N2L_UART16550_MSR_OFFSET)
#define N2L_UART16550_SCR N2L_UART16550_REG(N2L_UART16550_SCR_OFFSET)

/* A 32-bit load of the base: RBR in the low byte, then IER, IIR, LCR. */
#define N2L_UART16550_WORD0 (*(volatile uint32_t *)(N2L_UART16550_BASE))

/* IER: interrupt enables. */
#define N2L_UART16550_IER_RDA  0x01u /* received data available / timeout */
#define N2L_UART16550_IER_THRE 0x02u /* transmitter holding register empty */
#define N2L_UART16550_IER_RLS  0x04u /* receiver line status (OE) */
#define N2L_UART16550_IER_MS   0x08u /* modem status (never raised) */

/* IIR: identification (bits 3:0) and the FIFO-enabled bits (7:6). */
#define N2L_UART16550_IIR_ID_MASK  0x0fu
#define N2L_UART16550_IIR_NONE     0x01u
#define N2L_UART16550_IIR_THRE     0x02u
#define N2L_UART16550_IIR_RDA      0x04u
#define N2L_UART16550_IIR_RLS      0x06u
#define N2L_UART16550_IIR_TIMEOUT  0x0cu
#define N2L_UART16550_IIR_FIFO_ENABLED 0xc0u

/* FCR: FIFO control. */
#define N2L_UART16550_FCR_ENABLE     0x01u
#define N2L_UART16550_FCR_RESET_RX   0x02u
#define N2L_UART16550_FCR_RESET_TX   0x04u
#define N2L_UART16550_FCR_TRIGGER_1  0x00u
#define N2L_UART16550_FCR_TRIGGER_4  0x40u
#define N2L_UART16550_FCR_TRIGGER_8  0x80u
#define N2L_UART16550_FCR_TRIGGER_14 0xc0u

/* LCR: frame and the divisor-latch access bit. */
#define N2L_UART16550_LCR_WLEN8  0x03u
#define N2L_UART16550_LCR_STOP2  0x04u
#define N2L_UART16550_LCR_PARITY 0x08u
#define N2L_UART16550_LCR_DLAB   0x80u

/* MCR: modem control (stored; only the loopback mirror into MSR acts). */
#define N2L_UART16550_MCR_DTR  0x01u
#define N2L_UART16550_MCR_RTS  0x02u
#define N2L_UART16550_MCR_OUT1 0x04u
#define N2L_UART16550_MCR_OUT2 0x08u
#define N2L_UART16550_MCR_LOOP 0x10u

/* LSR: line status. */
#define N2L_UART16550_LSR_DR   0x01u
#define N2L_UART16550_LSR_OE   0x02u
#define N2L_UART16550_LSR_THRE 0x20u
#define N2L_UART16550_LSR_TEMT 0x40u

/* MSR: modem status (loopback mirror bits). */
#define N2L_UART16550_MSR_CTS 0x10u
#define N2L_UART16550_MSR_DSR 0x20u
#define N2L_UART16550_MSR_RI  0x40u
#define N2L_UART16550_MSR_DCD 0x80u

/* Divisor for a baud rate at the platform clock (16x oversampling). */
static inline uint16_t n2l_uart16550_divisor(uint32_t baud)
{
    return (uint16_t)(N2L_UART16550_CLOCK_HZ / (16u * baud));
}

static inline void n2l_uart16550_set_divisor(uint16_t divisor)
{
    uint8_t lcr = N2L_UART16550_LCR;

    N2L_UART16550_LCR = lcr | N2L_UART16550_LCR_DLAB;
    N2L_UART16550_DLL = (uint8_t)divisor;
    N2L_UART16550_DLM = (uint8_t)(divisor >> 8);
    N2L_UART16550_LCR = lcr & (uint8_t)~N2L_UART16550_LCR_DLAB;
}

static inline uint16_t n2l_uart16550_read_divisor(void)
{
    uint8_t lcr = N2L_UART16550_LCR;
    uint16_t divisor;

    N2L_UART16550_LCR = lcr | N2L_UART16550_LCR_DLAB;
    divisor = (uint16_t)(N2L_UART16550_DLL | ((uint16_t)N2L_UART16550_DLM << 8));
    N2L_UART16550_LCR = lcr & (uint8_t)~N2L_UART16550_LCR_DLAB;
    return divisor;
}

/* The Linux early console sequence: 8N1, interrupts off, FIFO off, DTR|RTS,
 * the divisor, then the FIFO on with both halves reset and the given
 * trigger (N2L_UART16550_FCR_TRIGGER_*). */
static inline void n2l_uart16550_init(uint32_t baud, uint8_t fcr_trigger)
{
    N2L_UART16550_LCR = N2L_UART16550_LCR_WLEN8;
    N2L_UART16550_IER = 0u;
    N2L_UART16550_FCR = 0u;
    N2L_UART16550_MCR = N2L_UART16550_MCR_DTR | N2L_UART16550_MCR_RTS;
    n2l_uart16550_set_divisor(n2l_uart16550_divisor(baud));
    N2L_UART16550_FCR = (uint8_t)(N2L_UART16550_FCR_ENABLE | N2L_UART16550_FCR_RESET_RX |
                                   N2L_UART16550_FCR_RESET_TX | fcr_trigger);
}

/* Blocking transmit: wait for THRE, then hand the byte to the transmitter. */
static inline void n2l_uart16550_putc(char c)
{
    while ((N2L_UART16550_LSR & N2L_UART16550_LSR_THRE) == 0u) {
    }
    N2L_UART16550_THR = (uint8_t)c;
}

static inline void n2l_uart16550_puts(const char *s)
{
    while (*s != '\0')
        n2l_uart16550_putc(*s++);
}

/* Received byte waiting (LSR.DR). */
static inline int n2l_uart16550_rx_ready(void)
{
    return (N2L_UART16550_LSR & N2L_UART16550_LSR_DR) != 0u;
}

/* Blocking receive: poll LSR.DR, then pop RBR. */
static inline uint8_t n2l_uart16550_getc(void)
{
    while (!n2l_uart16550_rx_ready()) {
    }
    return N2L_UART16550_RBR;
}

#endif /* N2L_UART16550_H */
