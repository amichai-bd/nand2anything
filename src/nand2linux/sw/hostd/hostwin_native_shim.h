/* Native MMIO/usercopy fixture for the exact driver read/write/open code. */
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#define __iomem
#define __user
#define BIT(n) (1u<<(n))
#define READ_ONCE(v) (v)
#define container_of(p,t,f) ((t *)((char *)(p)-offsetof(t,f)))
#define cpu_to_le32(v) (v)
#define ERESTARTSYS 512
#define GFP_KERNEL 0
#define min(a,b) ((a)<(b)?(a):(b))
typedef uint8_t u8;
typedef uint32_t u32;
typedef unsigned __poll_t;
typedef int irqreturn_t;
typedef int spinlock_t;
typedef int wait_queue_head_t;
typedef int poll_table;
struct mutex {int locked;};
struct inode {int unused;};
struct device {int unused;};
struct miscdevice {int unused;};
struct file {void *private_data;unsigned f_flags;};
#define IRQ_NONE 0
#define IRQ_HANDLED 1
#define EPOLLIN 1
#define EPOLLRDNORM 64
static _Alignas(4) unsigned char mmio[256],window[65536];
static unsigned writes,window_writes,ack_writes,irq_depth,user_fault,expected_writes;
static u32 readl(const void *p){u32 v;assert(!((uintptr_t)p&3));memcpy(&v,p,4);return v;}
static void writel(u32 v,void *p){
    assert(!((uintptr_t)p&3));writes++;
    if((uintptr_t)p>=(uintptr_t)window&&(uintptr_t)p<(uintptr_t)window+sizeof(window))window_writes++;
    memcpy(p,&v,4);
    if(p==mmio+12){assert(window_writes==expected_writes);ack_writes++;if(v==readl(mmio+8)){u32 zero=0;memcpy(mmio+4,&zero,4);}}
}
static void put_unaligned_le32(u32 v,void *p){memcpy(p,&v,4);}
static u32 get_unaligned_le32(const void *p){u32 v;memcpy(&v,p,4);return v;}
static int mutex_lock_interruptible(struct mutex *m){assert(!m->locked);m->locked=1;return 0;}
static void mutex_lock(struct mutex *m){assert(!mutex_lock_interruptible(m));}
static void mutex_unlock(struct mutex *m){assert(m->locked);m->locked=0;}
#define spin_lock_irqsave(lock, flags) do {(void)(lock);(flags)=0;}while(0)
#define spin_unlock_irqrestore(lock, flags) do {(void)(lock);(void)(flags);}while(0)
static void disable_irq_nosync(int irq){(void)irq;irq_depth++;}
static void enable_irq(int irq){(void)irq;assert(irq_depth);irq_depth--;}
#define wake_up_interruptible(q) ((void)(q))
#define wait_event_interruptible(q, cond) ((void)(q), (cond)?0:1)
static int copy_to_user(void *dst,const void *src,size_t n){if(user_fault)return 1;memcpy(dst,src,n);return 0;}
#define copy_from_user copy_to_user
static void *memdup_user(const void *src,size_t n){if(user_fault)return (void *)(intptr_t)-EFAULT;void *p=malloc(n);assert(p);memcpy(p,src,n);return p;}
#define IS_ERR(p) ((uintptr_t)(p)>(uintptr_t)-4096)
#define PTR_ERR(p) ((intptr_t)(p))
#define kfree free
#define dev_err(dev, ...) ((void)(dev))
static int nonseekable_open(struct inode *i,struct file *f){(void)i;(void)f;return 0;}
static void poll_wait(struct file *f,wait_queue_head_t *q,poll_table *t){(void)f;(void)q;(void)t;}
