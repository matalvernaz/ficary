#!/bin/bash
# install_wxpython_linux.sh: installs wxPython's own Linux wheel for this machine's Ubuntu release and Python. The test workflow and the Linux build both use it.
#
# Why: PyPI has no Linux wheel of wxPython, because its GTK build differs from one Ubuntu release to the next. It has only the source, which cannot build on a runner that has GTK's runtime and not its headers. wxPython publishes its Ubuntu wheels in two places: its extras server, and the assets of each release on GitHub. The extras server is a single machine, and on 2026-12-03 it was unreachable for hours at a time, which stopped every test run. So the extras server comes first, as it always has, and the same version from GitHub is the fallback.
#
# The version is pinned so that both places give the same one. The extras server has nothing newer than 4.2.5 for Ubuntu 24.04, so 4.2.5 is what the Linux runs have always been tested and built with (Windows gets 4.3.2 from PyPI). Moving Linux to 4.3 is a change of its own: with 4.3.2, a label whose text is set after its window opens is not wrapped (tests/test_every_window_fits.py, test_a_wrapping_label_wraps_text_set_later). The GitHub wheels are a separate build of the same release: the same files, compiled on another machine.
#
# --only-binary is load-bearing on the extras server. 4.3.0 and 4.3.1 went to PyPI as source only, and without it pip tries to build wxWidgets from that source, which fails, slowly, on a runner.
#
# Needs: GH_TOKEN (the workflow's own token will do), lsb_release, python and pip.
set -euo pipefail

WX_VERSION="4.2.5"
UBUNTU_VERSION="$(lsb_release -rs)"
UBUNTU_TAG="ubuntu${UBUNTU_VERSION//./}"
PYTHON_TAG="$(python -c 'import sys; print(f"cp{sys.version_info.major}{sys.version_info.minor}")')"
EXTRAS_ADDRESS="https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-${UBUNTU_VERSION}"
WHEEL_ENDING="+${UBUNTU_TAG}-${PYTHON_TAG}-${PYTHON_TAG}-linux_x86_64.whl"

# Fewer and shorter tries than pip's own, so that a server that is down hands over to GitHub in about a minute.
if pip install --retries 2 --timeout 20 --only-binary=wxPython -f "$EXTRAS_ADDRESS" "wxPython==${WX_VERSION}"
then
    exit 0
fi

echo "wxPython ${WX_VERSION} did not install from the extras server. Trying its GitHub release."
WHEEL_ADDRESS="$(gh api "repos/wxWidgets/Phoenix/releases/tags/wxPython-${WX_VERSION}" --jq ".assets[] | select(.name | endswith(\"${WHEEL_ENDING}\")) | .browser_download_url")"
if [ -z "$WHEEL_ADDRESS" ]
then
    echo "wxPython's ${WX_VERSION} release on GitHub has no wheel ending in ${WHEEL_ENDING}." >&2
    exit 1
fi
echo "Installing wxPython from its GitHub release: $WHEEL_ADDRESS"
pip install "$WHEEL_ADDRESS"
