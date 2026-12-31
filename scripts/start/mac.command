#!/bin/sh
# Starts Nodoscope on a Mac or on Linux. Nothing has to be installed before.
#
# Open the program Terminal, type  sh  and a space, drag this file into the window, and press Enter. If macOS allows
# it, a double click does the same.
#
# The first time, it gets three things from the internet: uv, a free program that installs Python programs
# (https://docs.astral.sh/uv), then Python, and then Nodoscope with its libraries. Everything goes into one folder, and
# nothing else on this computer changes:
#
#     ~/Library/Application Support/nodoscope     on a Mac
#     ~/.local/share/nodoscope                    on Linux
#
# To remove Nodoscope, delete that folder. It also has the results that you haven't saved, and copies of the images that
# you dropped on the page. Your own files stay where they are.
set -eu

version=@VERSION@
python=@PYTHON@
tool_version=@UV@
here=$(cd "$(dirname "$0")" && pwd)

stop() {
  printf '\n'
  printf '  %s\n' "$@"
  printf '\n'
  exit 1
}

failed() {
  stop "That didn't work. The lines above say why." "" \
    "Is this computer connected to the internet? Start this file again, and it goes on where it stopped." \
    "Some institutes allow only some addresses. Nodoscope needs these for its first start:" \
    "pypi.org, files.pythonhosted.org, github.com, release-assets.githubusercontent.com, releases.astral.sh"
}

case "$(uname -s)" in
  Darwin)
    base="$HOME/Library/Application Support"
    space="1 GB"
    if [ "$(sw_vers -productVersion | cut -d . -f 1)" -lt @OLDEST_MACOS@ ]; then
      stop "Nodoscope needs macOS @OLDEST_MACOS@ or newer."
    fi
    # Terminal may pretend to be on an Intel processor, so don't ask uname.
    if [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ]; then machine=mac_arm64; else machine=mac_x86_64; fi
    ;;
  *)
    base="${XDG_DATA_HOME:-$HOME/.local/share}"
    space="1.5 GB"
    machine=linux_$(uname -m)
    ;;
esac
case "$machine" in
  mac_arm64)
    address=@UV_MAC_ARM64@
    hash=@UV_MAC_ARM64_HASH@
    download=@DOWNLOAD_MAC_ARM64@
    ;;
  mac_x86_64)
    address=@UV_MAC_X86_64@
    hash=@UV_MAC_X86_64_HASH@
    download=@DOWNLOAD_MAC_X86_64@
    python=@PYTHON_ON_INTEL_MACS@
    ;;
  linux_x86_64)
    address=@UV_LINUX_X86_64@
    hash=@UV_LINUX_X86_64_HASH@
    download=@DOWNLOAD_LINUX_X86_64@
    ;;
  linux_aarch64)
    address=@UV_LINUX_AARCH64@
    hash=@UV_LINUX_AARCH64_HASH@
    download=@DOWNLOAD_LINUX_AARCH64@
    ;;
  *) stop "Nodoscope doesn't run on this kind of computer: $machine" ;;
esac

place="${NODOSCOPE_HOME:-$base/nodoscope}/program"
ours="$place/$version"
tool="$place/uv-$tool_version"

if [ ! -e "$ours/ready.txt" ]; then
  for file in "@APP@" "@LIBRARIES@"; do
    [ -e "$here/files/$file" ] || stop "This file only works in the folder that it came in."
  done
  mkdir -p "$place" && cd "$place" || stop "This folder can't be used:  $place"
  cat <<END

  Welcome to Nodoscope.

  The first start takes some minutes, because about $download MB are downloaded. After that, it takes seconds.
  Nodoscope needs $space of disk space, in this folder:

      $place

END
  if [ ! -x "$tool" ]; then
    echo "  1 of 3: uv, a free program that installs Python programs"
    curl --fail --location --silent --show-error --retry 3 --output uv.part "$address" || failed
    if command -v shasum >/dev/null; then sum="shasum -a 256"; else sum=sha256sum; fi
    [ "$($sum uv.part | cut -d ' ' -f 1)" = "$hash" ] || failed
    rm -rf new && mkdir new
    if command -v unzip >/dev/null; then
      unzip -q -j uv.part "uv-$tool_version.data/scripts/uv" -d new || failed
    else  # it can only take out everything, and there is also a folder "uv"
      python3 -m zipfile -e uv.part new/all && mv "new/all/uv-$tool_version.data/scripts/uv" new/uv || failed
    fi
    chmod +x new/uv && mv -f new/uv "$tool" || failed
    rm -rf new uv.part
  fi
  export UV_CACHE_DIR="$place/downloads" UV_PYTHON_INSTALL_DIR="$place/python" UV_PYTHON_INSTALL_BIN=0 UV_SYSTEM_CERTS=1
  echo "  2 of 3: Python"
  "$tool" python install "$python" || failed
  "$tool" venv --quiet --clear --no-project --managed-python --python "$python" "$ours" || failed
  echo "  3 of 3: Nodoscope and its libraries"
  # Only files with the checksums in this list are installed. They are those that Nodoscope was tested with.
  "$tool" pip install --python "$ours" --no-deps --require-hashes -r "$here/files/@LIBRARIES@" || failed
  "$tool" pip install --python "$ours" --quiet --no-deps "$here/files/@APP@" "$here/files/@SDK@" || failed
@MODELS_MAC@
  echo "$version" >"$ours/ready.txt"
  if [ -t 1 ]; then clear; fi
fi

cd "$HOME"
exec "$ours/bin/python" -I -m nodoscope "$@"
