#!/usr/bin/env python3
"""
Two-pass Cython compilation orchestrator.

Pass 1 — compile snake.py + all security/*.py EXCEPT integrity.py
Hash  — SHA-256 over every .so from Pass 1, inject into integrity.py
Pass 2 — compile integrity.py with baked-in hash
Clean — delete all .py source, .c intermediates, __pycache__, build dirs

Replaces the inline RUN heredocs in the Dockerfile.
"""

import glob
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import textwrap


def module_name(p: str) -> str:
    return os.path.basename(p).split(".", 1)[0]


def run_setup(files: list[str], description: str) -> None:
    """Write a setup.py, run build_ext --inplace, verify .so output."""
    print(f"\n=== {description} ===")
    for f in files:
        print(f"  compiling {f}")

    if not files:
        raise RuntimeError("No files to compile")

    setup_src = textwrap.dedent("""
    from setuptools import setup
    from Cython.Build import cythonize
    setup(ext_modules=cythonize(
        {files!r},
        compiler_directives={{"language_level": "3"}},
    ))
    """).format(files=files)

    setup_path = "/tmp/_cython_setup.py"
    with open(setup_path, "w") as f:
        f.write(setup_src)

    result = subprocess.run(
        [sys.executable, setup_path, "build_ext", "--inplace"],
        cwd="/app", capture_output=True, text=True,
    )
    if result.returncode != 0:
        print("=== STDOUT ===")
        print(result.stdout)
        print("=== STDERR ===")
        print(result.stderr)
        raise RuntimeError(
            f"setup.py failed with code {result.returncode}"
        )

    # Verify each source file produced a .so counterpart
    for src_file in files:
        base = module_name(src_file)
        search_dir = pathlib.Path(os.path.dirname(src_file))
        matches = sorted(search_dir.glob(f"{base}*.so"))
        if matches:
            print(f"  -> {matches[0].name}")
        else:
            raise RuntimeError(
                f"No .so produced for {src_file} — compilation failed"
            )
    print("  OK")


def main():
    os.chdir("/app")

    # ====================================================================
    # Pass 1
    # ====================================================================
    files_p1 = ["/app/snake.py"] + sorted(
        f for f in glob.glob("/app/security/*.py")
        if "__init__" not in f and "integrity" not in f
    )
    run_setup(files_p1, "Pass 1: all modules except integrity")

    # ====================================================================
    # Compute integrity hash (must match _hash_security_dir in integrity.py)
    # ====================================================================
    print("\n=== Computing integrity hash ===")
    so_secured = sorted(
        p for p in pathlib.Path("/app/security").glob("*.so")
        if p.name.split(".")[0] != "integrity"
    )
    so_snake = sorted(pathlib.Path("/app").glob("snake*.so"))
    all_so = so_secured + so_snake
    print(f"  Hashing {len(all_so)} .so files:")
    for p in all_so:
        print(f"    {p.name}")

    sha = hashlib.sha256()
    for p in all_so:
        sha.update(p.name.encode())
        sha.update(p.read_bytes())
    computed = sha.hexdigest()
    print(f"  Hash: {computed}")

    # Inject into integrity.py
    src = pathlib.Path("/app/security/integrity.py").read_text()
    src = re.sub(
        r'_KNOWN_HASH\s*=\s*"REPLACE_INTEGRITY_HASH"',
        f'_KNOWN_HASH = "{computed}"',
        src,
    )
    assert computed in src, "Hash injection failed — placeholder missing"
    pathlib.Path("/app/security/integrity.py").write_text(src)
    print("  Injected hash into integrity.py")

    # ====================================================================
    # Pass 2
    # ====================================================================
    run_setup(["/app/security/integrity.py"], "Pass 2: integrity (baked-in hash)")

    # ====================================================================
    # Delete .py source for every module that has a .so counterpart
    # ====================================================================
    print("\n=== Deleting .py source files ===")
    so_modules = (
        {module_name(f) for f in glob.glob("/app/*.so")}
        | {module_name(f) for f in glob.glob("/app/security/*.so")}
    )
    print(f"  Compiled modules: {sorted(so_modules)}")

    removed = 0
    for py in sorted(glob.glob("/app/*.py")):
        if module_name(py) in so_modules:
            os.remove(py)
            removed += 1
            print(f"  Removed {py}")

    for py in sorted(glob.glob("/app/security/*.py")):
        if module_name(py) == "__init__":
            continue
        if module_name(py) in so_modules:
            os.remove(py)
            removed += 1
            print(f"  Removed {py}")

    print(f"  Total .py removed: {removed}")

    # Verify
    leftover = (
        [p for p in glob.glob("/app/security/*.py")
         if module_name(p) != "__init__"]
        + glob.glob("/app/snake.py")
    )
    if leftover:
        raise RuntimeError(
            f"Source files still present after delete: {leftover}"
        )
    print("  Verified: no .py source remains (except __init__.py)")

    # ====================================================================
    # Cleanup intermediates
    # ====================================================================
    print("\n=== Cleanup ===")
    for cfile in pathlib.Path("/app").rglob("*.c"):
        cfile.unlink()
    for cache in pathlib.Path("/app").rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    for d in ["/tmp/_cython_setup.py"]:
        p = pathlib.Path(d)
        if p.exists():
            p.unlink()
    build_dir = pathlib.Path("/app/build")
    if build_dir.exists():
        shutil.rmtree(build_dir, ignore_errors=True)
    for egg in pathlib.Path("/app").glob("*.egg-info"):
        shutil.rmtree(egg, ignore_errors=True)
    print("  Done")


if __name__ == "__main__":
    main()
