#!/usr/bin/env bash
set -euo pipefail
mypy --config-file=pyproject.toml --explicit-package-bases ruamel=typings/ruamel .
