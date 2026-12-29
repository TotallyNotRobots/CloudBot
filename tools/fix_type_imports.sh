#!/bin/bash

fix() {
    python3 tools/remove_tc.py $*
    sed -r -i 's/from typing import/from typing_extensions import/g' $*
    ruff check --fix --select=I001 $*
    ruff check --fix --select=UP $*
    ruff check --fix --select=TC $*
    ruff check --fix $*
    ruff format $*
}

fix $(git ls-files '*.py')
