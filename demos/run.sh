#!/usr/bin/env bash
# fixcc 覆盖测试 —— 预览模式（只看不改，用 --dry-run）
# 用法：./run.sh           预览全部
#       ./run.sh cover     只跑 cover.c
set -u
cd "$(dirname "$0")"

run() {
    local file="$1"; shift
    echo "=============================================================="
    echo "### $file  (flags: $*)"
    echo "=============================================================="
    fixcc --dry-run --diff --no-color "$@" "$file"
    echo
}

if [ "${1:-}" = "cover" ]; then
    run cover.c
    exit 0
fi

run cover.c
run cover.c -Wall -Wextra
run cover.c -Wall -Wextra -O2 -c
run 90_main_typo.c -o app90
run 91_array_bounds.c -Wall -O2 -c
run 92_link_math.c -o app92
