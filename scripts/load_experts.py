#!/usr/bin/env python3
"""Load/refresh the `experts` table from agent/data/resumes/*.docx.

Run from agent/app/apex/ with its uv environment active:
    uv run python ../../../scripts/load_experts.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent", "app", "apex"))

from db import BACKEND, load_experts  # noqa: E402

if __name__ == "__main__":
    n = load_experts()
    print(f"Loaded {n} experts into the {BACKEND} backend")
