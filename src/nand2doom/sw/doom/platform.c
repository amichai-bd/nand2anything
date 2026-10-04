/* nand2doom platform adapter for GPL-2.0-or-later doomgeneric. */
#include <stdint.h>
#include <stddef.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>

#include "doomgeneric.h"
#include "doomkeys.h"
#include "clock.h"
#include "capture.h"
#include "keymap.h"

enum {
    FRAMEBUFFER_ADDRESS = 0x10000000u,
    PALETTE_ADDRESS = 0x10010000u,
    SYSTEM_COMPLETION_ADDRESS = 0x20000004u,
    VIDEO_COMMIT_ADDRESS = 0x20001000u,
    PS2_DATA_ADDRESS = 0x20002000u,
    PS2_STATUS_ADDRESS = 0x20002004u,
    DOOM_BOOT_MARKER = 0xd00d3701u,
    DOOM_FRAME_MARKER = 0xd00d3702u,
    DOOM_SCENE_MARKER = 0xd00d3703u,
    DOOM_RUNTIME_FAILURE = 0xd00d37eeu,
};

static volatile uint32_t *const framebuffer =
    (volatile uint32_t *)FRAMEBUFFER_ADDRESS;
static volatile uint32_t *const palette = (volatile uint32_t *)PALETTE_ADDRESS;
static volatile uint32_t *const completion =
    (volatile uint32_t *)SYSTEM_COMPLETION_ADDRESS;
static volatile uint32_t *const video_commit =
    (volatile uint32_t *)VIDEO_COMMIT_ADDRESS;
static volatile uint32_t *const ps2_data =
    (volatile uint32_t *)PS2_DATA_ADDRESS;
static volatile uint32_t *const ps2_status =
    (volatile uint32_t *)PS2_STATUS_ADDRESS;

static uint32_t pending_palette[256];
static int palette_dirty;
static uint32_t player_angle;
static int player_state_valid;

void DG_Init(void) {
    N2D_ClockInit();
    N2D_CaptureInit();
    *completion = DOOM_BOOT_MARKER;
}

#ifdef N2D_DETERMINISTIC_TIME
/* Deterministic-time verification build: make every VGA raster that follows a
   frame or scene marker show exactly that frame, independent of CPU speed.
   The video status word holds the active palette bank (bit 0), a pending
   commit (bit 1) and the frame-start sequence (bits 31:2). Both waits run with
   game time paused; their timeouts use real time and only bound a hang. */
static uint32_t video_reference;
static int video_reference_valid;

static void video_wait(int (*done)(uint32_t video)) {
    N2D_ClockPause();
    uint32_t start = N2D_ClockRealMs();
    while (!done(N2D_CaptureVideo()) &&
           (uint32_t)(N2D_ClockRealMs() - start) < 100u) {
    }
    N2D_ClockResume();
}

static int commit_applied(uint32_t video) { return (video & 2u) == 0u; }

static int raster_shown(uint32_t video) {
    return (((video >> 2) - (video_reference >> 2)) & 0x3fffffffu) >= 2u;
}

/* Called at the end of each frame and scene seam: the raster that starts
   next must complete before the framebuffer is written again. */
static void video_mark(void) {
    video_reference = N2D_CaptureVideo();
    video_reference_valid = 1;
}
#endif

void DG_DrawFrame(void) {
    const uint32_t *source = (const uint32_t *)(const void *)DG_ScreenBuffer;
#ifdef N2D_DETERMINISTIC_TIME
    /* Two frame starts after the last marker: one whole raster showed it. */
    if (video_reference_valid) video_wait(raster_shown);
#endif
    for (size_t word = 0; word < (320u * 200u) / 4u; ++word) {
        framebuffer[word] = source[word];
    }
    if (palette_dirty) {
        if (N2D_CaptureUpload(pending_palette)) palette_dirty = 0;
    }
#ifdef N2D_DETERMINISTIC_TIME
    /* A commit issued in vertical blank applies only at the next one; wait
       so the next raster always uses this frame's palette. */
    video_wait(commit_applied);
#endif
    N2D_CaptureFrame();
    *completion = DOOM_FRAME_MARKER;
#ifdef N2D_DETERMINISTIC_TIME
    video_mark();
#endif
}

void N2D_SetPalette(const uint32_t *colors) {
    for (unsigned int index = 0; index < 256u; ++index) {
        uint32_t blue = (colors[index] >> 4) & 0xfu;
        uint32_t green = (colors[index] >> 12) & 0xfu;
        uint32_t red = (colors[index] >> 20) & 0xfu;
        pending_palette[index] = (red << 8) | (green << 4) | blue;
    }
    palette_dirty = 1;
}

void N2D_RecordSceneReady(int gameplay) {
    *completion = DOOM_SCENE_MARKER;
#ifdef N2D_DETERMINISTIC_TIME
    video_mark();
#endif
    N2D_CaptureScene(gameplay);
}

uint32_t N2D_CaptureVideo(void) {
    return *(volatile uint32_t *)0x20001004u;
}
void N2D_CaptureColor(uint32_t index, uint32_t value) { palette[index] = value; }
void N2D_CaptureCommit(void) { *video_commit = 1; }
uint32_t N2D_CaptureTime(void) { return DG_GetTicksMs(); }

int DG_GetKey(int *pressed, unsigned char *key) {
    uint32_t event = 0;
    if ((*ps2_status & 1u) != 0u) {
        event = *ps2_data;
    }
    if (event == 0u) return 0;
    *key = n2d_doom_key(event);
    if (*key == 0u) return 0;
    *pressed = ((event >> 8) & 1u) == 0u;
    *completion = 0xd00d3800u | ((uint32_t)(*pressed) << 8) | *key;
    return 1;
}

void DG_SetWindowTitle(const char *title) { (void)title; }

void N2D_RecordTiccmd(int angleturn, int forwardmove, int sidemove,
                      unsigned int buttons) {
    uint32_t activity = (angleturn != 0) | ((forwardmove != 0) << 1)
        | ((sidemove != 0) << 2) | ((buttons != 0u) << 3);
    if (activity != 0u) *completion = 0xd00d4000u | activity;
}

void N2D_RecordPlayerState(unsigned int angle, int x, int y) {
    (void)x;
    (void)y;
    if (player_state_valid && angle != player_angle) {
        *completion = 0xd00d5000u | ((angle >> 20) & 0xfffu);
    }
    player_angle = angle;
    player_state_valid = 1;
}

int main(void) {
    unsigned char *probe = malloc(16u);
    if (probe == NULL) {
        *completion = DOOM_RUNTIME_FAILURE;
        for (;;) { __asm__ volatile("nop"); }
    }
    for (unsigned int index = 0; index < 16u; ++index) probe[index] = 0xa5u;
    errno = 0;
    int descriptor = open("n2d-expected-missing", O_RDONLY);
    int runtime_ok = descriptor == -1 && errno == ENOENT;
    for (unsigned int index = 0; index < 16u; ++index) {
        if (probe[index] != 0xa5u) runtime_ok = 0;
    }
    free(probe);
    if (!runtime_ok) {
        *completion = DOOM_RUNTIME_FAILURE;
        for (;;) { __asm__ volatile("nop"); }
    }
    char *argv[] = {
        "doomgeneric", "-iwad", "freedoom1.wad", "-warp", "1", "1",
        "-skill", "1", "-nosound", "-nomusic", "-nomouse", 0
    };
    doomgeneric_Create(11, argv);
    for (;;) doomgeneric_Tick();
}
