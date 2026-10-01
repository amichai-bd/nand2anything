/* Drop-box example: the console's "Compile and send" builds this with the
 * qualified RV32 musl SDK (static, -std=c11 -Os -Wall -Wextra -Werror) and puts
 * the executable under /host on the FPGA Linux. Copy it out and run it there. */
#include <stdio.h>

int main(void)
{
    puts("hello from the drop box");
    return 0;
}
