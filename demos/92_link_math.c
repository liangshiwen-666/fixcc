/* 链接类：头文件有了，但缺 -lm
 * 用法：fixcc -o app 92_link_math.c */
#include <math.h>

int main(void)
{
    double x = 2.0;
    return (int)sqrt(x);
}
