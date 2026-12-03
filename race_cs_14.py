#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""race_cs_14 仓库根入口垫片：真正实现位于 scripts/race_cs_14.py。"""
import runpy
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent / "scripts" / "race_cs_14.py"

if __name__ == "__main__":
    sys.argv[0] = str(TARGET)
    runpy.run_path(str(TARGET), run_name="__main__")
