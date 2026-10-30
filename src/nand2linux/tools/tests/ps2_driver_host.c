/* Actual driver functions are included by the Python producer. Kernel/MMIO
 * boundary doubles only; no decoder copy. No device or kernel execution. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <linux/input-event-codes.h>
/* A failed check exits ASSERTION_EXIT instead of abort(): expected mutant
 * failures must not reach the host's core-dump handler as SIGABRT crashes. */
#define ASSERTION_EXIT 3
static void assertion_failed(const char *check, int line)
{ fprintf(stderr, "Assertion `%s' failed at line %d\n", check, line); exit(ASSERTION_EXIT); }
#define assert(c) ((c) ? (void)0 : assertion_failed(#c, __LINE__))
typedef uint8_t u8;
typedef uint32_t u32;
typedef int irqreturn_t;
typedef unsigned spinlock_t;
#define spin_lock_irqsave(lock,flags) do { assert(!*(lock)); *(lock)=1; (flags)=0; } while(0)
#define spin_unlock_irqrestore(lock,flags) do { (void)(flags); assert(*(lock)); *(lock)=0; } while(0)
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define __iomem
#define BIT(n) (1UL << (n))
#define GENMASK(h,l) ((~0UL >> (63-(h))) & (~0UL << (l)))
#define DECLARE_BITMAP(n,b) unsigned long n[((b)+63)/64]
#define test_bit(n,b) (!!((b)[(n)/64] & BIT((n)%64)))
#define __set_bit(n,b) ((b)[(n)/64] |= BIT((n)%64))
#define __clear_bit(n,b) ((b)[(n)/64] &= ~BIT((n)%64))
#define bitmap_zero(b,n) memset((b),0,(((n)+63)/64)*sizeof(unsigned long))
#define for_each_set_bit(n,b,max) for ((n)=0;(n)<(max);(n)++) if(test_bit(n,b))
struct input_dev { void *private; bool down[KEY_CNT]; };
struct event { unsigned key; int value; };
static struct event events[256];
static unsigned nevents, syncs, reads, writes, pos, queued;
static uint32_t status_bits, fifo[64], last_control;
static unsigned char mmio[256];
static void *input_get_drvdata(struct input_dev *d) { return d->private; }
static void input_event(struct input_dev *d,unsigned type,unsigned key,int value)
{
    if (type != EV_KEY) return;
    assert(key<KEY_CNT);
    /* Linux6.12.109 input_get_disposition: unchanged0/1 filtered;2 passes. */
    if(value!=2 && d->down[key]==!!value) return;
    if(value!=2) d->down[key]=!!value;
    assert(nevents<256);events[nevents++]=(struct event){key,value};
}
static void input_report_key(struct input_dev *d,unsigned key,int value)
{ input_event(d,EV_KEY,key,!!value); }
static void input_sync(struct input_dev *d) { (void)d; syncs++; }
static u32 readl(const void *p)
{
    if(p==mmio+0x50) return status_bits | (pos<queued ? 1:0);
    assert(p==mmio+0x4c && pos<queued);reads++;return fifo[pos++];
}
static void writel(u32 v,void *p)
{
    assert(p==mmio+0x54);last_control=v;writes++;
    if(v&2) pos=queued;
    if(v&4) status_bits=0;
}
#include "driver_under_test.h"
static struct input_dev input;
static struct n2l_ps2_kbd kbd;
static void fresh(void)
{
    memset(&input,0,sizeof(input));memset(&kbd,0,sizeof(kbd));
    input.private=&kbd;kbd.input=&input;kbd.base=mmio;kbd.enabled=true;
    nevents=syncs=reads=writes=pos=queued=status_bits=last_control=0;
}
static void expect(unsigned index,unsigned key,int value)
{ assert(index<nevents && events[index].key==key && events[index].value==value); }
int main(void)
{
    fresh();
    n2l_ps2_decode(&kbd,0x1c);n2l_ps2_decode(&kbd,0x1c);n2l_ps2_decode(&kbd,0x1c);
    n2l_ps2_decode(&kbd,0xf0);n2l_ps2_decode(&kbd,0x1c);
    n2l_ps2_decode(&kbd,0xf0);n2l_ps2_decode(&kbd,0x1c);
    assert(nevents==4);expect(0,KEY_A,1);expect(1,KEY_A,2);expect(2,KEY_A,2);expect(3,KEY_A,0);
    fresh();
    n2l_ps2_decode(&kbd,0xe0);n2l_ps2_decode(&kbd,0x75);
    n2l_ps2_decode(&kbd,0xe0);n2l_ps2_decode(&kbd,0x75);
    n2l_ps2_decode(&kbd,0xe0);n2l_ps2_decode(&kbd,0xf0);n2l_ps2_decode(&kbd,0x75);
    assert(nevents==3);expect(0,KEY_UP,1);expect(1,KEY_UP,2);expect(2,KEY_UP,0);
    /* Both tag errors clear every held key and partial E0/F0 state. */
    for(unsigned error=8;error<=9;error++) {
        fresh();n2l_ps2_decode(&kbd,0x12);n2l_ps2_decode(&kbd,0x1c);
        n2l_ps2_decode(&kbd,0xe0);n2l_ps2_decode(&kbd,0xf0);
        n2l_ps2_decode(&kbd,BIT(error)|0x75);
        assert(nevents==4 && !input.down[KEY_A] && !input.down[KEY_LEFTSHIFT]);
        assert(!kbd.extended && !kbd.release && !kbd.pause_bytes && kbd.tagged_bytes==1);
        n2l_ps2_decode(&kbd,0x1c);expect(4,KEY_A,1);
    }
    /* Overflow, parity/frame sticky or timeout: discard uncertain FIFO before
     * any pop; error interrupt is handled even with no queued DATA. */
    for(unsigned bit=7;bit<=10;bit++) {
        fresh();n2l_ps2_decode(&kbd,0x14);n2l_ps2_decode(&kbd,0xe1);
        status_bits=BIT(10)|BIT(bit);fifo[0]=0x1c;queued=1;
        assert(n2l_ps2_kbd_isr(2,&kbd)==IRQ_HANDLED);
        assert(reads==0 && last_control==7 && pos==queued && !status_bits);
        assert(nevents==2 && !input.down[KEY_LEFTCTRL] && !kbd.pause_bytes);
        expect(1,KEY_LEFTCTRL,0);assert(kbd.overflows==(bit==7));
        assert(n2l_ps2_kbd_isr(2,&kbd)==IRQ_NONE && nevents==2);
        n2l_ps2_decode(&kbd,0x14);expect(2,KEY_LEFTCTRL,1);
    }
    fresh();n2l_ps2_decode(&kbd,0x12);status_bits=BIT(10);
    assert(n2l_ps2_kbd_isr(2,&kbd)==IRQ_HANDLED && !input.down[KEY_LEFTSHIFT]);
    fresh();n2l_ps2_decode(&kbd,0x12);n2l_ps2_decode(&kbd,0xff);
    assert(kbd.unknown_codes==1 && input.down[KEY_LEFTSHIFT]);
    /* Clock-activity sticky alone is not loss and must not release keys. */
    fresh();n2l_ps2_decode(&kbd,0x12);status_bits=BIT(11);fifo[0]=0x1c;queued=1;
    assert(n2l_ps2_kbd_isr(2,&kbd)==IRQ_HANDLED && reads==1 && last_control==5);
    assert(input.down[KEY_LEFTSHIFT] && input.down[KEY_A]);
    n2l_ps2_kbd_close(&input);assert(last_control==0 && !input.down[KEY_A]);
    fifo[1]=0x1c;queued=2;unsigned before=reads;
    assert(n2l_ps2_kbd_isr(2,&kbd)==IRQ_NONE && reads==before && !kbd.enabled);
    assert(n2l_ps2_kbd_open(&input)==0 && last_control==7);
    assert(!test_bit(KEY_A,kbd.held) && kbd.enabled && pos==queued);
    puts("actual PS2 decoder/IRQ repeat and recovery PASS");return 0;
}
