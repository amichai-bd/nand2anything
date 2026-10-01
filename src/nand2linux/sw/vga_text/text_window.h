/* Shared actual character-memory acquisition; no font or write access. */
#ifndef N2L_TEXT_WINDOW_H
#define N2L_TEXT_WINDOW_H
#include <stdint.h>
#define TEXT_BASE 0x30001000UL
#define TEXT_WORDS 600
#define PAGE 4096UL
static inline void text_words(volatile uint32_t *window, uint32_t words[TEXT_WORDS])
{
    for (int i = 0; i < TEXT_WORDS; ++i) words[i] = window[i];
}
#endif
