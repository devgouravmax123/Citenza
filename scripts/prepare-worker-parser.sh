#!/usr/bin/env bash
set -euo pipefail

worker_python=${1:?Pass the worker Python executable}
archive_dir=${2:?Pass the APT archive directory}

parser_available() {
    command -v tesseract >/dev/null &&
        tesseract --list-langs 2>/dev/null | grep -Fx eng >/dev/null &&
        "$worker_python" -c 'import ctypes; ctypes.CDLL("libseccomp.so.2")'
}

if parser_available; then
    exit 0
fi

mkdir -p "$archive_dir"
apt_options=(-o "Dir::Cache::archives=$archive_dir" -o APT::Keep-Downloaded-Packages=true)
parser_packages=(libseccomp2 tesseract-ocr tesseract-ocr-eng)
shopt -s nullglob
cached_packages=("$archive_dir"/*.deb)

# These archives were fetched by APT from signed distro repositories on the
# same runner image. APT can install them locally even if package indexes are absent.
if ((${#cached_packages[@]})) && (cd "$archive_dir" && sha256sum --check --status SHA256SUMS) &&
    sudo apt-get -o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=- \
        install -y --no-install-recommends "${cached_packages[@]}" && parser_available; then
    exit 0
fi

sudo apt-get update
sudo apt-get "${apt_options[@]}" install -y --no-install-recommends "${parser_packages[@]}"
parser_available

(cd "$archive_dir" && packages=(*.deb) && if ((${#packages[@]})); then sha256sum "${packages[@]}" > SHA256SUMS; fi)
