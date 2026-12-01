#!/bin/bash
# Final language matrix check for fixcc.
export PATH="$HOME/clang-root/usr/bin:$PATH"
export LD_LIBRARY_PATH="$HOME/clang-root/usr/lib/llvm-21/lib:$HOME/clang-root/usr/lib/x86_64-linux-gnu"
FIXCC="$HOME/.local/bin/fixcc"
cd /tmp/lang || exit 1

echo "=== gcc C ==="
"$FIXCC" --dry-run --no-color b.c 2>&1 | tail -2
echo "=== g++ C++ ==="
"$FIXCC" --dry-run --no-color c.cpp 2>&1 | tail -2
echo "=== clang C ==="
"$FIXCC" --dry-run --no-color --compiler clang b.c 2>&1 | tail -2
echo "=== clang++ C++ namespace ==="
"$FIXCC" --dry-run --no-color --compiler clang++ e.cpp 2>&1 | tail -2
echo "=== clang missing semicolon ==="
"$FIXCC" --dry-run --no-color --compiler clang semi.c 2>&1 | tail -2
echo "=== version ==="
"$FIXCC" --version 2>&1 | head -6