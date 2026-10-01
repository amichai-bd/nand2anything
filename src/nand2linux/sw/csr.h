/* Selected CSR access macros adapted with the owner's explicit permission.
 * Source: owner-authored Linux baseline; exact source path and whole-file
 * hash are recorded in PROVENANCE.md beside this file.
 * Revision: fb305a98086278c93b0d63788f27323d4dbf1bb9
 * See PROVENANCE.md. No third-party license grant is inferred.
 */
#ifndef N2L_CSR_H
#define N2L_CSR_H
#include <stdint.h>

#define n2l_csr_read(csr_number) \
    ({ uint32_t value; \
       __asm__ volatile ("csrr %0, " #csr_number : "=r" (value) :: "memory"); \
       value; })

/* Force the register encodings; immediate forms are written explicitly when
 * their exact five-bit source is part of a test or low-level routine. */
#define n2l_csr_write(csr_number, value) \
    __asm__ volatile ("csrw " #csr_number ", %0" :: "r" ((uint32_t)(value)) : "memory")

#define n2l_csr_set(csr_number, bits) \
    __asm__ volatile ("csrs " #csr_number ", %0" :: "r" ((uint32_t)(bits)) : "memory")

#define n2l_csr_clear(csr_number, bits) \
    __asm__ volatile ("csrc " #csr_number ", %0" :: "r" ((uint32_t)(bits)) : "memory")

/* Atomic read-and-write (CSRRW with a live destination). */
#define n2l_csr_swap(csr_number, value) \
    ({ uint32_t old; \
       __asm__ volatile ("csrrw %0, " #csr_number ", %1" \
                         : "=r" (old) : "r" ((uint32_t)(value)) : "memory"); \
       old; })

/* Atomic read-and-set / read-and-clear (CSRRS/CSRRC with a live destination);
 * the returned value is the CSR before the update. */
#define n2l_csr_read_set(csr_number, bits) \
    ({ uint32_t old; \
       __asm__ volatile ("csrrs %0, " #csr_number ", %1" \
                         : "=r" (old) : "r" ((uint32_t)(bits)) : "memory"); \
       old; })

#define n2l_csr_read_clear(csr_number, bits) \
    ({ uint32_t old; \
       __asm__ volatile ("csrrc %0, " #csr_number ", %1" \
                         : "=r" (old) : "r" ((uint32_t)(bits)) : "memory"); \
       old; })

#endif
