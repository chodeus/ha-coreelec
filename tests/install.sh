#!/usr/bin/env bash
# Installs a requirements file for the tests: tests/install.sh requirements-dev.txt
set -euo pipefail

pip install -r "$1"
ha=$(python -c 'import homeassistant; print(*homeassistant.__path__)')
asyncssh=$(grep -o 'asyncssh==[^"]*' "$ha/components/sftp_storage/manifest.json")
# Once more: this moves packages to the versions that Home Assistant pins.
pip install -c "$ha/package_constraints.txt" -r "$1" "$asyncssh"
