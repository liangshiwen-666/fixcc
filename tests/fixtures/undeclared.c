/* Fixture: undeclared identifier with a close spelling candidate.
 * Mirrors the real-world case: `finish` used but only `finish2` declared. */
#include <stdio.h>

int finish2(int n)
{
    return n * n;
}

int main(void)
{
    int start = 3;
    int end = start + 1;
    int r = finish(start + end);
    printf("%d\n", r);
    return 0;
}