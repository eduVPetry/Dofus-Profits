#!/usr/bin/env bash
# Build the package for Linux inside a Debian 12 container (see the Dockerfile here).
# Uses podman if installed, else docker; CONTAINER_ENGINE=docker forces one.
# Result, in packaging/out/dist-linux: the folder DofusProfits, and the source code to publish with it
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
engine="${CONTAINER_ENGINE:-$(command -v podman || command -v docker || true)}"
if [ -z "$engine" ]; then
    echo "podman or docker not found" >&2
    exit 1
fi
image="dofus-profits-linux"
out="$root/packaging/out/dist-linux"
sources="DofusProfits-linux-sources.tar"

# The build context: only what the build needs, not the player's data and settings in the project's folder
context="$(mktemp -d)"
trap 'rm -rf "$context"' EXIT
mkdir -p "$context/packaging" "$context/config"
cd "$root"
commit="$(python3 packaging/built_commit.py)"  # empty if something is not committed
tag="$(python3 packaging/built_commit.py --tag)"  # empty if it is not a release's
cp -r app window.py licenses LICENSE THIRD_PARTY_NOTICES.md "$context/"
cp requirements.txt constraints.txt overrides.txt "$context/"
cp config/config.yaml "$context/config/"
cp -r packaging/*.py packaging/requirements.txt packaging/licence_texts "$context/packaging/"

"$engine" build --tag "$image" --build-arg "COMMIT=$commit" --build-arg "TAG=$tag" --file "$root/packaging/linux/Dockerfile" "$context"

# Copied out as a tar stream: the files belong to the user, whatever the engine's user mapping
rm -rf "$out/DofusProfits" "$out/$sources"  # only the previous result of this script
mkdir -p "$out"
"$engine" run --rm "$image" tar -C /work/out/dist -c DofusProfits "$sources" | tar -x -C "$out"
if [ -z "$commit" ]; then
    echo "DO NOT GIVE OUT: not built from a commit (release.py refuses it). Commit the changes, and build again" >&2
fi
echo "Done: $out/DofusProfits"
