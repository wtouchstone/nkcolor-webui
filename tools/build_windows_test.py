#!/usr/bin/env python3
"""Cross-build a self-contained Windows x86-64 test package.

This package is for hardware testing before a target-native Windows release.
It uses Microsoft's Windows libraries through cargo-xwin and prebuilt Windows
Python wheels. Run the final release build on Windows with build-standalone.ps1.

``--trace`` builds a package that always writes the verbose performance trace
(``nkcolor_webui.perf_trace``, user request 2026-11-04). Its files carry
``-trace`` in their names, so the normal package stays as it is.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile

from build_support import remove_opencv_video_runtime


WEBUI = Path(__file__).resolve().parents[1]
WORKSPACE = WEBUI.parent
NKCOLOR = WORKSPACE / "nkcolor"
NKCOLOR_NATIVE = NKCOLOR / "native"
NKSCAN = WORKSPACE / "nkscan"
BUILD = WEBUI / ".build-windows-test"
DOWNLOADS = BUILD / "downloads"
WHEELS = BUILD / "wheels"
OUTPUT = WEBUI / "dist" / "windows-x86_64-test"
TARGET = "x86_64-pc-windows-msvc"
PYTHON_VERSION = "3.13.9"
PYTHON_ZIP = f"python-{PYTHON_VERSION}-embed-amd64.zip"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/{PYTHON_ZIP}"


def run(command, cwd=None, env=None, quiet: bool = False) -> None:
    if not quiet:
        print("+ " + " ".join(str(item) for item in command), flush=True)
    subprocess.run([str(item) for item in command], cwd=cwd, env=env, check=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, destination: Path) -> None:
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}", flush=True)
    with urllib.request.urlopen(url) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output)


def extract_wheel(wheel: Path, destination: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        archive.extractall(destination)


def make_payload(source: Path, destination: Path) -> None:
    if destination.exists():
        destination.unlink()
    with zipfile.ZipFile(
        destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file() and path.name != "nkcolor-server.exe":
                archive.write(path, path.relative_to(source))


def copy_package(source: Path, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(
        source,
        destination,
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.dylib", "*.so", "*.dll", "*.pyd"
        ),
    )


def main() -> int:
    trace = "--trace" in sys.argv[1:]
    quiet = "--quiet" in sys.argv[1:]
    refresh_wheels = "--refresh-wheels" in sys.argv[1:]
    suffix = "trace" if trace else "test"
    if sys.version_info < (3, 8):
        raise SystemExit("Run this builder with Python 3.8 or newer.")
    native_windows = os.name == "nt"
    cargo_jobs = os.environ.get("NKCOLOR_CARGO_JOBS") or str(os.cpu_count() or 8)
    quiet_flag = ["--quiet"] if quiet else []
    if native_windows:
        if not shutil.which("cargo"):
            raise SystemExit("cargo is required to build the Windows package.")
        if sys.version_info[:2] != (3, 13):
            raise SystemExit(
                "Run this builder on Windows with Python 3.13 so nkscan links against Python 3.13."
            )
        cargo_cmd = ["cargo", "build", "--release", "--target", TARGET, "-j", cargo_jobs, *quiet_flag]
    else:
        cargo_xwin = shutil.which("cargo-xwin")
        if not cargo_xwin:
            raise SystemExit(
                "cargo-xwin is required. Install it with: cargo install cargo-xwin"
            )
        cargo_cmd = ["cargo", "xwin", "build", "--release", "--target", TARGET, "-j", cargo_jobs, *quiet_flag]

    BUILD.mkdir(parents=True, exist_ok=True)
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    WHEELS.mkdir(parents=True, exist_ok=True)
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    runtime = OUTPUT / "runtime"
    site = runtime / "Lib" / "site-packages"
    binary = OUTPUT / "bin"
    site.mkdir(parents=True)
    binary.mkdir(parents=True)
    environment = os.environ.copy()
    if native_windows:
        environment["PYO3_PYTHON"] = sys.executable
    else:
        environment.update({"PYO3_CROSS": "1", "PYO3_CROSS_PYTHON_VERSION": "3.13"})
    run(
        cargo_cmd,
        cwd=NKCOLOR_NATIVE,
        env=environment,
        quiet=quiet,
    )
    run(
        [*cargo_cmd, "--features", "cli", "--bin", "nkscan"],
        cwd=NKSCAN,
        env=environment,
        quiet=quiet,
    )
    run(
        [*cargo_cmd, "--features", "python", "--lib"],
        cwd=NKSCAN,
        env=environment,
        quiet=quiet,
    )
    run(
        cargo_cmd,
        cwd=WEBUI / "packaging" / "windows-launcher",
        env=environment,
        quiet=quiet,
    )

    wasm_installed = subprocess.run(
        ["rustup", "target", "list", "--installed"],
        capture_output=True,
        text=True,
        check=False,
    )
    if "wasm32-unknown-unknown" in wasm_installed.stdout:
        run(
            ["cargo", "build", "--release", "--target", "wasm32-unknown-unknown", "-j", cargo_jobs, *quiet_flag],
            cwd=WEBUI / "browser-native",
            env=environment,
            quiet=quiet,
        )
        shutil.copy2(
            WEBUI / "browser-native" / "target" / "wasm32-unknown-unknown" / "release" / "nkcolor_browser_native.wasm",
            WEBUI / "src" / "nkcolor_webui" / "static" / "nkcolor-native.wasm",
        )

    python_archive = DOWNLOADS / PYTHON_ZIP
    download(PYTHON_URL, python_archive)
    with zipfile.ZipFile(python_archive) as archive:
        archive.extractall(runtime)
    path_file = runtime / "python313._pth"
    path_file.write_text("python313.zip\n.\nLib/site-packages\nimport site\n", encoding="utf-8")

    expected_wheels = (
        "numpy==2.2.6",
        "opencv-python-headless==4.12.0.88",
        "tifffile==2026.8.23",
        "imagecodecs==2026.8.16",
    )
    cached_wheels = sorted(WHEELS.glob("*.whl"))
    expected_prefixes = tuple(
        item.split("==", 1)[0].replace("-", "_") + "-" + item.split("==", 1)[1]
        for item in expected_wheels
    )
    have_cached_wheels = (
        not refresh_wheels
        and len(cached_wheels) == len(expected_wheels)
        and all(
            any(wheel.name.startswith(prefix) for wheel in cached_wheels)
            for prefix in expected_prefixes
        )
    )
    if not have_cached_wheels:
        for wheel in cached_wheels:
            wheel.unlink()
        run(
            [
                sys.executable,
                "-m",
                "pip",
                "download",
                *(["--quiet"] if quiet else []),
                "--dest",
                WHEELS,
                "--only-binary=:all:",
                "--no-deps",
                "--platform",
                "win_amd64",
                "--implementation",
                "cp",
                "--python-version",
                "3.13",
                "--abi",
                "cp313",
                *expected_wheels,
            ],
            quiet=quiet,
        )
    for wheel in sorted(WHEELS.glob("*.whl")):
        extract_wheel(wheel, site)
    removed_video = remove_opencv_video_runtime(site)
    if not removed_video:
        raise SystemExit("The OpenCV wheel did not contain its expected video runtime.")

    copy_package(NKCOLOR / "src" / "nkcolor", site / "nkcolor")
    copy_package(WEBUI / "src" / "nkcolor_webui", site / "nkcolor_webui")
    native_destination = site / "nkcolor" / "_native"
    native_destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        NKCOLOR_NATIVE / "target" / TARGET / "release" / "nkcolor_native.dll",
        native_destination / "nkcolor_native.dll",
    )
    shutil.copy2(NKSCAN / "nkscan.pyi", site / "nkscan.pyi")
    shutil.copy2(
        NKSCAN / "target" / TARGET / "release" / "nkscan.dll",
        site / "nkscan.pyd",
    )
    shutil.copy2(
        NKSCAN / "target" / TARGET / "release" / "nkscan.exe",
        binary / "nkscan.exe",
    )
    shutil.copy2(
        WEBUI
        / "packaging"
        / "windows-launcher"
        / "target"
        / TARGET
        / "release"
        / "nkcolor-server.exe",
        OUTPUT / "nkcolor-server.exe",
    )
    shutil.copy2(WEBUI / "packaging" / "standalone_entry.py", runtime / "server.py")
    if trace:
        entry = runtime / "server.py"
        entry.write_text(
            'import os\n\nos.environ.setdefault("NKCOLOR_TRACE", "1")\n' + entry.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    shutil.copy2(WEBUI / "packaging" / "README-windows-test.txt", OUTPUT / "README.txt")
    shutil.copy2(WEBUI / "THIRD_PARTY.md", OUTPUT / "THIRD_PARTY.md")
    for dll in runtime.glob("vcruntime*.dll"):
        shutil.copy2(dll, OUTPUT / dll.name)
        shutil.copy2(dll, binary / dll.name)

    archive = WEBUI / "dist" / f"nkcolor-server-windows-x86_64-{suffix}.zip"
    if archive.exists():
        archive.unlink()
    archive = Path(shutil.make_archive(str(archive.with_suffix("")), "zip", root_dir=OUTPUT))
    digest = sha256(archive)
    checksum = archive.with_suffix(archive.suffix + ".sha256")
    checksum.write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    executable = OUTPUT / "nkcolor-server.exe"
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)

    payload = BUILD / "windows-payload.zip"
    make_payload(OUTPUT, payload)
    payload_digest = sha256(payload)
    onefile_target = WEBUI / "packaging" / "windows-onefile" / "target"
    onefile_environment = environment.copy()
    onefile_environment.update(
        {
            "NKCOLOR_PAYLOAD_ZIP": str(payload.resolve()),
            "NKCOLOR_PAYLOAD_SHA256": payload_digest,
            "CARGO_TARGET_DIR": str(onefile_target),
            "RUSTFLAGS": (
                onefile_environment.get("RUSTFLAGS", "")
                + " -C target-feature=+crt-static"
            ).strip(),
        }
    )
    run(
        cargo_cmd,
        cwd=WEBUI / "packaging" / "windows-onefile",
        env=onefile_environment,
        quiet=quiet,
    )
    onefile = WEBUI / "dist" / f"nkcolor-server-windows-x86_64-{suffix}.exe"
    shutil.copy2(
        onefile_target
        / TARGET
        / "release"
        / "nkcolor-server-windows.exe",
        onefile,
    )
    onefile_digest = sha256(onefile)
    onefile.with_suffix(onefile.suffix + ".sha256").write_text(
        f"{onefile_digest}  {onefile.name}\n", encoding="utf-8"
    )
    print(f"Windows executable: {executable}")
    print(f"Windows package:    {archive}")
    print(f"SHA-256:            {digest}")
    print(f"Single executable:  {onefile}")
    print(f"SHA-256:            {onefile_digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
