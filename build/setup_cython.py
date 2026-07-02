"""
Cython compilation setup.

COMPILES:   snake.py (compiled to snake.so — no .py left in image)
            security/ modules (the IP — license enforcement, integrity, anti-debug, etc.)
EXCLUDES:   security/__init__.py (must stay .py for package discovery)

Run inside the Docker cython-builder stage, NOT locally.
The two-pass strategy is orchestrated directly in the Dockerfile via inline
Python commands so the hash injection happens between passes without needing
a separate script.

This file exists for documentation and for manual builds:
  python build/setup_cython.py build_ext --inplace
"""
import glob
import os
from setuptools import setup
from Cython.Build import cythonize

# Compile snake.py + all security/ modules (except security/__init__.py).
_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Include snake.py at the top level
snake_file = [os.path.join(_HERE, "snake.py")]

# Include all security/*.py except __init__.py
security_files = [
    f for f in glob.glob(os.path.join(_HERE, "security", "*.py"))
    if os.path.basename(f) != "__init__.py"
]

all_files = snake_file + security_files

# In the two-pass flow, integrity.py is excluded from Pass 1 externally.
# For a single-pass manual build, include everything and accept that
# _KNOWN_HASH will remain as the placeholder (STAGING behaviour).

setup(
    name="loremind-security",
    ext_modules=cythonize(
        all_files,
        compiler_directives={
            "language_level": "3",
            "boundscheck":    False,
            "wraparound":     False,
            "embedsignature": False,  # strip Python signatures (no __annotations__ leakage)
            "annotation_typing": False,
        },
        annotate=False,  # never write .html annotation files (they leak source)
    ),
)
