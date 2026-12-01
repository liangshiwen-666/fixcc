/*
 * fixcc 覆盖测试 —— 一个文件里的多种常见错误
 *
 * 每个函数只放一种错误，避免错误互相级联。
 * 用法：
 *   fixcc cover.c                       # 基础集（未声明、成员名、缺分号…）
 *   fixcc -Wall -Wextra cover.c         # 再加 赋值当条件 / 缺 return / 格式不符
 *   fixcc -Wall -Wextra -O2 -c cover.c  # 再加 数组越界 / switch fallthrough
 *
 * 注意：链接类错误（main 拼错、缺 -lm）必须“编译通过”才会触发，
 *      所以单独放在 90_main_typo.c 和 91_link_math.c。
 */

#include <stdio.h>

struct point { int x; int y; };

/* 04 —— 类型名拼错：nmeint 以关键字 int 结尾 */
nmeint type_typo(void)
{
    return 0;
}

/* 02 —— 未声明函数：f 不存在，f2 存在 */
int f2(int n)
{
    return n + 1;
}

int call_typo(void)
{
    return f(1);
}

/* 03 —— 结构体成员名拼错：xx -> x */
int member_typo(void)
{
    struct point p = {1, 2};
    return p.xx + p.y;
}

/* 01 —— 未声明变量（距离 1）：ame -> name */
/* 16 —— 未声明变量（距离 3）：nxxx -> name，编译器会放弃 */
int var_typo(void)
{
    int name = 0;
    ame += 1;
    nxxx += 2;
    return name;
}

/* 09 —— 缺少分号 */
int semicolon_typo(void)
{
    int x = 1;
    return x;
}

/* 10 —— 赋值当条件（需要 -Wall） */
int assign_in_condition(void)
{
    int x = 0;
    if (x = 5) {
        x += 1;
    }
    return x;
}

/* 11 —— 数组越界（需要 -O2 真实编译） */
int array_out_of_bounds(void)
{
    int a[3] = {1, 2, 3};
    return a[5];
}

/* 12 —— switch 缺少 break（需要 -Wextra -O2 真实编译） */
int switch_fallthrough(void)
{
    int x = 1;
    switch (x) {
    case 1:
        x = 10;
    case 2:
        x = 20;
        break;
    }
    return x;
}

/* 13 —— 非 void 函数可能走到结尾（需要 -Wall） */
int missing_return(int n)
{
    if (n > 0) {
        return 1;
    }
}

/* 14 —— 格式说明符与实参类型不符（需要 -Wall） */
void format_mismatch(void)
{
    double x = 3.5;
    printf("%f\n", x);
}

/* 15 —— 未初始化就使用（需要 -Wall -O2） */
int use_uninitialized(void)
{
    int x;
    int y = x + 1;
    return y;
}

int main(void)
{
    /* 调用一遍，避免这些函数被优化掉（数组越界需要真实代码生成） */
    type_typo();
    call_typo();
    member_typo();
    var_typo();
    semicolon_typo();
    assign_in_condition();
    array_out_of_bounds();
    switch_fallthrough();
    missing_return(1);
    format_mismatch();
    use_uninitialized();
    return 0;
}