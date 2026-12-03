#!/bin/bash
# Full feature verification for fixcc (run inside WSL).
export PATH="$HOME/clang-root/usr/bin:$PATH"
export LD_LIBRARY_PATH="$HOME/clang-root/usr/lib/llvm-21/lib:$HOME/clang-root/usr/lib/x86_64-linux-gnu"
ZIGDIR="/mnt/c/Users/梁世文/AppData/Local/Programs/Python/Python313/Lib/site-packages/ziglang"
[ -d "$ZIGDIR" ] && export PATH="$ZIGDIR:$PATH"
FIXCC="$HOME/.local/bin/fixcc"
W=$(mktemp -d)
cd "$W" || exit 1
pass=0; fail=0
ok()   { echo "  PASS  $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL  $1"; fail=$((fail+1)); }
check(){ if [ "$1" = 0 ]; then ok "$2"; else bad "$2"; fi; }
# fixcc returns 1 when it wrote fixes, which is a success for a build.
check01(){ if [ "$1" = 0 ] || [ "$1" = 1 ]; then ok "$2"; else bad "$2"; fi; }

cat > a.c <<'EOF'
#include <stdio.h>
int finish2(int n){return n;}
int main(void){
int name = 0;
ame += 1;
nxxx += 2;
printf("%d",name);
return 0;
}
EOF
printf 'int mian(void){return 0;}\n' > m.c
printf 'int main(void){int name=0;ame+=1;return name;}\n' > c.cpp
printf 'int main(void){int name=0;ame+=1;return name;}\n' > o.m
printf 'int main(void){int name=0;ame+=1;return name;}\n' > o.mm
printf 'int main(void){\nint name = 0;\name += 1;\nreturn name;\n}\n' > z.c

echo "== basic =="
"$FIXCC" --version >/dev/null 2>&1; check $? "--version"
"$FIXCC" doctor    >/dev/null 2>&1; check $? "doctor"
"$FIXCC" --list-fixits a.c >/dev/null 2>&1; check $? "--list-fixits"
"$FIXCC" --list-fixits --jobs 3 a.c m.c >/dev/null 2>&1; check $? "--list-fixits --jobs 3"
"$FIXCC" --json a.c >/dev/null 2>&1; check $? "--json"
"$FIXCC" --dry-run --diff a.c >/dev/null 2>&1; check $? "--dry-run --diff"
"$FIXCC" --only=all --dry-run a.c >/dev/null 2>&1; check $? "--only=all"
"$FIXCC" --max-distance 3 --dry-run a.c >/dev/null 2>&1; check $? "--max-distance 3"
"$FIXCC" --no a.c >/dev/null 2>&1; check $? "--no"

echo "== build =="
"$FIXCC" --yes --no-backup -o a a.c >/dev/null 2>&1; check01 $? "fixcc -o a a.c"
[ -x ./a ]; check $? "binary produced"
"$FIXCC" --yes --no-backup -o cp c.cpp >/dev/null 2>&1; check01 $? "fixcc -o cp c.cpp (C++)"
"$FIXCC" --yes --no-backup -o mm m.c >/dev/null 2>&1; check01 $? "fixcc -o mm m.c (link typo)"
"$FIXCC" --yes --no-backup --compiler clang -o cl o.m >/dev/null 2>&1; check01 $? "clang .m"
"$FIXCC" --yes --no-backup --compiler clang++ -o clp o.mm >/dev/null 2>&1; check01 $? "clang++ .mm"
"$FIXCC" --yes --no-backup --compiler zig.exe -o zz z.c >/dev/null 2>&1; check01 $? "zig cc"

echo "== config =="
printf '[fixcc]\nonly = "all"\n' > fixcc.toml
"$FIXCC" --dry-run a.c >/dev/null 2>&1; check $? "config file read"
printf '[fixcc]\nmax_distace = 5\n' > bad.toml
"$FIXCC" --config bad.toml --dry-run a.c 2>&1 | grep -q "unknown key"; check $? "config validation"

echo "== response file =="
printf -- "-o\nrf\nm.c\n" > args.txt
"$FIXCC" --yes --no-backup @args.txt >/dev/null 2>&1; check $? "@response file"

echo "== agent plan =="
"$FIXCC" --json -o pl m.c > plan.json 2>/dev/null
"$FIXCC" --apply-plan plan.json --yes --no-backup >/dev/null 2>&1; check $? "--apply-plan"

echo
echo "passed=$pass failed=$fail"
rm -rf "$W"
[ "$fail" = 0 ]