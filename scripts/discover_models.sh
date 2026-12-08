#!/bin/bash
#
# discover_models.sh - read-only inventory of model assets and model bundles.
#
# Looks for Compute-ML / neural-engine artefacts that ship with macOS, for
# Apple Intelligence asset types (UnifiedAssetFramework) and for any model
# directory a third-party tool may have left behind. The output is metadata
# only: names, sizes, file counts and architecture-variant directory names.
#
# Usage:
#   discover_models.sh [OUT_FILE] [ROOT ...]
#
# Environment:
#   FULL_SCAN=1   also scan CoreSimulator runtime volumes (slow, ~10 GB)
#
# Output columns (tab separated):
#   kind  path  size_kib  file_count  arch_variants  mtime_iso
#
set -uo pipefail

OUT="${1:-results/inventory/models.tsv}"
shift || true

ROOTS=("$@")
if [ ${#ROOTS[@]} -eq 0 ]; then
  ROOTS=(/System/Library /System/Library/AssetsV2 /Library /private/var/MobileAsset /usr/local/share)
fi

mkdir -p "$(dirname "$OUT")" || exit 1
TMP="$(mktemp -t discover)"
TMP2="$(mktemp -t discover)"
trap 'rm -f "$TMP" "$TMP2"' EXIT

# Pruned subtrees: containers and caches that hold no model artefacts but are
# large (software update payloads, simulator runtimes).
PRUNE=(
  -path /System/Volumes -prune -o
  -path /Volumes -prune -o
  -path /System/Library/AssetsV2/com_apple_MobileAsset_MacSoftwareUpdate -prune -o
  -path /System/Library/AssetsV2/com_apple_MobileAsset_iOSSimulatorRuntime -prune -o
  -path "*/.Trash" -prune -o
)
if [ "${FULL_SCAN:-0}" != "1" ]; then
  PRUNE+=(
    -path "*/CoreSimulator/Volumes/*" -prune -o
    -path "*/iOSSimulatorRuntime/*" -prune -o
  )
fi

# Directory names and file names we care about.
DIR_NAMES=(
  "*.e5" "*.mlmodelc" "*.mlpackage" "*.specialization.bundle"
  "model.bundle" "H1[0-9].bundle" "H1[0-9][A-Z].bundle"
  "universal.bundle" "jit.bundle" "intel.bundle"
  "*MPSGraph*" "*nlrouter*" "*instruct_3b*" "*instruct_300m*"
  "*tool_retrieval*" "*detokenizer*" "*AppleEmbeddingModel*"
)
FILE_NAMES=(
  "*.e5" "*.hwx" "*MPSGraph*" "*nlrouter*" "*instruct_3b*"
  "*instruct_300m*" "*tool_retrieval*" "*detokenizer*"
)

# Emits "[-o] -type <t> -name <n> -print" for every name. An explicit -print is
# required in each -o branch, otherwise find only prints the last branch.
build_name_expr() {          # $1 = -type value, $2.. = names
  local type="$1"; shift
  local first=1
  for name in "$@"; do
    if [ $first -eq 1 ]; then
      printf -- '-type\0%s\0-name\0%s\0-print\0' "$type" "$name"
      first=0
    else
      printf -- '-o\0-type\0%s\0-name\0%s\0-print\0' "$type" "$name"
    fi
  done
}

EXPR=()
while IFS= read -r -d '' token; do EXPR+=("$token"); done < <(build_name_expr d "${DIR_NAMES[@]}")
EXPR+=( -o )
while IFS= read -r -d '' token; do EXPR+=("$token"); done < <(build_name_expr f "${FILE_NAMES[@]}")

echo "scanning: ${ROOTS[*]}" >&2

for root in "${ROOTS[@]}"; do
  [ -d "$root" ] || continue
  find "$root" -maxdepth 14 "${PRUNE[@]}" \( "${EXPR[@]}" \) 2>/dev/null >> "$TMP"
done

sort -u "$TMP" > "$TMP2" || true

printf 'kind\tpath\tsize_kib\tfile_count\tarch_variants\tmtime_iso\n' > "$OUT"
TOTAL=$(wc -l < "$TMP2" | tr -d ' ')
COUNT=0

while IFS= read -r path; do
  [ -e "$path" ] || continue
  COUNT=$((COUNT + 1))

  case "$path" in
    *.specialization.bundle)  kind="specialization-bundle" ;;
    *.mlmodelc)               kind="mlmodelc" ;;
    *.mlpackage)              kind="mlpackage" ;;
    model.bundle)             kind="model-bundle" ;;
    universal.bundle)         kind="arch-bundle" ;;
    jit.bundle|intel.bundle)  kind="arch-bundle" ;;
    H[0-9]*.bundle)           kind="arch-bundle" ;;
    *.e5)                     kind="e5" ;;
    *.hwx)                    kind="hwx-weight-file" ;;
    *)                        kind="other" ;;
  esac

  if [ -d "$path" ]; then
    size_kib=$(du -sk "$path" 2>/dev/null | awk '{print $1}')
    file_count=$(find "$path" -type f 2>/dev/null | wc -l | tr -d ' ')
    # Three naming schemes carry the chip: H13.bundle, CVM-H13/, model.H13.espresso.hwx
    variants=$(ls -1 "$path" 2>/dev/null \
      | sed -e 's/^CVM-//' -e 's/^model\.//' -e 's/\.espresso\.hwx$//' -e 's/\.hwx$//' \
      | grep -E '^(H[0-9]+[A-Za-z]?|universal|jit|intel|M[0-9]+)(\.bundle)?$' \
      | sed 's/\.bundle$//' | sort -u | paste -sd, -)
  else
    size_bytes=$(stat -f '%z' "$path" 2>/dev/null)
    size_kib=$(( ${size_bytes:-0} / 1024 ))
    file_count=1
    variants=""
  fi

  mtime=$(stat -f '%Sm' -t '%Y-%m-%dT%H:%M:%SZ' "$path" 2>/dev/null)
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$kind" "$path" "${size_kib:-0}" "${file_count:-0}" "${variants:-}" "${mtime:-}" >> "$OUT"

  if [ $((COUNT % 250)) -eq 0 ]; then
    echo "  ... $COUNT/$TOTAL entries" >&2
  fi
done < "$TMP2"

ROWS=$(( $(wc -l < "$OUT") - 1 ))
echo "inventory: $ROWS entries (scanned $TOTAL candidate paths) -> $OUT" >&2
