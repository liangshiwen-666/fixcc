/* Fixture: several distinct "did you mean" shapes. */
#include <stdio.h>

struct point { int x; int y; };

int main(void)
{
    struct point p = {1, 2};
    int total = 0;
    int count = 5;

    total = p.xx + p.y;      /* member typo  -> did you mean 'x'? */
    total += cont;           /* variable typo -> did you mean 'count'? */
    total += printf("%d", total)

    return ttoal;            /* variable typo -> did you mean 'total'? */
}