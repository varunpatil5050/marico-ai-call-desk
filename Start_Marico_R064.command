#!/bin/bash
set -euo pipefail

cd -- "$(dirname -- "$0")"
exec ./Start_Marico.command --trial A01 "$@"
