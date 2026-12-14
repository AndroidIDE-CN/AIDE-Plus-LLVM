#include <stdio.h>

static int calculate(int value) {
    int result = value * 7 + 3;
    return result ^ 5;
}

int main(void) {
    puts("AIDE LLVM smoke passed");
    return calculate(2) == 20 ? 0 : 1;
}
