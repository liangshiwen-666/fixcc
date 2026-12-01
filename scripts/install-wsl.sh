#!/bin/sh
# One-shot installer for fixcc inside WSL.
set -e

PROJECT="/mnt/c/Users/梁世文/Documents/deepseek-harness/default-workspace/GCC-update"
BINDIR="$HOME/.local/bin"

echo "== project =="
ls -1 "$PROJECT" | head -5

echo "== create launcher =="
mkdir -p "$BINDIR"
cat > "$BINDIR/fixcc" <<EOF
#!/bin/sh
# fixcc launcher (auto-generated)
PROJECT="$PROJECT"
PYTHONPATH="\$PROJECT/src\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m fixcc "\$@"
EOF
chmod +x "$BINDIR/fixcc"

echo "== add ~/.local/bin to PATH in ~/.bashrc =="
if ! grep -q '.local/bin' "$HOME/.bashrc" 2>/dev/null; then
  cat >> "$HOME/.bashrc" <<'EOF'

# fixcc: local binaries
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH" ;;
esac
EOF
  echo "appended"
else
  echo "already present"
fi

echo "== verify =="
export PATH="$HOME/.local/bin:$PATH"
fixcc --version
echo "OK"