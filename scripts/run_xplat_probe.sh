#!/bin/sh
# Run the cross-device probe over every compute policy and keep the JSON.
#
#   scripts/run_xplat_probe.sh <model.mlmodelc|model.mlpackage> [output directory]
#
# Nothing is uploaded and no model weights are printed: the probe reports the
# compute device chosen for each operation, the shapes, the first output values
# and the latency. Point the output directory at a folder you are willing to
# share if you want the numbers in the research repository.
set -eu

if [ "$#" -lt 1 ]; then
  echo "usage: $0 <model> [output directory]" >&2
  exit 2
fi

model=$1
out=${2:-xplat-results}
here=$(cd "$(dirname "$0")" && pwd)
bin="$out/xplat_probe"

mkdir -p "$out"
if [ ! -x "$bin" ]; then
  echo "building probe"
  # -O keeps the timing numbers meaningful; the probe only uses public API.
  swiftc -O -o "$bin" "$here/probes/xplat_probe.swift"
fi

name=$(basename "$model")
name=${name%.mlmodelc}
name=${name%.mlpackage}

for units in all cpu gpu ane; do
  echo "== $name on $units"
  "$bin" "$model" --compute-units "$units" --iterations 5 \
    --json "$out/$name.$units.json"
done

echo "wrote $out/$name.*.json"
