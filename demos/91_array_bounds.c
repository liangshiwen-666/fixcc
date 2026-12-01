/* 数组越界：需要真实代码生成（-c -O2），且文件里不能有 error
 * 用法：fixcc -Wall -O2 -c 91_array_bounds.c */
int main(void)
{
    int a[3] = {1, 2, 3};
    return a[5];
}
