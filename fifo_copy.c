#define _GNU_SOURCE
#include <stdint.h>
#include <stddef.h>
#include <dlfcn.h>
#include <unistd.h>

static void *(*libc_memcpy)(void *, const void *, size_t);
static int announced;

__attribute__((constructor))
static void init(void)
{
    libc_memcpy = dlsym(RTLD_NEXT, "memcpy");
}

void *memcpy(void *dst, const void *src, size_t n)
{
    if (n == 16384 &&
        (((uintptr_t)dst | (uintptr_t)src) & 3) == 0)
    {
        if (!__atomic_exchange_n(&announced, 1,
                                 __ATOMIC_RELAXED))
        {
            static const char msg[] =
                "FIFO: ordered 32-bit copy active\n";

            write(2, msg, sizeof(msg) - 1);
        }

        volatile uint32_t *d = dst;
        const volatile uint32_t *s = src;

        for (size_t i = 0; i < n / 4; i++)
        {
            uint32_t value = s[i];

            __asm__ volatile("dmb sy" ::: "memory");

            d[i] = value;
        }

        return dst;
    }

    if (libc_memcpy)
        return libc_memcpy(dst, src, n);

    volatile unsigned char *d = dst;
    const volatile unsigned char *s = src;

    for (size_t i = 0; i < n; i++)
        d[i] = s[i];

    return dst;
}
