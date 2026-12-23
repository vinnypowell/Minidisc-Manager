# Renders every deck and packs it into decks/. Usage: bash render_all.sh <work folder> <deck>...
cd "$(dirname "$0")"
S="$1"; shift
BLENDER="${BLENDER:-blender}"
for f in "$@"; do
  "$BLENDER" -b --factory-startup --python-exit-code 1 -P $f.py -- "$S/$f-out" > "$S/$f.log" 2>&1 || { echo "$f render FAILED"; grep -A12 Traceback "$S/$f.log"; continue; }
  python pack.py "$S/$f-out" "../decks/$f" || echo "$f pack FAILED"
done
echo FINISHED
