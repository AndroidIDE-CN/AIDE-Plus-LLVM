extern int puts(const char *);

static volatile unsigned input = 2;
static volatile unsigned addend = 3;

__attribute__((noinline)) static unsigned calculate(unsigned value) {
    unsigned result = value * 7;
    if (value & 1)
        result -= addend;
    else
        result += addend;
    return result ^ 5u;
}

int main(void) {
    puts("AIDE LLVM smoke passed");
    return calculate(input) == 20 && calculate(input + 1) == 23 ? 0 : 1;
}
