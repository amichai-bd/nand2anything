/* Actual loader source, scripted MMIO; no RTL/target execution. */
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <string.h>
#define N2L_LOADER_HOST_TEST 1
#include "../../sw/firmware/boot_loader.c"

static jmp_buf escape;
static uint8_t input[256], output[256], holding;
static size_t input_size, consumed, produced;
static unsigned polls, inject, bauds, jumped, pending_thr, terminal_count;
static uint32_t words[4];
static void flush(void)
{
    if (pending_thr) {
        assert(produced < sizeof(output));
        output[produced++] = holding;
        pending_thr = 0;
    }
}
uint8_t test_lsr(void)
{
    flush();
    assert(!terminal_count && polls < 1000);
    polls++;
    if (polls == inject)
        return 0x63u; /* DR/THRE/TEMT and observed OE. */
    if (consumed == input_size)
        longjmp(escape, 2); /* Clean no-more-stimulus harness stop. */
    return 0x61u;
}
uint8_t test_rbr(void)
{
    assert(!terminal_count && consumed < input_size);
    return input[consumed++];
}
uint8_t *test_thr(void)
{
    assert(!terminal_count && !pending_thr);
    pending_thr = 1;
    return &holding;
}
void n2l_uart16550_init(uint32_t baud, uint8_t trigger)
{
    assert(baud == 500000 && trigger == 0 && !terminal_count);
}
void n2l_uart16550_set_divisor(uint16_t divisor)
{
    assert(!terminal_count && bauds < 3 && divisor == (bauds == 1 ? 108 : 25));
    bauds++;
}
void n2l_loader_test_terminal(void)
{
    assert(loader_overrun == 2 && !pending_thr);
    terminal_count++;
    longjmp(escape, 1);
}
void boot_loader_jump(uint32_t entry, uint32_t dtb)
{
    flush();
    assert(!terminal_count && entry == 0x80400000 && dtb == 0x83ff0000);
    jumped++;
    longjmp(escape, 3);
}
static void byte(uint8_t value) { input[input_size++] = value; }
static void u32(uint32_t value)
{
    for (unsigned i=0; i<4; i++) byte((uint8_t)(value >> (8*i)));
}
static void request(uint8_t op, uint32_t size)
{
    byte(op); u32((uint32_t)(uintptr_t)words); u32(size);
}
static void setup(unsigned fault)
{
    assert((uintptr_t)words <= UINT32_MAX);
    memset(words, 0xa5, sizeof(words));
    input_size=consumed=produced=0;
    polls=bauds=jumped=pending_thr=terminal_count=0;
    loader_overrun=0;inject=fault;
    byte('P');byte('B');byte(25);byte(0);
    byte('B');byte(108);byte(0);byte('B');byte(25);byte(0);
    request('W',4);byte(1);byte(2);byte(3);byte(4);u32(0xb63cfbcdu);
    request('R',4);request('Z',4);byte('X');
    byte('G');u32(0x80400000);u32(0x83ff0000);
    byte('P'); /* Always queued; clean G leaves it untouched. */
}
int main(void)
{
    setup(0);
    int reason=setjmp(escape);
    if (!reason) boot_loader_main();
    assert(reason==3 && jumped==1 && bauds==3 && terminal_count==0);
    assert(consumed==input_size-1 && words[0]==0);
    const uint8_t expected[] = "\r\nn2l-boot N2L1\r\n\x06" "N2L1\x06\x06\x06\x06\xcd\xfb\x3c\xb6"
        "\x06\x01\x02\x03\x04\xcd\xfb\x3c\xb6\x06\x15\x04\x06";
    assert(produced==sizeof(expected)-1 && memcmp(output,expected,produced)==0);
    unsigned total=polls;
    for (volatile unsigned fault=1; fault<=total; fault++) {
        setup(fault);
        reason=setjmp(escape);
        if (!reason) boot_loader_main();
        assert(reason==1 && terminal_count==1 && !jumped && polls==fault);
        /* Re-entering a poll with raw OE clear cannot clear sticky software
         * state. No further command/TX/divisor/jump is admitted. */
        size_t rx_before=consumed, tx_before=produced;
        unsigned baud_before=bauds;
        terminal_count=0;inject=0;
        reason=setjmp(escape);
        if (!reason) (void)loader_lsr();
        assert(reason==1 && terminal_count==1 && loader_overrun==2);
        assert(consumed==rx_before && produced==tx_before && bauds==baud_before && !jumped);
    }
    printf("PASS actual-loader baseline + %u observed-OE poll injections; sticky terminal/no queued G\n",total);
    return 0;
}
