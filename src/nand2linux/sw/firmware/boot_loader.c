/* nand2linux boot ROM UART loader (issue #52): the reset-vector program of
 * the DE10-Lite, executed from n2l_boot_rom over the 16550 console. It
 * receives the images the simulation harness loads through its backdoor
 * (OpenSBI fw_jump, the device-tree blob, the Linux Image) from the host tool
 * tools/fpga/n2l_uart_load.py, then jumps with the boot stub's contract
 * (a0 = mhartid, a1 = the DTB address).
 *
 * Protocol N2L1 (little-endian, one command byte then its fields; the reply
 * is ACK 0x06 or NAK 0x15 + one error byte):
 *   'P'                               ping: ACK 'N' '2' 'L' '1'
 *   'B' u16 divisor                   ACK at the old rate, then the 16550
 *                                     divisor changes (SoC clocks per bit on
 *                                     the 12.5 MHz board: 108 = 115200,
 *                                     25 = 500 kbaud)
 *   'W' u32 addr u32 len data crc32   write len bytes (addr and len 4-aligned,
 *                                     len <= 65536), ACK + the crc32 the
 *                                     loader computed (NAK 1: crc mismatch,
 *                                     NAK 3: bad length)
 *   'Z' u32 addr u32 len              zero-fill (the Image's zero runs), ACK
 *   'R' u32 addr u32 len              ACK + len bytes + crc32 (verification)
 *   'G' u32 entry u32 dtb             ACK, then jump
 *   other                             NAK 4
 * The CRC is IEEE CRC-32 (zlib.crc32) over the data bytes. Every store goes
 * through the write-back data cache; the jump sweeps the I-cache (fence.i),
 * so the firmware sees every byte through the caches (MAS_cache.md).
 * Observed RX overflow parks this boot epoch without further dispatch.
 * A response may be truncated: no NAK delivery, rollback or recovery promise.
 * Contract: wiki/src/nand2linux/platform/MAS.md "N2L1 boundary". */

#include <stdint.h>

#include <n2l/memory_map.h>
#include <n2l/uart16550.h>

#define LOADER_ACK 0x06u
#define LOADER_NAK 0x15u
#define LOADER_ERR_CRC      1u
#define LOADER_ERR_LENGTH   3u
#define LOADER_ERR_COMMAND  4u
#define LOADER_ERR_TRAP     0xeeu
#define LOADER_MAX_CHUNK    65536u
#define LOADER_BAUD         500000u

extern void boot_loader_jump(uint32_t entry, uint32_t dtb) __attribute__((noreturn));

static uint32_t crc_table[256];
static uint8_t loader_overrun;

static void loader_terminal(void) __attribute__((noreturn));
static void loader_terminal(void)
{
#ifdef N2L_LOADER_HOST_TEST
    /* Bounded host harness escape only; absent from the production ROM. */
    extern void n2l_loader_test_terminal(void) __attribute__((noreturn));
    n2l_loader_test_terminal();
#else
    for (;;) {
    }
#endif
}

/* Every loader-owned LSR read preserves OE, including transmit/drain polls.
 * Never clear the software fault on a new command. No FIFO operation, output
 * or command dispatch occurs after this observed-overflow terminal boundary.
 * This cannot undo stores or a jump already admitted before observation. */
static uint8_t loader_lsr(void)
{
    uint8_t status = N2L_UART16550_LSR;
    loader_overrun |= status & N2L_UART16550_LSR_OE;
    if (loader_overrun != 0u)
        loader_terminal();
    return status;
}

static void crc_init(void)
{
    for (uint32_t i = 0u; i < 256u; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++)
            c = (c & 1u) ? (0xedb88320u ^ (c >> 1)) : (c >> 1);
        crc_table[i] = c;
    }
}

static inline uint32_t crc_step(uint32_t crc, uint8_t byte)
{
    return crc_table[(crc ^ byte) & 0xffu] ^ (crc >> 8);
}

static inline uint8_t rx_byte(void)
{
    while ((loader_lsr() & N2L_UART16550_LSR_DR) == 0u) {
    }
    return N2L_UART16550_RBR;
}

static inline void tx_byte(uint8_t value)
{
    while ((loader_lsr() & N2L_UART16550_LSR_THRE) == 0u) {
    }
    N2L_UART16550_THR = value;
}

static uint32_t rx_u32(void)
{
    uint32_t value = rx_byte();
    value |= (uint32_t)rx_byte() << 8;
    value |= (uint32_t)rx_byte() << 16;
    value |= (uint32_t)rx_byte() << 24;
    return value;
}

static void tx_u32(uint32_t value)
{
    tx_byte((uint8_t)value);
    tx_byte((uint8_t)(value >> 8));
    tx_byte((uint8_t)(value >> 16));
    tx_byte((uint8_t)(value >> 24));
}

static void tx_ack(void)
{
    tx_byte(LOADER_ACK);
}

static void tx_nak(uint8_t code)
{
    tx_byte(LOADER_NAK);
    tx_byte(code);
}

/* Wait until every queued byte left the wire (before a divisor change). */
static void tx_drain(void)
{
    while ((loader_lsr() & N2L_UART16550_LSR_TEMT) == 0u) {
    }
}

static void cmd_write(void)
{
    uint32_t addr = rx_u32();
    uint32_t len = rx_u32();
    uint32_t crc = 0xffffffffu;
    volatile uint32_t *word = (volatile uint32_t *)(uintptr_t)addr;

    if ((len == 0u) || (len > LOADER_MAX_CHUNK) || ((len & 3u) != 0u) || ((addr & 3u) != 0u)) {
        tx_nak(LOADER_ERR_LENGTH);
        return;
    }
    (void)loader_lsr();
    for (uint32_t i = 0u; i < len; i += 4u) {
        uint8_t b0 = rx_byte();
        uint8_t b1 = rx_byte();
        uint8_t b2 = rx_byte();
        uint8_t b3 = rx_byte();
        crc = crc_step(crc, b0);
        crc = crc_step(crc, b1);
        crc = crc_step(crc, b2);
        crc = crc_step(crc, b3);
        *word++ = (uint32_t)b0 | ((uint32_t)b1 << 8) | ((uint32_t)b2 << 16) | ((uint32_t)b3 << 24);
    }
    crc ^= 0xffffffffu;
    {
        uint32_t expected = rx_u32();
        (void)loader_lsr();
        if (expected != crc) {
            tx_nak(LOADER_ERR_CRC);
        } else {
            tx_ack();
            tx_u32(crc);
        }
    }
}

static void cmd_zero(void)
{
    uint32_t addr = rx_u32();
    uint32_t len = rx_u32();
    volatile uint32_t *word = (volatile uint32_t *)(uintptr_t)addr;

    if (((len & 3u) != 0u) || ((addr & 3u) != 0u)) {
        tx_nak(LOADER_ERR_LENGTH);
        return;
    }
    for (uint32_t i = 0u; i < len; i += 4u)
        *word++ = 0u;
    tx_ack();
}

static void cmd_read(void)
{
    uint32_t addr = rx_u32();
    uint32_t len = rx_u32();
    uint32_t crc = 0xffffffffu;
    const volatile uint8_t *byte = (const volatile uint8_t *)(uintptr_t)addr;

    if ((len == 0u) || (len > LOADER_MAX_CHUNK)) {
        tx_nak(LOADER_ERR_LENGTH);
        return;
    }
    tx_ack();
    for (uint32_t i = 0u; i < len; i++) {
        uint8_t value = byte[i];
        crc = crc_step(crc, value);
        tx_byte(value);
    }
    tx_u32(crc ^ 0xffffffffu);
}

static void cmd_baud(void)
{
    uint16_t divisor = (uint16_t)rx_byte();
    divisor |= (uint16_t)((uint16_t)rx_byte() << 8);
    tx_ack();
    tx_drain();
    (void)loader_lsr();
    n2l_uart16550_set_divisor(divisor);
}

static void cmd_go(void)
{
    uint32_t entry = rx_u32();
    uint32_t dtb = rx_u32();
    tx_ack();
    tx_drain();
    (void)loader_lsr();
    boot_loader_jump(entry, dtb);
}

void boot_loader_trap(uint32_t mcause, uint32_t mepc, uint32_t mtval)
{
    tx_nak(LOADER_ERR_TRAP);
    tx_u32(mcause);
    tx_u32(mepc);
    tx_u32(mtval);
    for (;;) {
    }
}

void boot_loader_main(void)
{
    crc_init();
    n2l_uart16550_init(LOADER_BAUD, N2L_UART16550_FCR_TRIGGER_1);
    const char *banner = "\r\nn2l-boot N2L1\r\n";
    while (*banner != '\0')
        tx_byte((uint8_t)*banner++);
    for (;;) {
        uint8_t command = rx_byte();
        (void)loader_lsr(); /* Last observed-status boundary before dispatch. */
        switch (command) {
        case 'P':
            tx_ack();
            tx_byte('N');
            tx_byte('2');
            tx_byte('L');
            tx_byte('1');
            break;
        case 'B':
            cmd_baud();
            break;
        case 'W':
            cmd_write();
            break;
        case 'Z':
            cmd_zero();
            break;
        case 'R':
            cmd_read();
            break;
        case 'G':
            cmd_go();
            break;
        default:
            tx_nak(LOADER_ERR_COMMAND);
            break;
        }
    }
}
