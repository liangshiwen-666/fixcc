# fixcc 覆盖测试

一个文件 `cover.c` 覆盖大部分常见错误，另外三个文件覆盖「必须编译通过才触发」的链接类错误。

## 快速开始

```bash
./run.sh              # 预览全部（--dry-run，不会改文件）
./run.sh cover        # 只看 cover.c
```

想真的改文件，把 `run.sh` 里的 `--dry-run` 去掉，或者直接：

```bash
fixcc cover.c                              # 交互，逐条 y/n/e
fixcc --yes --no-backup cover.c            # 全部接受
fixcc --only=all cover.c                   # 含机械修复
```

## cover.c —— 一个文件里的多种错误

| 行 | 错误 | 类别 | 需要的参数 |
|---|---|---|---|
| 19 | `nmeint` 未知类型 | unknown-type-name → 推断 `int` | 默认 |
| 32 | `f(1)` 未声明 | undeclared → `f2` | 默认 |
| 39 | `p.xx` 成员名 | member typo → `x` | 默认 |
| 47 | `ame` 未声明（距离 1） | undeclared → `name` | 默认 |
| 48 | `nxxx` 未声明（距离 3） | 推断 → `name`（编译器放弃） | 默认 |
| 56 | 缺分号 | missing-semicolon | 默认 |
| 63 | `if (x = 5)` | assignment-as-condition | `-Wall` |
| 82 | `switch` 缺 `break` | switch-fallthrough | `-Wall -Wextra` |
| 57 / 96 | 非 void 可能走到结尾 | missing-return | `-Wall` |
| 102 | `printf("%d", double)` | format-mismatch | `-Wall` |

默认（不带参数）能修 **5** 处：`nmeint→int`、`f→f2`、`p.xx→x`、`ame→name`、`nxxx→name`。

加 `-Wall -Wextra` 后，上面那些 warning 类也会显示**具体排查方向**（不自动改，只提示）。

## 三个专用文件

这三个错误**必须编译通过**才会出现，所以不能塞进 `cover.c`：

| 文件 | 触发 | 用法 |
|---|---|---|
| `90_main_typo.c` | 定义拼错 `mian`，链接失败 | `fixcc -o app 90_main_typo.c` |
| `91_array_bounds.c` | 数组越界 `a[5]`（`int[3]`） | `fixcc -Wall -O2 -c 91_array_bounds.c` |
| `92_link_math.c` | 用了 `sqrt` 但没 `-lm` | `fixcc -o app 92_link_math.c` |

## 为什么数组越界要单独一个文件

`cover.c` 里有 **error**，GCC 一旦发现错误就**不做代码生成**，而数组越界、switch fallthrough 这类检查发生在中端（优化阶段），没有代码生成就不会跑。

所以：

- `cover.c` 覆盖**前端**错误（词法/语法/语义）
- `91_array_bounds.c` 是**无错文件**，能走到代码生成，才触发数组越界

## 对照：没有错误的文件

```bash
printf 'int main(void){return 0;}\n' > ok.c
fixcc ok.c
# fixcc: no diagnostics - nothing to fix
```