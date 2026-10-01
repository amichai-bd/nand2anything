/* Frozen repository-owned geometry oracle, copied without arithmetic changes
 * from src/nand2linux/sw/demos/donut.c at
 * 99b0262c1a96c344cb6871e7c1603c12146f4b88. Verification-only baseline;
 * not linked into product software. Sampling is reduced only by the Python
 * benchmark builder; production geometry and density are unchanged. */
#define Q 12
#define ONE (1 << Q)
#define STEPS 256                      /* angle units per turn */

static const int SIN_QUARTER[65] = {
    0, 101, 201, 301, 401, 501, 601, 700, 799, 897, 995, 1092, 1189, 1285, 1380, 1474,
    1567, 1660, 1751, 1842, 1931, 2019, 2106, 2191, 2276, 2359, 2440, 2520, 2598, 2675, 2751, 2824,
    2896, 2967, 3035, 3102, 3166, 3229, 3290, 3349, 3406, 3461, 3513, 3564, 3612, 3659, 3703, 3745,
    3784, 3822, 3857, 3889, 3920, 3948, 3973, 3996, 4017, 4036, 4052, 4065, 4076, 4085, 4091, 4095, 4096};

static int fsin(int angle)
{
    angle &= STEPS - 1;
    if (angle < 64) return SIN_QUARTER[angle];
    if (angle < 128) return SIN_QUARTER[128 - angle];
    if (angle < 192) return -SIN_QUARTER[angle - 128];
    return -SIN_QUARTER[256 - angle];
}

static int fcos(int angle) { return fsin(angle + 64); }

static int fmul(int a, int b) { return (int)(((long long)a * b) >> Q); }

/* Geometry in Q12 (ONE = 1.0): a tube of radius 0.9 around a ring of radius
 * 2.4, viewed from distance 6.5, projected with 26 columns per unit and half
 * that many rows (2:1 cell aspect); light L = (1, 2, -2)/3 (unit length).
 * Fixed-point bounds: |ring_x| <= 3.3 (13517), depth >= 6.5 - 3.3 = 3.2
 * (13107), so inv_depth = ONE^2/depth <= 1280; SCALE_COLS * inv_depth >> Q
 * <= 26 * 1280 = 33280 and its product with |x2| <= 13517 stays below 4.5e8,
 * within the 64-bit intermediate and far inside int after the final shift;
 * every rotated coordinate is a sum of two Q12 products of magnitude <= 3.3,
 * and every normal component lies in [-1, 1]. */
static void render(char cells[DEMO_ROWS][DEMO_COLS], int spin_x, int spin_z)
{
    static int inv_depth_buf[DEMO_ROWS][DEMO_COLS];
    static const char SHADE[] = " .'`^,:;~-+=<>xX*%#&@";   /* 21 levels, dark to bright */
    enum { LEVELS = sizeof(SHADE) - 1 };
    const int TUBE_R = (ONE * 9) / 10, RING_R = (ONE * 24) / 10, VIEW_DIST = (ONE * 65) / 10;
    const int SCALE_COLS = 26 * ONE, SCALE_ROWS = 13 * ONE;
    const int sx = fsin(spin_x), cx = fcos(spin_x), sz = fsin(spin_z), cz = fcos(spin_z);

    memset(cells, ' ', sizeof(char) * DEMO_ROWS * DEMO_COLS);
    memset(inv_depth_buf, 0, sizeof(inv_depth_buf));
    for (int u = 0; u < STEPS; u += 2) {                        /* around the tube */
        const int cu = fcos(u), su = fsin(u);
        const int ring_x = RING_R + fmul(TUBE_R, cu), ring_y = fmul(TUBE_R, su);
        for (int v = 0; v < STEPS; v++) {                       /* around the ring */
            const int cv = fcos(v), sv = fsin(v);
            /* sweep the tube circle around the y axis by v, then spin about x and z */
            const int x0 = fmul(ring_x, cv), z0 = fmul(ring_x, sv), y0 = ring_y;
            const int y1 = fmul(y0, cx) - fmul(z0, sx);
            const int z1 = fmul(y0, sx) + fmul(z0, cx);
            const int x2 = fmul(x0, cz) - fmul(y1, sz);
            const int y2 = fmul(x0, sz) + fmul(y1, cz);
            const int depth = VIEW_DIST + z1;
            if (depth <= 0) continue;
            const int inv_depth = (int)(((long long)ONE << Q) / depth);   /* 1/depth in Q12 */
            const int col = DEMO_COLS / 2 + (int)(((long long)SCALE_COLS * inv_depth >> Q) * x2 >> (2 * Q));
            const int row = DEMO_ROWS / 2 - (int)(((long long)SCALE_ROWS * inv_depth >> Q) * y2 >> (2 * Q));
            if (col < 0 || col >= DEMO_COLS || row < 0 || row >= DEMO_ROWS) continue;
            /* the surface normal is the tube circle direction (cu, su, 0) under the same rotations */
            const int nx0 = fmul(cu, cv), nz0 = fmul(cu, sv), ny0 = su;
            const int ny1 = fmul(ny0, cx) - fmul(nz0, sx);
            const int nz1 = fmul(ny0, sx) + fmul(nz0, cx);
            const int nx2 = fmul(nx0, cz) - fmul(ny1, sz);
            const int ny2 = fmul(nx0, sz) + fmul(ny1, cz);
            /* luminance = N . L with L = (1, 2, -2)/3, in [-1, 1] */
            const int lum = (nx2 + 2 * ny2 - 2 * nz1) / 3;
            if (inv_depth > inv_depth_buf[row][col]) {
                inv_depth_buf[row][col] = inv_depth;
                int level = ((lum + ONE) * (LEVELS - 1) + ONE) / (2 * ONE);   /* [-1, 1] -> 0..LEVELS-1 */
                if (level < 0) level = 0;
                if (level >= LEVELS) level = LEVELS - 1;
                cells[row][col] = SHADE[level];
            }
        }
    }
}
