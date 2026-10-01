// SPDX-License-Identifier: GPL-2.0-only
/*
 * nand2linux VGA text console (issue #74): a VT console driver (struct consw)
 * for the n2l_vga device window of the nand2linux SoC, an 80x30 character
 * display with a writable 8x16 font RAM and hardware glyph scan-out.
 *
 * Contract: wiki/src/sw/linux-text-console.md (this driver) and
 * wiki/src/rtl/MAS/MAS_vga.md "nand2linux Platform Integration" (the RTL).
 * Device tree: compatible "nand2linux,vga-text", one reg window of 16 KiB:
 *   +0x0000 control registers (ctrl, color, status, geometry)
 *   +0x1000 character RAM, one glyph index per cell, row-major
 *   +0x2000 font RAM, 256 glyphs x 16 rows, bit 0 the leftmost pixel
 * The VT layer owns the terminal emulation, scrolling policy, and the
 * keyboard; this driver mirrors the visible console onto the character RAM,
 * uploads the kernel's VGA 8x16 font at probe, and offers a software cursor.
 * There are no per-cell attributes: one foreground/background pair.
 */

#include <linux/bitrev.h>
#include <linux/console.h>
#include <linux/font.h>
#include <linux/init.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/vt_buffer.h>
#include <linux/vt_kern.h>

#define N2L_VGA_CTRL		0x0000
#define N2L_VGA_COLOR		0x0004
#define N2L_VGA_STATUS		0x0008
#define N2L_VGA_GEOMETRY	0x000c
#define N2L_VGA_TEXT		0x1000
#define N2L_VGA_FONT		0x2000
#define N2L_VGA_RAM_BYTES	0x1000

#define N2L_VGA_CTRL_ENABLE	BIT(0)
/* IRGB foreground 7 (gray) on background 0 (black): the classic text mode */
#define N2L_VGA_COLOR_DEFAULT	0x70

#define N2L_VGA_GLYPH_WIDTH	8
#define N2L_VGA_GLYPH_HEIGHT	16
#define N2L_VGA_GLYPHS		256
#define N2L_VGA_ERASE		0x20
/* CP437 full block, the software cursor over an empty cell */
#define N2L_VGA_CURSOR_GLYPH	0xdb

static void __iomem *n2l_vga_base;
static unsigned int n2l_vga_cols;
static unsigned int n2l_vga_rows;
static struct vc_data *n2l_vga_display_fg;

/* The software cursor: the cell it covers and the glyph it replaced */
static bool n2l_vga_cursor_drawn;
static unsigned int n2l_vga_cursor_x;
static unsigned int n2l_vga_cursor_y;
static u8 n2l_vga_cursor_saved;

static inline void __iomem *n2l_vga_cell(unsigned int x, unsigned int y)
{
	return n2l_vga_base + N2L_VGA_TEXT + y * n2l_vga_cols + x;
}

static void n2l_vga_undraw_cursor(void)
{
	if (!n2l_vga_cursor_drawn)
		return;
	writeb(n2l_vga_cursor_saved, n2l_vga_cell(n2l_vga_cursor_x, n2l_vga_cursor_y));
	n2l_vga_cursor_drawn = false;
}

/* Fill `count` cells starting at (x, y), row-major across row ends */
static void n2l_vga_fill(unsigned int x, unsigned int y, unsigned int count, u8 glyph)
{
	void __iomem *cell = n2l_vga_cell(x, y);
	void __iomem *end = n2l_vga_base + N2L_VGA_TEXT + N2L_VGA_RAM_BYTES;

	while (count-- && cell < end)
		writeb(glyph, cell++);
}

/* The kernel's VGA 8x16 font, rows bit-reversed (the font RAM has bit 0 on
 * the left, the kernel fonts have the MSB on the left) */
static int n2l_vga_load_font(struct device *dev, void __iomem *base)
{
	const struct font_desc *font = find_font("VGA8x16");
	const u8 *rows;
	unsigned int glyph, row;

	if (!font || font->width != N2L_VGA_GLYPH_WIDTH ||
	    font->height != N2L_VGA_GLYPH_HEIGHT || font->charcount < N2L_VGA_GLYPHS) {
		dev_err(dev, "VGA8x16 font not available (CONFIG_FONT_8x16)\n");
		return -ENOENT;
	}
	rows = font->data;
	for (glyph = 0; glyph < N2L_VGA_GLYPHS; glyph++) {
		for (row = 0; row < N2L_VGA_GLYPH_HEIGHT; row += 4) {
			const u8 *r = rows + glyph * N2L_VGA_GLYPH_HEIGHT + row;
			u32 word = bitrev8(r[0]) | bitrev8(r[1]) << 8 |
				   bitrev8(r[2]) << 16 | bitrev8(r[3]) << 24;

			writel(word, base + N2L_VGA_FONT + glyph * N2L_VGA_GLYPH_HEIGHT + row);
		}
	}
	return 0;
}

static const char *n2l_vga_con_startup(void)
{
	return n2l_vga_base ? "n2l-vga" : NULL;
}

static void n2l_vga_con_init(struct vc_data *vc, bool init)
{
	vc->vc_can_do_color = false;
	vc->vc_display_fg = &n2l_vga_display_fg;
	if (init) {
		vc->vc_cols = n2l_vga_cols;
		vc->vc_rows = n2l_vga_rows;
	} else {
		vc_resize(vc, n2l_vga_cols, n2l_vga_rows);
	}
	if (!n2l_vga_display_fg)
		n2l_vga_display_fg = vc;
}

static void n2l_vga_con_deinit(struct vc_data *vc)
{
	if (n2l_vga_display_fg == vc)
		n2l_vga_display_fg = NULL;
}

static void n2l_vga_con_clear(struct vc_data *vc, unsigned int y, unsigned int x,
			      unsigned int count)
{
	n2l_vga_undraw_cursor();
	n2l_vga_fill(x, y, count, vc->vc_video_erase_char & 0xff);
}

static void n2l_vga_con_putc(struct vc_data *vc, u16 ca, unsigned int y, unsigned int x)
{
	if (n2l_vga_cursor_drawn && x == n2l_vga_cursor_x && y == n2l_vga_cursor_y)
		n2l_vga_cursor_drawn = false;
	writeb(ca & 0xff, n2l_vga_cell(x, y));
}

static void n2l_vga_con_putcs(struct vc_data *vc, const u16 *s, unsigned int count,
			      unsigned int y, unsigned int x)
{
	void __iomem *cell = n2l_vga_cell(x, y);

	if (n2l_vga_cursor_drawn && y == n2l_vga_cursor_y &&
	    n2l_vga_cursor_x >= x && n2l_vga_cursor_x < x + count)
		n2l_vga_cursor_drawn = false;
	while (count--)
		writeb(scr_readw(s++) & 0xff, cell++);
}

/* No hardware cursor: an empty cell under the cursor shows a full block */
static void n2l_vga_con_cursor(struct vc_data *vc, bool enable)
{
	n2l_vga_undraw_cursor();
	if (!enable || vc->state.x >= n2l_vga_cols || vc->state.y >= n2l_vga_rows)
		return;
	n2l_vga_cursor_x = vc->state.x;
	n2l_vga_cursor_y = vc->state.y;
	n2l_vga_cursor_saved = readb(n2l_vga_cell(n2l_vga_cursor_x, n2l_vga_cursor_y));
	if (n2l_vga_cursor_saved != N2L_VGA_ERASE && n2l_vga_cursor_saved != 0)
		return;
	writeb(N2L_VGA_CURSOR_GLYPH, n2l_vga_cell(n2l_vga_cursor_x, n2l_vga_cursor_y));
	n2l_vga_cursor_drawn = true;
}

/* Move rows [t, b) in the character RAM by whole 32-bit words (80 columns
 * are 20 words); the VT layer scrolls its own buffer after this returns */
static bool n2l_vga_con_scroll(struct vc_data *vc, unsigned int t, unsigned int b,
			       enum con_scroll dir, unsigned int lines)
{
	unsigned int words_per_row = n2l_vga_cols / 4;
	u8 erase = vc->vc_video_erase_char & 0xff;
	unsigned int rows, w;

	if (!lines || t >= b || b > n2l_vga_rows)
		return false;
	if (lines > b - t)
		lines = b - t;
	n2l_vga_undraw_cursor();
	rows = b - t - lines;
	if (dir == SM_UP) {
		void __iomem *dst = n2l_vga_cell(0, t);
		void __iomem *src = n2l_vga_cell(0, t + lines);

		for (w = 0; w < rows * words_per_row; w++, dst += 4, src += 4)
			writel(readl(src), dst);
		n2l_vga_fill(0, b - lines, lines * n2l_vga_cols, erase);
	} else {
		void __iomem *dst = n2l_vga_cell(0, b) - 4;
		void __iomem *src = n2l_vga_cell(0, b - lines) - 4;

		for (w = 0; w < rows * words_per_row; w++, dst -= 4, src -= 4)
			writel(readl(src), dst);
		n2l_vga_fill(0, t, lines * n2l_vga_cols, erase);
	}
	return false;
}

static bool n2l_vga_con_switch(struct vc_data *vc)
{
	n2l_vga_cursor_drawn = false;
	return true;	/* redraw the new foreground console onto the display */
}

static bool n2l_vga_con_blank(struct vc_data *vc, enum vesa_blank_mode blank, bool mode_switch)
{
	writel(blank ? 0 : N2L_VGA_CTRL_ENABLE, n2l_vga_base + N2L_VGA_CTRL);
	return false;	/* the hardware blanks; nothing to redraw */
}

static const struct consw n2l_vga_con = {
	.owner		= THIS_MODULE,
	.con_startup	= n2l_vga_con_startup,
	.con_init	= n2l_vga_con_init,
	.con_deinit	= n2l_vga_con_deinit,
	.con_clear	= n2l_vga_con_clear,
	.con_putc	= n2l_vga_con_putc,
	.con_putcs	= n2l_vga_con_putcs,
	.con_cursor	= n2l_vga_con_cursor,
	.con_scroll	= n2l_vga_con_scroll,
	.con_switch	= n2l_vga_con_switch,
	.con_blank	= n2l_vga_con_blank,
};

static int n2l_vga_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	void __iomem *base;
	u32 geometry;
	unsigned int cols, rows;
	int ret;

	if (n2l_vga_base)
		return -EBUSY;
	base = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(base))
		return PTR_ERR(base);

	geometry = readl(base + N2L_VGA_GEOMETRY);
	cols = geometry & 0xff;
	rows = (geometry >> 8) & 0xff;
	if (!cols || !rows || cols % 4 || cols * rows > N2L_VGA_RAM_BYTES ||
	    ((geometry >> 16) & 0xff) != N2L_VGA_GLYPH_WIDTH ||
	    (geometry >> 24) != N2L_VGA_GLYPH_HEIGHT) {
		dev_err(dev, "unexpected geometry word 0x%08x\n", geometry);
		return -ENODEV;
	}

	ret = n2l_vga_load_font(dev, base);
	if (ret)
		return ret;
	memset_io(base + N2L_VGA_TEXT, N2L_VGA_ERASE, N2L_VGA_RAM_BYTES);
	writel(N2L_VGA_COLOR_DEFAULT, base + N2L_VGA_COLOR);
	writel(N2L_VGA_CTRL_ENABLE, base + N2L_VGA_CTRL);

	n2l_vga_cols = cols;
	n2l_vga_rows = rows;
	n2l_vga_base = base;
	console_lock();
	ret = do_take_over_console(&n2l_vga_con, 0, MAX_NR_CONSOLES - 1, 1);
	console_unlock();
	if (ret) {
		n2l_vga_base = NULL;
		dev_err(dev, "cannot take over the console: %d\n", ret);
		return ret;
	}
	dev_info(dev, "%ux%u text console, %ux%u glyphs, status 0x%x\n",
		 cols, rows, N2L_VGA_GLYPH_WIDTH, N2L_VGA_GLYPH_HEIGHT,
		 readl(base + N2L_VGA_STATUS));
	return 0;
}

static const struct of_device_id n2l_vga_of_match[] = {
	{ .compatible = "nand2linux,vga-text" },
	{ }
};
MODULE_DEVICE_TABLE(of, n2l_vga_of_match);

static struct platform_driver n2l_vga_driver = {
	.probe = n2l_vga_probe,
	.driver = {
		.name = "n2l-vga-console",
		.of_match_table = n2l_vga_of_match,
		.suppress_bind_attrs = true,
	},
};
builtin_platform_driver(n2l_vga_driver);

MODULE_DESCRIPTION("nand2linux VGA text console");
MODULE_LICENSE("GPL");
