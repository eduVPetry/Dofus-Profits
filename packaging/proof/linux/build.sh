#!/usr/bin/env bash
# Build the packaging proof for Linux inside a Debian 12 container (see the Dockerfile here), so it
# runs on systems with glibc 2.36 or newer instead of only on the build machine's.
# Uses podman if installed, else docker; CONTAINER_ENGINE=docker forces one.
# Result: packaging/proof/out/dist-linux/DofusProfitsProof
set -euo pipefail

proof_dir="$(cd "$(dirname "$0")/.." && pwd)"
engine="${CONTAINER_ENGINE:-$(command -v podman || command -v docker || true)}"
if [ -z "$engine" ]; then
    echo "podman ou docker não encontrado" >&2
    exit 1
fi
image="dofus-profits-proof-linux"
out="$proof_dir/out/dist-linux"

"$engine" build --tag "$image" --file "$proof_dir/linux/Dockerfile" "$proof_dir"

# Copied out as a tar stream: the files belong to the user, whatever the engine's user mapping
rm -rf "$out/DofusProfitsProof"  # only the previous result of this script
mkdir -p "$out"
"$engine" run --rm "$image" tar -C /work/out/dist -c DofusProfitsProof | tar -x -C "$out"
echo "Pronto: $out/DofusProfitsProof"
