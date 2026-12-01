# Source this to use a pip-installed zig (no system install).
#   . scripts/zig-env.sh
# In WSL, point ZIGDIR at the Windows package (WSL can run zig.exe):
#   ZIGDIR=/mnt/c/Users/<you>/AppData/Local/Programs/Python/Python313/Lib/site-packages/ziglang \
#     . scripts/zig-env.sh
ZIGDIR="${ZIGDIR:-$(python3 -c 'import ziglang,os;print(os.path.dirname(ziglang.__file__))' 2>/dev/null)}"
if [ -n "$ZIGDIR" ]; then
  export PATH="$ZIGDIR:$PATH"
fi
