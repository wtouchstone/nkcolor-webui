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
import zipfile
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


def make_payload_zip(source_dir: Path, payload_path: Path) -> None:
    """Zip source_dir into payload_path while preserving Unix file mode bits."""
    if payload_path.exists():
        payload_path.unlink()
    base = source_dir.parent
    with zipfile.ZipFile(payload_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source_dir.rglob("*")):
            if path.is_dir():
                continue
            rel = path.relative_to(base).as_posix()
            info = zipfile.ZipInfo(rel)
            mode = stat.S_IMODE(path.stat().st_mode)
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.create_system = 3  # Unix mode bits
            info.compress_type = zipfile.ZIP_DEFLATED
            with path.open("rb") as stream:
                archive.writestr(info, stream.read())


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

    payload_path = BUILD / "standalone-payload.zip"
    make_payload_zip(product, payload_path)
    payload_digest = file_sha256(payload_path)

    onefile_dir = WEBUI / "packaging" / "standalone-onefile"
    onefile_target = onefile_dir / "target"
    onefile_env = os.environ.copy()
    onefile_env["NKCOLOR_PAYLOAD_ZIP"] = str(payload_path.resolve())
    onefile_env["NKCOLOR_PAYLOAD_SHA256"] = payload_digest
    onefile_env["CARGO_TARGET_DIR"] = str(onefile_target)
    if os.name == "nt":
        onefile_env["RUSTFLAGS"] = (
            onefile_env.get("RUSTFLAGS", "") + " -C target-feature=+crt-static"
        ).strip()

    subprocess.run(["cargo", "build", "--release"], cwd=onefile_dir, env=onefile_env, check=True)

    built_onefile = onefile_target / "release" / output_name
    if not built_onefile.is_file():
        raise SystemExit(f"Onefile wrapper build did not create {built_onefile}")

    final_name = f"nkcolor-server-{tag}.exe" if os.name == "nt" else f"nkcolor-server-{tag}"
    final_path = WEBUI / "dist" / final_name
    shutil.copy2(built_onefile, final_path)
    if os.name != "nt":
        final_path.chmod(final_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    final_digest = file_sha256(final_path)
    final_path.with_name(final_path.name + ".sha256").write_text(
        f"{final_digest}  {final_path.name}\n", encoding="utf-8"
    )
    print("")
    print(f"Executable: {final_path}")
    print(f"SHA-256:    {final_digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
