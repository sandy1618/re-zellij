#!/usr/bin/env bash
# Install for the current user. No sudo or shell startup file edits.
set -euo pipefail

install_zellij() {
  local target hash actual
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64)
      target=aarch64-apple-darwin
      hash=3131cbb3b616d1ff841b1c6da15dd567a5897e8a0650e1b26f64f792faaf607a ;;
    Darwin-x86_64)
      target=x86_64-apple-darwin
      hash=357196e98bc621f51596350b60e2883672e758eb1295103aa9a090a41ed1b779 ;;
    Linux-aarch64|Linux-arm64)
      target=aarch64-unknown-linux-musl
      hash=41684daf7323b9912507081ad39b25217a255d2e0113e65da6f04c8b33143d76 ;;
    Linux-x86_64)
      target=x86_64-unknown-linux-musl
      hash=f2b958c18cbb44dd05b6bc470e49fa96e1e20954de2b7c6436f9e8f2afc0e838 ;;
    *) echo "Install Zellij manually on this platform, then rerun the installer." >&2; exit 1 ;;
  esac
  echo "Installing Zellij 0.46.2 for $target"
  curl -fsSL "https://github.com/zellij-org/zellij/releases/download/v0.46.2/zellij-$target.tar.gz" -o "$tmp/zellij.tar.gz"
  if command -v sha256sum >/dev/null; then
    actual=$(sha256sum "$tmp/zellij.tar.gz")
  else
    actual=$(shasum -a 256 "$tmp/zellij.tar.gz")
  fi
  if [[ ${actual%% *} != "$hash" ]]; then
    echo "Zellij checksum mismatch. Installation stopped." >&2
    exit 1
  fi
  tar -xzf "$tmp/zellij.tar.gz" -C "$tmp" zellij
  chmod 755 "$tmp/zellij"
  "$tmp/zellij" --version
  # Publish without overwriting an existing executable or symlink.
  ln "$tmp/zellij" "$bin/zellij"
}

main() {
  local source=https://github.com/sandy1618/re-zellij/archive/refs/heads/main.zip
  case "${1:-}" in
    --local) source=$(cd "$(dirname "$0")" && pwd) ;;
    "") ;;
    *) echo "Usage: bash install.sh [--local]" >&2; exit 2 ;;
  esac
  if ! command -v uv >/dev/null; then
    echo "Installing uv from Astral"
    curl -fsSL https://astral.sh/uv/install.sh | UV_UNMANAGED_INSTALL="$HOME/.local/bin" sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
  bin=$(uv tool dir --bin)
  mkdir -p "$bin"
  tmp=$(mktemp -d "$bin/.re-zellij.XXXXXXXX")
  trap 'rm -r "$tmp"' EXIT
  export PATH="$PATH:$bin"
  if command -v zellij >/dev/null; then
    echo "Using $(zellij --version)"
  else
    install_zellij
  fi
  uv tool install "$source"
  "$bin/re-zellij" --version
  case ":$original_path:" in
    *":$bin:"*) ;;
    *) printf 'Add this line to your shell profile and run it now:\nexport PATH=%q:$PATH\n' "$bin" ;;
  esac
  echo "Start a Zellij session with 'zellij', then run 're-zellij snapshot'."
}

original_path=$PATH
main "$@"
