#!/usr/bin/env python3
"""Build one self-contained nkcolor server executable."""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from build_support import remove_opencv_video_runtime


WEBUI = Path(__file__).resolve().parents[1]
WORKSPACE = WEBUI.parent
NKCOLOR = WORKSPACE / "nkcolor"
NKCOLOR_NATIVE = NKCOLOR / "native"
NKSCAN = WORKSPACE / "nkscan"
BUILD = WEBUI / ".build-standalone"
VENV = BUILD / "venv"


def run(command, cwd=None):
    print("+ " + " ".join(str(item) for item in command), flush=True)
    subprocess.run([str(item) for item in command], cwd=cwd, check=True)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def platform_tag() -> str:
    system = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}.get(
        platform.system(), platform.system().lower()
    )
    machine = platform.machine().lower()
    machine = {"aarch64": "arm64", "amd64": "x86_64"}.get(machine, machine)
    return f"{system}-{machine}"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require_sources() -> None:
    required = (
        NKCOLOR / "pyproject.toml",
        NKCOLOR_NATIVE / "Cargo.toml",
        NKSCAN / "Cargo.toml",
        WEBUI / "pyproject.toml",
        WEBUI / "packaging" / "standalone_entry.py",
    )
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise SystemExit("Missing source repositories: " + ", ".join(missing))
    if sys.version_info < (3, 13):
        raise SystemExit("Run this build with Python 3.13 or newer.")


def main() -> int:
    require_sources()
    BUILD.mkdir(parents=True, exist_ok=True)
    if not venv_python().is_file():
        run([sys.executable, "-m", "venv", VENV])

    python = venv_python()
    run([python, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel"])
    run([python, "-m", "pip", "install", "pyinstaller>=6.10,<7", "maturin>=1.9,<2"])
    run(["cargo", "build", "--release"], cwd=NKCOLOR_NATIVE)
    native_names = {
        "Darwin": ("libnkcolor_native.dylib", "libnkcolor_native.dylib"),
        "Windows": ("nkcolor_native.dll", "nkcolor_native.dll"),
        "Linux": ("libnkcolor_native.so", "libnkcolor_native.so"),
    }
    built_name, installed_name = native_names[platform.system()]
    native_destination = NKCOLOR / "src" / "nkcolor" / "_native"
    native_destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        NKCOLOR_NATIVE / "target" / "release" / built_name,
        native_destination / installed_name,
    )
    if platform.system() == "Darwin":
        # A fresh cargo build is linker-signed only, which macOS kills on
        # load (Code Signature Invalid, 2026-12-16). Re-sign ad hoc.
        run([
            "codesign", "--force", "-s", "-",
            str(native_destination / installed_name),
        ])
    run([python, "-m", "pip", "install", "--upgrade", NKCOLOR, WEBUI])

    run(["cargo", "build", "--release", "--features", "cli", "--bin", "nkscan"], cwd=NKSCAN)
    wheels = BUILD / "wheels"
    wheels.mkdir(parents=True, exist_ok=True)
    for old_wheel in wheels.glob("nkscan-*.whl"):
        old_wheel.unlink()
    run([
        python,
        "-m",
        "maturin",
        "build",
        "--release",
        "--features",
        "python",
        "--interpreter",
        python,
        "--out",
        wheels,
    ], cwd=NKSCAN)
    built_wheels = list(wheels.glob("nkscan-*.whl"))
    if len(built_wheels) != 1:
        raise SystemExit("The nkscan Python build did not create one wheel.")
    run([python, "-m", "pip", "install", "--force-reinstall", built_wheels[0]])

    executable_name = "nkscan.exe" if os.name == "nt" else "nkscan"
    nkscan_executable = NKSCAN / "target" / "release" / executable_name
    if not nkscan_executable.is_file():
        raise SystemExit(f"nkscan build did not create {nkscan_executable}")

    tag = platform_tag()
    dist = WEBUI / "dist" / tag
    work = BUILD / "pyinstaller-work"
    spec = BUILD / "pyinstaller-spec"
    dist.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    spec.mkdir(parents=True, exist_ok=True)

    output_name = "nkcolor-server.exe" if os.name == "nt" else "nkcolor-server"
    product = dist / "nkcolor-server"
    if product.is_file():
        product.unlink()
    elif product.is_dir():
        shutil.rmtree(product)
    output = product / output_name

    run([
        python,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--console",
        "--name",
        "nkcolor-server",
        "--distpath",
        dist,
        "--workpath",
        work,
        "--specpath",
        spec,
        "--paths",
        WEBUI / "src",
        "--paths",
        NKCOLOR / "src",
        "--collect-data",
        "nkcolor_webui",
        "--collect-data",
        "nkcolor",
        "--collect-binaries",
        "nkcolor",
        "--collect-all",
        "imagecodecs",
        "--hidden-import",
        "nkscan",
        "--add-binary",
        f"{nkscan_executable}{os.pathsep}bin",
        WEBUI / "packaging" / "standalone_entry.py",
    ])

    if not output.is_file():
        raise SystemExit(f"PyInstaller did not create {output}")
    removed_video = remove_opencv_video_runtime(product)
    if os.name == "nt" and not removed_video:
        raise SystemExit("The OpenCV package did not contain its expected video runtime.")

    if os.name != "nt":
        shell_file = dist / "start-nkcolor.sh"
        shutil.copy2(WEBUI / "packaging" / "start-nkcolor.sh", shell_file)
        shell_file.chmod(shell_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    if sys.platform == "darwin":
        command_file = dist / "Start nkcolor.command"
        shutil.copy2(WEBUI / "packaging" / "Start nkcolor.command", command_file)
        command_file.chmod(command_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    digest = file_sha256(output)
    checksum = dist / "nkcolor-server.sha256"
    checksum.write_text(f"{digest}  nkcolor-server/{output.name}\n", encoding="utf-8")
    shutil.copy2(WEBUI / "packaging" / "README-standalone.txt", dist / "README.txt")
    shutil.copy2(WEBUI / "THIRD_PARTY.md", dist / "THIRD_PARTY.md")
    archive = WEBUI / "dist" / f"nkcolor-server-{tag}"
    archive_path = Path(shutil.make_archive(str(archive), "zip", root_dir=dist))
    archive_digest = file_sha256(archive_path)
    archive_checksum = archive_path.with_suffix(archive_path.suffix + ".sha256")
    archive_checksum.write_text(
        f"{archive_digest}  {archive_path.name}\n", encoding="utf-8"
    )
    print("")
    print(f"Executable: {output}")
    print(f"Package:    {archive_path}")
    print(f"SHA-256:    {archive_digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
