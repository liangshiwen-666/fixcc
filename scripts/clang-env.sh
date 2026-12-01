# Source this to use the locally extracted clang (no sudo, no system install).
#   . scripts/clang-env.sh
export PATH="$HOME/clang-root/usr/bin:$PATH"
export LD_LIBRARY_PATH="$HOME/clang-root/usr/lib/llvm-21/lib:$HOME/clang-root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
