#!/bin/sh
set -eu
cd "$(dirname "$0")"
stage=$(mktemp -d)
chmod 755 "$stage"
trap 'rm -rf "$stage"' EXIT HUP INT TERM
install -Dm644 packaging/control "$stage/DEBIAN/control"
install -Dm755 src/steelvine_probe.py "$stage/usr/libexec/steelvine/steelvine_probe.py"
for file in src/steelvine/*; do
    install -Dm644 "$file" "$stage/usr/share/cockpit/steelvine/$(basename "$file")"
done
mkdir -p dist
version=$(sed -n 's/^Version: //p' packaging/control)
dpkg-deb --root-owner-group --build "$stage" "dist/cockpit-steelvine_${version}_all.deb"
