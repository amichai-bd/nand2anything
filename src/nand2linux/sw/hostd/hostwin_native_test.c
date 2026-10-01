#define N2L_HOSTWIN_NATIVE_TEST
#include "../linux/buildroot/package/n2l-hostwin/src/n2l_hostwin.c"
static void commit(unsigned seq,int rpc){
    memset(mmio,0,sizeof(mmio));memset(window,0xa5,sizeof(window));
    put_unaligned_le32(seq,mmio+8);put_unaligned_le32(64,mmio+16);
    put_unaligned_le32(1,mmio+4);
    if(rpc)memcpy(mmio+32,N2L_RPC_MARKER,sizeof(N2L_RPC_MARKER));
    else memcpy(mmio+32,"legacy",7);
}
int main(void){
    struct n2l_hostwin hw={.mbox=mmio,.win=window};
    static unsigned char bounce[65540],record[65616],reply[65549];hw.bounce=bounce;
    struct file owner={.private_data=&hw.misc,.f_flags=O_NONBLOCK},other=owner;
    assert(N2L_HOSTWIN_GET_ABI==0x80044e40u);
    u32 abi=0;assert(!n2l_hostwin_ioctl(&owner,N2L_HOSTWIN_GET_ABI,(unsigned long)&abi)&&abi==2);
    assert(n2l_hostwin_ioctl(&owner,0,(unsigned long)&abi)==-ENOTTY);
    user_fault=1;assert(n2l_hostwin_ioctl(&owner,N2L_HOSTWIN_GET_ABI,(unsigned long)&abi)==-EFAULT);user_fault=0;
    assert(!n2l_hostwin_open(NULL,&owner));assert(n2l_hostwin_open(NULL,&other)==-EBUSY);
    assert(n2l_hostwin_read(&owner,(char *)record,sizeof(record),NULL)==-EAGAIN);
    commit(7,1);assert(n2l_hostwin_isr(0,&hw)==IRQ_HANDLED&&irq_depth==1);
    assert(n2l_hostwin_isr(0,&hw)==IRQ_HANDLED&&irq_depth==1);
    assert(n2l_hostwin_poll(&owner,NULL));
    user_fault=1;assert(n2l_hostwin_read(&owner,(char *)record,sizeof(record),NULL)==-EFAULT);user_fault=0;
    assert(!hw.delivered);
    assert(n2l_hostwin_read(&owner,(char *)record,sizeof(record),NULL)==144);
    assert(!n2l_hostwin_poll(&owner,NULL));
    assert(n2l_hostwin_read(&owner,(char *)record,sizeof(record),NULL)==-EAGAIN);
    put_unaligned_le32(7,reply);assert(n2l_hostwin_write(&owner,(char *)reply,4,NULL)==-EINVAL);
    assert(!writes);
    memcpy(reply,"N2LR",4);put_unaligned_le32(8,reply+4);put_unaligned_le32(65,reply+8);
    memset(reply+12,0x3c,65);
    assert(n2l_hostwin_write(&owner,(char *)reply,77,NULL)==-ESTALE);
    put_unaligned_le32(7,reply+4);assert(n2l_hostwin_write(&owner,(char *)reply,76,NULL)==-EINVAL);
    user_fault=1;assert(n2l_hostwin_write(&owner,(char *)reply,77,NULL)==-EFAULT);user_fault=0;
    assert(!writes&&irq_depth==1);
    assert(!n2l_hostwin_release(NULL,&owner));assert(n2l_hostwin_pending(&hw)&&!writes);
    assert(!n2l_hostwin_open(NULL,&other));
    assert(n2l_hostwin_write(&other,(char *)reply,77,NULL)==-ESTALE);
    assert(n2l_hostwin_read(&other,(char *)record,sizeof(record),NULL)==144);
    expected_writes=17;
    assert(n2l_hostwin_write(&other,(char *)reply,77,NULL)==77);
    assert(window_writes==17&&ack_writes==1&&irq_depth==0&&!n2l_hostwin_pending(&hw));
    assert(!memcmp(window,reply+12,65)&&window[65]==0&&window[67]==0);
    assert(n2l_hostwin_write(&other,(char *)reply,77,NULL)==-ESTALE&&ack_writes==1);
    commit(8,0);assert(n2l_hostwin_isr(0,&hw)==IRQ_HANDLED);
    assert(n2l_hostwin_read(&other,(char *)record,sizeof(record),NULL)==144);
    put_unaligned_le32(8,reply+4);assert(n2l_hostwin_write(&other,(char *)reply,77,NULL)==-EINVAL);
    put_unaligned_le32(7,reply);assert(n2l_hostwin_write(&other,(char *)reply,4,NULL)==-ESTALE);
    put_unaligned_le32(8,reply);assert(n2l_hostwin_write(&other,(char *)reply,4,NULL)==4);
    assert(ack_writes==2&&!irq_depth);assert(!n2l_hostwin_release(NULL,&other));
    /* Exact64KiB payload is legal;65536+12 is a userspace reply, never window metadata. */
    assert(!n2l_hostwin_open(NULL,&owner));commit(9,1);
    put_unaligned_le32(65536,mmio+16);
    assert(n2l_hostwin_read(&owner,(char *)record,sizeof(record),NULL)==65616);
    memcpy(reply,"N2LR",4);put_unaligned_le32(9,reply+4);put_unaligned_le32(65536,reply+8);
    memset(reply+12,0x6d,65536);
    unsigned before=window_writes;
    assert(n2l_hostwin_write(&owner,(char *)reply,65549,NULL)==-EINVAL&&window_writes==before);
    expected_writes=window_writes+16384;
    assert(n2l_hostwin_write(&owner,(char *)reply,65548,NULL)==65548);
    assert(window_writes==expected_writes&&!memcmp(window,reply+12,65536));
    assert(!n2l_hostwin_release(NULL,&owner));
    puts("PASS exact driver ownership, ioctl, private-copy, pending, stale, reply-before-ACK and ownerclose paths");
    return 0;
}
