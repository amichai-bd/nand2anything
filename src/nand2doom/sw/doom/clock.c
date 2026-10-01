/* nand2doom firmware clock; GPL-2.0-or-later. */
#include "clock.h"

#ifdef N2D_CLOCK_TRACE
/* Test-only software timestamp source; product always reads the existing MMIO. */
extern uint32_t n2d_clock_read_tick(void);
#else
static uint32_t n2d_clock_read_tick(void) {
    return *(volatile uint32_t *)0x20000008u;
}
#endif

static n2d_clock clock_state;

void N2D_ClockInit(void) {
    n2d_clock_init(&clock_state, n2d_clock_read_tick());
}

uint32_t DG_GetTicksMs(void) {
    return n2d_clock_sample(&clock_state, n2d_clock_read_tick());
}

void DG_SleepMs(uint32_t milliseconds) {
    /* Keep cycle-based deadlines (no millisecond rounding). Bound each signed
       deadline interval below half the hardware counter period. */
    do {
        uint32_t chunk = milliseconds > 85899u ? 85899u : milliseconds;
        uint32_t tick = n2d_clock_read_tick();
        uint32_t deadline = tick + chunk * 25000u;
        n2d_clock_sample(&clock_state, tick);
        while ((int32_t)(tick - deadline) < 0) {
            tick = n2d_clock_read_tick();
            n2d_clock_sample(&clock_state, tick);
        }
        milliseconds -= chunk;
    } while (milliseconds != 0u);
}
