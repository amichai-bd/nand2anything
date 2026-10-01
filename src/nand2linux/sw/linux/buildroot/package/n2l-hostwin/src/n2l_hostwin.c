// SPDX-License-Identifier: GPL-2.0-only
/*
 * nand2linux host window mailbox (issue #162): the Linux side of the UART
 * host bridge's file drop. The host fills a 64 KiB on-chip device window word
 * by word, describes the chunk in the mailbox and commits it by writing SEQ,
 * which raises STATUS.pending and a level interrupt (PLIC source 3) until this
 * side writes the consumed SEQ to ACK.
 *
 * Contract: wiki/src/nand2linux/hostbridge/HAS.md ("Shared window", "Mailbox",
 * "Drop protocol") and wiki/src/nand2linux/hostbridge/LINUX.md. Device tree:
 * compatible "nand2linux,host-mailbox", one 256-byte reg, one interrupt, and
 * nand2linux,window = <&hostwin> naming the 64 KiB window node.
 *   +0x00 CAPABILITY  ro  0x4d420100
 *   +0x04 STATUS      ro  bit 0 pending
 *   +0x08 SEQ         ro  the host's commit value
 *   +0x0c ACK         wo  the SEQ consumed (full word); equal to SEQ clears pending
 *   +0x10 SIZE        ro  chunk bytes
 *   +0x14 OFFSET      ro  byte offset of the chunk inside the window
 *   +0x20 NAME        ro  32 bytes, NUL-padded, byte 0 in the low byte of the first word
 *   +0x40 SHA256      ro  32-byte digest of the complete file, same byte order
 * Only naturally aligned 32-bit accesses are legal on both windows (readl and
 * writel; the window is a device window, so it is never cached and no cache
 * maintenance is needed).
 *
 * /dev/n2l_hostwin (misc): read() blocks until pending (O_NONBLOCK: -EAGAIN)
 * and returns one record, the 80-byte little-endian descriptor below followed
 * by SIZE bytes copied from the window at OFFSET; a buffer too short for the
 * whole record is -EINVAL. Exclusive opens own one delivered record. Legacy
 * write4 ACK requires its exact SEQ; RPC replies use the bounded N2LR envelope
 * in n2l_hostwin_uapi.h and write the window before ACK. poll() reports only
 * undelivered records. Owner close leaves unanswered pending state intact.
 *
 * Interrupt pattern: the level stays asserted until ACK, so the hard handler
 * masks the line with disable_irq_nosync(), wakes the reader and returns; the
 * ACK write re-enables it (enable_irq) once, balanced by the `masked` flag.
 * A chunk whose OFFSET + SIZE runs past the window is acknowledged by the
 * driver itself and reported as -EIO so a misbehaving host cannot wedge the
 * interrupt.
 */

#include "n2l_hostwin_uapi.h"
#ifdef N2L_HOSTWIN_NATIVE_TEST
#include "hostwin_native_shim.h"
#else
#include <linux/bits.h>
#include <linux/fs.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/of_address.h>
#include <linux/platform_device.h>
#include <linux/poll.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/unaligned.h>
#include <linux/wait.h>
#endif

#define N2L_MB_CAPABILITY	0x00
#define N2L_MB_STATUS		0x04
#define N2L_MB_SEQ		0x08
#define N2L_MB_ACK		0x0c
#define N2L_MB_SIZE		0x10
#define N2L_MB_OFFSET		0x14
#define N2L_MB_NAME		0x20
#define N2L_MB_SHA256		0x40

#define N2L_MB_CAPABILITY_VALUE	0x4d420100
#define N2L_MB_STATUS_PENDING	BIT(0)
#define N2L_MB_NAME_BYTES	32
#define N2L_MB_SHA256_BYTES	32
#define N2L_HOSTWIN_BYTES	65536

/* The record head handed to userspace: 80 bytes, every word little endian. */
struct n2l_hostwin_desc {
	__le32 seq;
	__le32 size;
	__le32 offset;
	__le32 capability;
	u8 name[N2L_MB_NAME_BYTES];
	u8 sha256[N2L_MB_SHA256_BYTES];
};

struct n2l_hostwin {
	struct device *dev;
	void __iomem *mbox;
	void __iomem *win;
	int irq;
	struct miscdevice misc;
	wait_queue_head_t wait;
	struct mutex read_lock;	/* one record copy at a time */
	spinlock_t irq_lock;	/* `masked` is shared by the handler and ACK */
	bool masked;
	bool owned, delivered, rpc;
	u32 delivered_seq;
	u8 *bounce;		/* N2L_HOSTWIN_BYTES, the chunk read out word by word */
};

static bool n2l_hostwin_pending(struct n2l_hostwin *hw)
{
	return readl(hw->mbox + N2L_MB_STATUS) & N2L_MB_STATUS_PENDING;
}

static irqreturn_t n2l_hostwin_isr(int irq, void *data)
{
	struct n2l_hostwin *hw = data;
	unsigned long flags;

	if (!n2l_hostwin_pending(hw))
		return IRQ_NONE;
	/* Level interrupt: mask until userspace acknowledges, never spin. */
	spin_lock_irqsave(&hw->irq_lock, flags);
	if (!hw->masked) {
		hw->masked = true;
		disable_irq_nosync(irq);
	}
	spin_unlock_irqrestore(&hw->irq_lock, flags);
	wake_up_interruptible(&hw->wait);
	return IRQ_HANDLED;
}

static void n2l_hostwin_ack(struct n2l_hostwin *hw, u32 seq)
{
	unsigned long flags;

	writel(seq, hw->mbox + N2L_MB_ACK);
	spin_lock_irqsave(&hw->irq_lock, flags);
	if (hw->masked) {
		hw->masked = false;
		enable_irq(hw->irq);
	}
	spin_unlock_irqrestore(&hw->irq_lock, flags);
}

/* 32 NUL-padded bytes held as eight words, byte 0 in the low byte of word 0. */
static void n2l_hostwin_read_bytes(struct n2l_hostwin *hw, unsigned int reg, u8 *out,
				   unsigned int bytes)
{
	unsigned int i;

	for (i = 0; i < bytes; i += 4)
		put_unaligned_le32(readl(hw->mbox + reg + i), out + i);
}

static struct n2l_hostwin *n2l_hostwin_of(struct file *file)
{
	return container_of(file->private_data, struct n2l_hostwin, misc);
}

static int n2l_hostwin_open(struct inode *inode, struct file *file)
{
	struct n2l_hostwin *hw = n2l_hostwin_of(file);
	int ret = mutex_lock_interruptible(&hw->read_lock);
	if (ret)
		return ret;
	if (hw->owned) {
		ret = -EBUSY;
	} else {
		ret = nonseekable_open(inode, file);
		if (!ret) {
			hw->owned = true;
			hw->delivered = false;
		}
	}
	mutex_unlock(&hw->read_lock);
	return ret;
}

static int n2l_hostwin_release(struct inode *inode, struct file *file)
{
	struct n2l_hostwin *hw = n2l_hostwin_of(file);
	mutex_lock(&hw->read_lock);
	/* Pending survives owner death; next daemon gets a fresh snapshot. */
	hw->delivered = false;
	hw->owned = false;
	mutex_unlock(&hw->read_lock);
	wake_up_interruptible(&hw->wait);
	return 0;
}

static long n2l_hostwin_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	__u32 abi = N2L_HOSTWIN_ABI;
	if (cmd != N2L_HOSTWIN_GET_ABI)
		return -ENOTTY;
	return copy_to_user((void __user *)arg, &abi, sizeof(abi)) ? -EFAULT : 0;
}

static bool n2l_hostwin_readable(struct n2l_hostwin *hw)
{
	return !READ_ONCE(hw->delivered) && n2l_hostwin_pending(hw);
}

static ssize_t n2l_hostwin_read(struct file *file, char __user *buf, size_t count,
				loff_t *ppos)
{
	struct n2l_hostwin *hw = n2l_hostwin_of(file);
	struct n2l_hostwin_desc desc;
	u32 seq, size, offset, first, last, word, i;
	ssize_t ret;

	if (file->f_flags & O_NONBLOCK) {
		if (!n2l_hostwin_readable(hw))
			return -EAGAIN;
	} else if (wait_event_interruptible(hw->wait, n2l_hostwin_readable(hw))) {
		return -ERESTARTSYS;
	}
	ret = mutex_lock_interruptible(&hw->read_lock);
	if (ret)
		return ret;
	if (!n2l_hostwin_readable(hw)) {
		ret = -EAGAIN;	/* consumed by another reader meanwhile */
		goto out;
	}
	seq = readl(hw->mbox + N2L_MB_SEQ);
	size = readl(hw->mbox + N2L_MB_SIZE);
	offset = readl(hw->mbox + N2L_MB_OFFSET);
	if (offset > N2L_HOSTWIN_BYTES || size > N2L_HOSTWIN_BYTES - offset) {
		dev_err(hw->dev, "seq %u: chunk offset %u + size %u exceeds the %u-byte window; discarded and acknowledged\n",
			seq, offset, size, N2L_HOSTWIN_BYTES);
		n2l_hostwin_ack(hw, seq);
		ret = -EIO;
		goto out;
	}
	if (count < sizeof(desc) + size) {
		ret = -EINVAL;
		goto out;
	}
	desc.seq = cpu_to_le32(seq);
	desc.size = cpu_to_le32(size);
	desc.offset = cpu_to_le32(offset);
	desc.capability = cpu_to_le32(readl(hw->mbox + N2L_MB_CAPABILITY));
	n2l_hostwin_read_bytes(hw, N2L_MB_NAME, desc.name, N2L_MB_NAME_BYTES);
	n2l_hostwin_read_bytes(hw, N2L_MB_SHA256, desc.sha256, N2L_MB_SHA256_BYTES);
	/* Whole words only: the chunk may start and end inside a word. */
	first = offset & ~3u;
	last = offset + size;
	for (i = first; i < last; i += 4) {
		word = readl(hw->win + i);
		put_unaligned_le32(word, hw->bounce + (i - first));
	}
	if (copy_to_user(buf, &desc, sizeof(desc)) ||
	    copy_to_user(buf + sizeof(desc), hw->bounce + (offset - first), size)) {
		ret = -EFAULT;
		goto out;
	}
	hw->delivered_seq = seq;
	{
		static const u8 marker[32] = N2L_RPC_MARKER;
		hw->rpc = !memcmp(desc.name, marker, sizeof(marker));
	}
	hw->delivered = true;
	ret = sizeof(desc) + size;
out:
	mutex_unlock(&hw->read_lock);
	return ret;
}

static ssize_t n2l_hostwin_write(struct file *file, const char __user *buf, size_t count,
				 loff_t *ppos)
{
	struct n2l_hostwin *hw = n2l_hostwin_of(file);
	u8 *reply;
	u32 seq, size = 0, i;
	ssize_t ret;

	if (count != 4 && (count < 12 + 64 || count > 12 + N2L_RPC_MAX))
		return -EINVAL;
	reply = memdup_user(buf, count);
	if (IS_ERR(reply))
		return PTR_ERR(reply);
	if (count == 4) {
		seq = get_unaligned_le32(reply);
	} else {
		seq = get_unaligned_le32(reply + 4);
		size = get_unaligned_le32(reply + 8);
		if (memcmp(reply, "N2LR", 4) || size != count - 12) {
			ret = -EINVAL;
			goto free;
		}
	}
	ret = mutex_lock_interruptible(&hw->read_lock);
	if (ret)
		goto free;
	if (!hw->delivered || !n2l_hostwin_pending(hw) ||
	    seq != hw->delivered_seq || seq != readl(hw->mbox + N2L_MB_SEQ)) {
		ret = -ESTALE;
		goto unlock;
	}
	if (hw->rpc != (count != 4)) {
		ret = -EINVAL;
		goto unlock;
	}
	/* Private copy validated completely before the first MMIO write.
	 * Pad the last partial word; the declared response length stays exact. */
	for (i = 0; i < size; i += 4) {
		u8 word[4] = {0};
		memcpy(word, reply + 12 + i, min(4u, size - i));
		writel(get_unaligned_le32(word), hw->win + i);
	}
	/* Ordered writel operations publish the response before ACK. */
	n2l_hostwin_ack(hw, seq);
	hw->delivered = false;
	wake_up_interruptible(&hw->wait);
	ret = count;
unlock:
	mutex_unlock(&hw->read_lock);
free:
	kfree(reply);
	return ret;
}

static __poll_t n2l_hostwin_poll(struct file *file, poll_table *wait)
{
	struct n2l_hostwin *hw = n2l_hostwin_of(file);

	poll_wait(file, &hw->wait, wait);
	return n2l_hostwin_readable(hw) ? EPOLLIN | EPOLLRDNORM : 0;
}

#ifndef N2L_HOSTWIN_NATIVE_TEST
static const struct file_operations n2l_hostwin_fops = {
	.owner = THIS_MODULE,
	.open = n2l_hostwin_open,
	.release = n2l_hostwin_release,
	.unlocked_ioctl = n2l_hostwin_ioctl,
	.read = n2l_hostwin_read,
	.write = n2l_hostwin_write,
	.poll = n2l_hostwin_poll,
};

static int n2l_hostwin_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct device_node *window;
	struct resource win_res;
	struct n2l_hostwin *hw;
	u32 capability;
	int ret;

	hw = devm_kzalloc(dev, sizeof(*hw), GFP_KERNEL);
	if (!hw)
		return -ENOMEM;
	hw->bounce = devm_kzalloc(dev, N2L_HOSTWIN_BYTES + 4, GFP_KERNEL);
	if (!hw->bounce)
		return -ENOMEM;
	hw->dev = dev;
	init_waitqueue_head(&hw->wait);
	mutex_init(&hw->read_lock);
	spin_lock_init(&hw->irq_lock);

	hw->mbox = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(hw->mbox))
		return PTR_ERR(hw->mbox);
	capability = readl(hw->mbox + N2L_MB_CAPABILITY);
	if (capability != N2L_MB_CAPABILITY_VALUE)
		return dev_err_probe(dev, -ENODEV, "mailbox capability %#010x, expected %#010x\n",
				     capability, N2L_MB_CAPABILITY_VALUE);

	window = of_parse_phandle(dev->of_node, "nand2linux,window", 0);
	if (!window)
		return dev_err_probe(dev, -EINVAL, "missing nand2linux,window\n");
	ret = of_address_to_resource(window, 0, &win_res);
	of_node_put(window);
	if (ret)
		return dev_err_probe(dev, ret, "window has no reg\n");
	if (resource_size(&win_res) != N2L_HOSTWIN_BYTES)
		return dev_err_probe(dev, -EINVAL, "window %pR is not %u bytes\n",
				     &win_res, N2L_HOSTWIN_BYTES);
	hw->win = devm_ioremap_resource(dev, &win_res);
	if (IS_ERR(hw->win))
		return PTR_ERR(hw->win);

	hw->irq = platform_get_irq(pdev, 0);
	if (hw->irq < 0)
		return hw->irq;
	ret = devm_request_irq(dev, hw->irq, n2l_hostwin_isr, 0, dev_name(dev), hw);
	if (ret)
		return dev_err_probe(dev, ret, "cannot request mailbox irq %d\n", hw->irq);

	hw->misc.minor = MISC_DYNAMIC_MINOR;
	hw->misc.name = "n2l_hostwin";
	hw->misc.fops = &n2l_hostwin_fops;
	hw->misc.parent = dev;
	ret = misc_register(&hw->misc);
	if (ret)
		return dev_err_probe(dev, ret, "cannot register /dev/n2l_hostwin\n");
	platform_set_drvdata(pdev, hw);
	dev_info(dev, "mailbox at %pR, window %pR, irq %d, /dev/n2l_hostwin\n",
		 platform_get_resource(pdev, IORESOURCE_MEM, 0), &win_res, hw->irq);
	return 0;
}

static void n2l_hostwin_remove(struct platform_device *pdev)
{
	struct n2l_hostwin *hw = platform_get_drvdata(pdev);

	misc_deregister(&hw->misc);
}

static const struct of_device_id n2l_hostwin_of_match[] = {
	{ .compatible = "nand2linux,host-mailbox" },
	{ }
};
MODULE_DEVICE_TABLE(of, n2l_hostwin_of_match);

static struct platform_driver n2l_hostwin_driver = {
	.probe = n2l_hostwin_probe,
	.remove = n2l_hostwin_remove,
	.driver = {
		.name = "n2l_hostwin",
		.of_match_table = n2l_hostwin_of_match,
	},
};
module_platform_driver(n2l_hostwin_driver);

MODULE_DESCRIPTION("nand2linux host window mailbox");
MODULE_LICENSE("GPL");

#endif /* !N2L_HOSTWIN_NATIVE_TEST */
