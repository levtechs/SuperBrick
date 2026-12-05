#!/bin/sh
# Build the headless Linux release: dist/superbrick-VERSION-linux-ARCH.tar.gz, holding bin/sb (the CLI
# and MCP server, no window) and share/superbrick. Run on Linux from a checkout that has the siblings
# install.py needs (../bench-next, ../data-next, spikes/search assets), with SB_PYTHON set to a Python
# that has NumPy and Pillow. Install: unpack anywhere, run bin/sb setup --library (see docs/AGENTS.md).
set -eu
cd "$(dirname "$0")/.."
version=$(sed -n 's/^version = "\(.*\)"/\1/p' Cargo.toml | head -n 1)
name="superbrick-$version-linux-$(uname -m)"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
python3 tools/install.py --prefix "$stage/$name" --force
strip "$stage/$name/bin/sb"
mkdir -p dist
tar -czf "dist/$name.tar.gz" -C "$stage" "$name"
(cd dist && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
echo "dist/$name.tar.gz"
