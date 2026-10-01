// SPDX-License-Identifier: GPL-2.0-only
/*
 * nand2linux receive-only PS/2 keyboard (issue #74): an input device over the
 * n2l_ps2 window of the nand2linux SoC.
 *
 * Contract: wiki/src/nand2linux/input/HAS.md ("Linux driver" and "Outer
 * adapter"). Device tree: compatible "nand2linux,ps2-rx", one 256-byte reg
 * window, one level interrupt (PLIC source 2):
 *   +0x4c DATA     read pops one raw scan code Set 2 byte: [7:0] byte,
 *                  [8] parity error, [9] frame error (travel with the byte)
 *   +0x50 STATUS   [0] valid, [1] empty, [2] full, [6:3] count, [7] overflow,
 *                  [8] parity seen, [9] frame seen, [10] any error (incl.
 *                  timeout), [11] clock activity; sticky bits 7..11
 *   +0x54 CONTROL  [0] enable (rw), [1] clear FIFO (w1p), [2] clear sticky
 *                  diagnostics (w1p); bits above 2 must be zero
 * Only naturally aligned 32-bit accesses are legal (readl/writel); any other
 * width or offset is a load/store access fault, so this driver never touches
 * the window with anything but word accessors and never writes DATA/STATUS.
 *
 * The hardware cannot transmit: no reset, LED, typematic or scan-set command
 * is ever sent (no serio port, no atkbd), the keyboard runs in its power-on
 * default scan code Set 2, and the driver decodes that stream: E0 selects the
 * extended table, F0 marks the following code as a release. A byte tagged
 * with a parity or frame error, an unknown code or an over-long prefix run
 * discards the pending prefixes and is counted; nothing is retried because
 * nothing can be requested again. The "Pause" key's E1 sequence is reported
 * only as MSC_SCAN. Keyboard LEDs cannot follow the lock state.
 */

#include <linux/bitops.h>
#include <linux/bitmap.h>
#include <linux/init.h>
#include <linux/input.h>
#include <linux/interrupt.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/spinlock.h>

#define N2L_PS2_DATA			0x4c
#define N2L_PS2_STATUS			0x50
#define N2L_PS2_CONTROL			0x54

#define N2L_PS2_DATA_BYTE		GENMASK(7, 0)
#define N2L_PS2_DATA_PARITY_ERROR	BIT(8)
#define N2L_PS2_DATA_FRAME_ERROR	BIT(9)

#define N2L_PS2_STATUS_VALID		BIT(0)
#define N2L_PS2_STATUS_OVERFLOW		BIT(7)
#define N2L_PS2_STATUS_ERROR		BIT(10)
#define N2L_PS2_STATUS_STICKY		GENMASK(11, 7)

#define N2L_PS2_CONTROL_ENABLE		BIT(0)
#define N2L_PS2_CONTROL_CLEAR_FIFO	BIT(1)
#define N2L_PS2_CONTROL_CLEAR_ERRORS	BIT(2)

#define N2L_PS2_FIFO_DEPTH		8
/* Set 2 prefixes */
#define N2L_PS2_PREFIX_EXTENDED		0xe0
#define N2L_PS2_PREFIX_RELEASE		0xf0
#define N2L_PS2_PREFIX_PAUSE		0xe1

/* Scan code Set 2 without a prefix: index = code, value = KEY_* (0 = unmapped) */
static const unsigned short n2l_ps2_set2_plain[128] = {
	[0x01] = KEY_F9,	[0x03] = KEY_F5,	[0x04] = KEY_F3,
	[0x05] = KEY_F1,	[0x06] = KEY_F2,	[0x07] = KEY_F12,
	[0x09] = KEY_F10,	[0x0a] = KEY_F8,	[0x0b] = KEY_F6,
	[0x0c] = KEY_F4,	[0x0d] = KEY_TAB,	[0x0e] = KEY_GRAVE,
	[0x11] = KEY_LEFTALT,	[0x12] = KEY_LEFTSHIFT,	[0x14] = KEY_LEFTCTRL,
	[0x15] = KEY_Q,		[0x16] = KEY_1,		[0x1a] = KEY_Z,
	[0x1b] = KEY_S,		[0x1c] = KEY_A,		[0x1d] = KEY_W,
	[0x1e] = KEY_2,		[0x21] = KEY_C,		[0x22] = KEY_X,
	[0x23] = KEY_D,		[0x24] = KEY_E,		[0x25] = KEY_4,
	[0x26] = KEY_3,		[0x29] = KEY_SPACE,	[0x2a] = KEY_V,
	[0x2b] = KEY_F,		[0x2c] = KEY_T,		[0x2d] = KEY_R,
	[0x2e] = KEY_5,		[0x31] = KEY_N,		[0x32] = KEY_B,
	[0x33] = KEY_H,		[0x34] = KEY_G,		[0x35] = KEY_Y,
	[0x36] = KEY_6,		[0x3a] = KEY_M,		[0x3b] = KEY_J,
	[0x3c] = KEY_U,		[0x3d] = KEY_7,		[0x3e] = KEY_8,
	[0x41] = KEY_COMMA,	[0x42] = KEY_K,		[0x43] = KEY_I,
	[0x44] = KEY_O,		[0x45] = KEY_0,		[0x46] = KEY_9,
	[0x49] = KEY_DOT,	[0x4a] = KEY_SLASH,	[0x4b] = KEY_L,
	[0x4c] = KEY_SEMICOLON,	[0x4d] = KEY_P,		[0x4e] = KEY_MINUS,
	[0x52] = KEY_APOSTROPHE, [0x54] = KEY_LEFTBRACE, [0x55] = KEY_EQUAL,
	[0x58] = KEY_CAPSLOCK,	[0x59] = KEY_RIGHTSHIFT, [0x5a] = KEY_ENTER,
	[0x5b] = KEY_RIGHTBRACE, [0x5d] = KEY_BACKSLASH, [0x61] = KEY_102ND,
	[0x66] = KEY_BACKSPACE,	[0x69] = KEY_KP1,	[0x6b] = KEY_KP4,
	[0x6c] = KEY_KP7,	[0x70] = KEY_KP0,	[0x71] = KEY_KPDOT,
	[0x72] = KEY_KP2,	[0x73] = KEY_KP5,	[0x74] = KEY_KP6,
	[0x75] = KEY_KP8,	[0x76] = KEY_ESC,	[0x77] = KEY_NUMLOCK,
	[0x78] = KEY_F11,	[0x79] = KEY_KPPLUS,	[0x7a] = KEY_KP3,
	[0x7b] = KEY_KPMINUS,	[0x7c] = KEY_KPASTERISK, [0x7d] = KEY_KP9,
	[0x7e] = KEY_SCROLLLOCK, [0x7f] = KEY_SYSRQ,
};

/* Scan code Set 2 after the E0 prefix */
static const unsigned short n2l_ps2_set2_extended[128] = {
	[0x11] = KEY_RIGHTALT,	[0x14] = KEY_RIGHTCTRL,	[0x1f] = KEY_LEFTMETA,
	[0x27] = KEY_RIGHTMETA,	[0x2f] = KEY_COMPOSE,	[0x4a] = KEY_KPSLASH,
	[0x5a] = KEY_KPENTER,	[0x69] = KEY_END,	[0x6b] = KEY_LEFT,
	[0x6c] = KEY_HOME,	[0x70] = KEY_INSERT,	[0x71] = KEY_DELETE,
	[0x72] = KEY_DOWN,	[0x74] = KEY_RIGHT,	[0x75] = KEY_UP,
	[0x7a] = KEY_PAGEDOWN,	[0x7c] = KEY_PRINT,	[0x7d] = KEY_PAGEUP,
	[0x37] = KEY_POWER,	[0x3f] = KEY_SLEEP,	[0x5e] = KEY_WAKEUP,
};

struct n2l_ps2_kbd {
	struct device *dev;
	struct input_dev *input;
	void __iomem *base;
	int irq;
	spinlock_t lock; /* IRQ and input open/close share decoder and held keys. */
	bool enabled;
	/* Set 2 decoder state: prefixes seen since the last complete code */
	bool extended;
	bool release;
	unsigned int pause_bytes;	/* remaining bytes of an E1 Pause sequence */
	unsigned long tagged_bytes;	/* bytes with a parity/frame tag, dropped */
	unsigned long unknown_codes;
	unsigned long overflows;
	DECLARE_BITMAP(held, KEY_CNT);
};

static void n2l_ps2_reset_decoder(struct n2l_ps2_kbd *kbd)
{
	kbd->extended = false;
	kbd->release = false;
	kbd->pause_bytes = 0;
}

/* A lost break can otherwise leave a modifier held forever. No attempt is
 * made to reconstruct lost keys; the next trustworthy make starts anew. */
static void n2l_ps2_release_keys(struct n2l_ps2_kbd *kbd)
{
	unsigned int key;

	for_each_set_bit(key, kbd->held, KEY_CNT)
		input_report_key(kbd->input, key, 0);
	bitmap_zero(kbd->held, KEY_CNT);
	input_sync(kbd->input);
	n2l_ps2_reset_decoder(kbd);
}

static void n2l_ps2_decode(struct n2l_ps2_kbd *kbd, u32 word)
{
	u8 code = word & N2L_PS2_DATA_BYTE;
	unsigned short key;

	if (word & (N2L_PS2_DATA_PARITY_ERROR | N2L_PS2_DATA_FRAME_ERROR)) {
		/* the byte is unreliable and cannot be re-requested: drop it and
		 * every prefix that led to it */
		kbd->tagged_bytes++;
		n2l_ps2_release_keys(kbd);
		return;
	}
	if (kbd->pause_bytes) {
		/* E1 14 77 E1 F0 14 F0 77: reported as raw scan codes only */
		input_event(kbd->input, EV_MSC, MSC_SCAN, code);
		kbd->pause_bytes--;
		return;
	}
	switch (code) {
	case N2L_PS2_PREFIX_EXTENDED:
		kbd->extended = true;
		return;
	case N2L_PS2_PREFIX_RELEASE:
		kbd->release = true;
		return;
	case N2L_PS2_PREFIX_PAUSE:
		input_event(kbd->input, EV_MSC, MSC_SCAN, code);
		n2l_ps2_reset_decoder(kbd);
		kbd->pause_bytes = 7;
		return;
	default:
		break;
	}
	if (code & 0x80) {
		/* 0x83 (F7) is the one plain code above 0x7f in Set 2; everything
		 * else there is an unexpected response/echo/ack byte */
		key = (code == 0x83 && !kbd->extended) ? KEY_F7 : 0;
	} else {
		key = kbd->extended ? n2l_ps2_set2_extended[code] : n2l_ps2_set2_plain[code];
	}
	input_event(kbd->input, EV_MSC, MSC_SCAN, (kbd->extended ? 0xe000 : 0) | code);
	if (key) {
		if (kbd->release) {
			if (test_bit(key, kbd->held)) {
				__clear_bit(key, kbd->held);
				input_report_key(kbd->input, key, 0);
			}
		} else if (test_bit(key, kbd->held)) {
			/* input_report_key booleanizes its value: repeats must use
			 * input_event directly, or input core filters the make. */
			input_event(kbd->input, EV_KEY, key, 2);
		} else {
			__set_bit(key, kbd->held);
			input_report_key(kbd->input, key, 1);
		}
	} else {
		kbd->unknown_codes++;
	}
	input_sync(kbd->input);
	kbd->extended = false;
	kbd->release = false;
}

static irqreturn_t n2l_ps2_kbd_isr(int irq, void *data)
{
	struct n2l_ps2_kbd *kbd = data;
	unsigned int drained = 0;
	unsigned long flags;
	irqreturn_t result = IRQ_NONE;
	u32 status;

	spin_lock_irqsave(&kbd->lock, flags);
	/* A previously dispatched IRQ may acquire the lock after close. */
	if (!kbd->enabled)
		goto out;
	/* The level stays high while the FIFO is nonempty; drain it completely
	 * (at most one FIFO of bytes plus what arrives meanwhile). Every DATA
	 * read is one naturally aligned word and pops exactly one byte. */
	while (drained < 4 * N2L_PS2_FIFO_DEPTH) {
		status = readl(kbd->base + N2L_PS2_STATUS);
		if (status & N2L_PS2_STATUS_ERROR) {
			if (status & N2L_PS2_STATUS_OVERFLOW)
				kbd->overflows++;
			n2l_ps2_release_keys(kbd);
			/* Surviving FIFO bytes may span a lost prefix/break. Drop
			 * the uncertain epoch rather than replaying them as keys. */
			writel(N2L_PS2_CONTROL_ENABLE | N2L_PS2_CONTROL_CLEAR_FIFO |
			       N2L_PS2_CONTROL_CLEAR_ERRORS, kbd->base + N2L_PS2_CONTROL);
			result = IRQ_HANDLED;
			goto out;
		}
		if (!(status & N2L_PS2_STATUS_VALID))
			break;
		n2l_ps2_decode(kbd, readl(kbd->base + N2L_PS2_DATA));
		drained++;
	}
	if (status & N2L_PS2_STATUS_STICKY) {
		writel(N2L_PS2_CONTROL_ENABLE | N2L_PS2_CONTROL_CLEAR_ERRORS,
		       kbd->base + N2L_PS2_CONTROL);
	}
	result = drained ? IRQ_HANDLED : IRQ_NONE;
out:
	spin_unlock_irqrestore(&kbd->lock, flags);
	return result;
}

static int n2l_ps2_kbd_open(struct input_dev *input)
{
	struct n2l_ps2_kbd *kbd = input_get_drvdata(input);
	unsigned long flags;

	spin_lock_irqsave(&kbd->lock, flags);
	n2l_ps2_release_keys(kbd);
	/* enable, discard whatever arrived while disabled, clear diagnostics:
	 * the one legal write shape (word, bits 2:0 only) */
	writel(N2L_PS2_CONTROL_ENABLE | N2L_PS2_CONTROL_CLEAR_FIFO |
	       N2L_PS2_CONTROL_CLEAR_ERRORS, kbd->base + N2L_PS2_CONTROL);
	kbd->enabled = true;
	spin_unlock_irqrestore(&kbd->lock, flags);
	return 0;
}

static void n2l_ps2_kbd_close(struct input_dev *input)
{
	struct n2l_ps2_kbd *kbd = input_get_drvdata(input);
	unsigned long flags;

	spin_lock_irqsave(&kbd->lock, flags);
	kbd->enabled = false;
	/* disable masks the interrupt; queued bytes are kept by the hardware
	 * and discarded on the next open */
	writel(0, kbd->base + N2L_PS2_CONTROL);
	n2l_ps2_release_keys(kbd);
	spin_unlock_irqrestore(&kbd->lock, flags);
}

static int n2l_ps2_kbd_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct n2l_ps2_kbd *kbd;
	struct input_dev *input;
	unsigned int i;
	int ret;

	kbd = devm_kzalloc(dev, sizeof(*kbd), GFP_KERNEL);
	if (!kbd)
		return -ENOMEM;
	kbd->dev = dev;
	spin_lock_init(&kbd->lock);
	kbd->base = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(kbd->base))
		return PTR_ERR(kbd->base);
	kbd->irq = platform_get_irq(pdev, 0);
	if (kbd->irq < 0)
		return kbd->irq;

	input = devm_input_allocate_device(dev);
	if (!input)
		return -ENOMEM;
	kbd->input = input;
	input->name = "nand2linux PS/2 keyboard (receive-only)";
	input->phys = "n2l_ps2/input0";
	input->id.bustype = BUS_HOST;
	input->open = n2l_ps2_kbd_open;
	input->close = n2l_ps2_kbd_close;
	input_set_drvdata(input, kbd);
	input_set_capability(input, EV_MSC, MSC_SCAN);
	__set_bit(EV_KEY, input->evbit);
	/* No software EV_REP: hardware typematic makes are explicit value2. */
	for (i = 0; i < ARRAY_SIZE(n2l_ps2_set2_plain); i++) {
		if (n2l_ps2_set2_plain[i])
			__set_bit(n2l_ps2_set2_plain[i], input->keybit);
		if (n2l_ps2_set2_extended[i])
			__set_bit(n2l_ps2_set2_extended[i], input->keybit);
	}
	__set_bit(KEY_F7, input->keybit);
	__clear_bit(KEY_RESERVED, input->keybit);

	/* quiescent until the input core opens the device */
	writel(0, kbd->base + N2L_PS2_CONTROL);
	ret = devm_request_irq(dev, kbd->irq, n2l_ps2_kbd_isr, 0, dev_name(dev), kbd);
	if (ret)
		return dev_err_probe(dev, ret, "cannot request PS/2 irq %d\n", kbd->irq);
	ret = input_register_device(input);
	if (ret)
		return dev_err_probe(dev, ret, "cannot register input device\n");
	platform_set_drvdata(pdev, kbd);
	dev_info(dev, "receive-only scan code Set 2 keyboard at %pR, irq %d\n",
		 platform_get_resource(pdev, IORESOURCE_MEM, 0), kbd->irq);
	return 0;
}

static void n2l_ps2_kbd_remove(struct platform_device *pdev)
{
	struct n2l_ps2_kbd *kbd = platform_get_drvdata(pdev);

	writel(0, kbd->base + N2L_PS2_CONTROL);
	if (kbd->tagged_bytes || kbd->unknown_codes || kbd->overflows)
		dev_info(kbd->dev, "dropped: %lu tagged bytes, %lu unknown codes, %lu overflows\n",
			 kbd->tagged_bytes, kbd->unknown_codes, kbd->overflows);
}

static const struct of_device_id n2l_ps2_kbd_of_match[] = {
	{ .compatible = "nand2linux,ps2-rx" },
	{ }
};
MODULE_DEVICE_TABLE(of, n2l_ps2_kbd_of_match);

static struct platform_driver n2l_ps2_kbd_driver = {
	.probe = n2l_ps2_kbd_probe,
	.remove = n2l_ps2_kbd_remove,
	.driver = {
		.name = "n2l_ps2_kbd",
		.of_match_table = n2l_ps2_kbd_of_match,
	},
};
module_platform_driver(n2l_ps2_kbd_driver);

MODULE_DESCRIPTION("nand2linux receive-only PS/2 keyboard");
MODULE_LICENSE("GPL");
