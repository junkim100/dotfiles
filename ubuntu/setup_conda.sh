#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "Miniconda" 2 "$@"

MINICONDA_VERSION="py313_26.9.4-1"
MINICONDA_SHA256_X86_64="f210d607d85cb52592396eebbdf62c38c9bca868a3a18681368955c76412888b"
MINICONDA_SHA256_AARCH64="bf2f7b82142dbca2c00764eaa4de4c575687e1b7d16af5f36604707ed207006c"

verify_sha256() {
  local file=$1 expected=$2 actual
  if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum "$file" | awk '{print $1}')
  elif command -v shasum >/dev/null 2>&1; then
    actual=$(shasum -a 256 "$file" | awk '{print $1}')
  else
    die "Neither sha256sum nor shasum is available to verify Miniconda."
  fi
  [[ $actual == "$expected" ]] || die "Miniconda SHA-256 mismatch: expected $expected, got $actual"
}

step "Locate or install Conda"
require_os Linux
prefix="${DOTFILES_CONDA_PREFIX:-$HOME/miniconda3}"
conda_bin="$prefix/bin/conda"
if [[ -f $conda_bin && -x $conda_bin ]]; then
  skip "Conda already installed: $conda_bin"
elif [[ -z ${DOTFILES_CONDA_PREFIX:-} ]] && command -v conda >/dev/null 2>&1; then
  conda_bin=$(command -v conda)
  skip "Conda already installed: $conda_bin"
else
  [[ ! -e $prefix && ! -L $prefix ]] || die "$prefix exists without a working Conda. Move it aside or repair it before retrying."
  case "$(uname -m)" in
    x86_64)
      conda_arch=x86_64
      expected_sha256="$MINICONDA_SHA256_X86_64"
      ;;
    aarch64|arm64)
      conda_arch=aarch64
      expected_sha256="$MINICONDA_SHA256_AARCH64"
      ;;
    *) die "Unsupported Miniconda architecture: $(uname -m)" ;;
  esac
  url="https://repo.anaconda.com/miniconda/Miniconda3-${MINICONDA_VERSION}-Linux-${conda_arch}.sh"
  if $DRY_RUN; then
    info "Would download $url, verify SHA-256, and install into $prefix in batch mode."
  else
    make_temp_dir
    download "$url" "$INSTALL_TEMP_DIR/miniconda.sh"
    verify_sha256 "$INSTALL_TEMP_DIR/miniconda.sh" "$expected_sha256"
    run bash "$INSTALL_TEMP_DIR/miniconda.sh" -b -p "$prefix"
    run "$conda_bin" --version
  fi
fi

step "Conda configuration"
run "$conda_bin" config --set auto_activate_base false
finish
