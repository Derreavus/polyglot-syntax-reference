#!/usr/bin/env bash
# Builds the toolchain layout that scripts/check/check_cpp_examples.py discovers. Needs Ubuntu 24.04, sudo and roughly 8 GB of disk.
#
#   GCC 9 to 14   apt g++-N (each with its own libstdc++)
#   Clang 14 to 20  apt clang-N, with the libc++ headers of each version unpacked into /opt/libcxx/N, because the libc++-N-dev packages
#                   conflict when installed together
#   GCC 15, 16    conda-forge environments /opt/gcc15 and /opt/gcc16
#   Clang 21 to 23  conda-forge environments /opt/clang21 to /opt/clang23 (compiler, libc++ headers and a glibc sysroot)
#
# It mirrors how the configurations were first set up by hand, and runs in the cpp-toolchains job of .github/workflows/ci.yml.
set -euo pipefail

# Network steps fail now and then on a hosted runner. Try each one a few times, and say so, rather than losing the whole job to one bad response.
retry() {
  local attempt=1
  until "$@"; do
    if [ "$attempt" -ge 3 ]; then
      echo "Giving up after $attempt attempts: $*" >&2
      return 1
    fi
    echo "Attempt $attempt failed, trying again in 20 seconds: $*" >&2
    attempt=$((attempt + 1))
    sleep 20
  done
}

# The package names below only exist on Ubuntu 24.04 (g++-9, g++-10 and clang-14 to 16 are gone from later releases), so fail early and clearly elsewhere.
. /etc/os-release
if [ "${ID:-}" != "ubuntu" ] || [ "${VERSION_ID:-}" != "24.04" ]; then
  echo "This script needs Ubuntu 24.04 (found ${PRETTY_NAME:-unknown}); run the job on runs-on: ubuntu-24.04." >&2
  exit 1
fi

echo "Freeing disk space"
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL || true

echo "Installing GCC 9-14 and Clang 14-20 from apt"
retry sudo apt-get update
retry sudo apt-get install -y --no-install-recommends g++-9 g++-10 g++-11 g++-12 g++-13 g++-14 \
  clang-14 clang-15 clang-16 clang-17 clang-18 clang-19 clang-20

echo "Unpacking libc++ 14-20 headers into /opt/libcxx/N"
tmp="$(mktemp -d)"
( cd "$tmp" && for v in 14 15 16 17 18 19 20; do retry apt-get download "libc++-$v-dev"; done )
for v in 14 15 16 17 18 19 20; do
  sudo mkdir -p "/opt/libcxx/$v"
  sudo dpkg -x "$tmp"/libc++-"$v"-dev_*.deb "/opt/libcxx/$v"
done

echo "Installing micromamba"
# A pinned release from GitHub, checked against the checksum published beside it. curl -f makes an HTTP error a failure. The script used to pipe
# `curl -Ls` straight into tar, which hands tar whatever the server sent, error pages included, and a bad response only showed up as "not a bzip2 file".
# To move to a newer release, change both lines below; the checksum is in the micromamba-linux-64.sha256 file published next to the download.
mm_version=2.10.0-0
mm_sha256=701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd
mkdir -p "$tmp/mm/bin"
mm="$tmp/mm/bin/micromamba"
curl -fsSL --retry 5 --retry-delay 10 --retry-all-errors -o "$mm" \
  "https://github.com/mamba-org/micromamba-releases/releases/download/${mm_version}/micromamba-linux-64"
echo "${mm_sha256}  ${mm}" | sha256sum -c -
chmod +x "$mm"
export MAMBA_ROOT_PREFIX="$tmp/mamba-root"
sudo mkdir -p /opt && sudo chown "$USER" /opt

# A failed attempt can leave a half-built environment behind, so each attempt starts from nothing.
create_env() {
  local prefix="$1"
  shift
  rm -rf "$prefix"
  "$mm" create -y -q -p "$prefix" -c conda-forge --override-channels "$@"
}

echo "Creating the conda-forge environments"
for v in 15 16; do retry create_env "/opt/gcc$v" "gxx_linux-64=$v"; done
for v in 21 22 23; do
  retry create_env "/opt/clang$v" "clangxx=$v" "libcxx-devel=$v" sysroot_linux-64 "gcc_impl_linux-64=14"
  "$mm" clean -a -y -q || true
done
echo "Toolchains ready"
