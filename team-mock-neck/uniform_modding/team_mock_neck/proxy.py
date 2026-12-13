"""Compile the standalone Team Mock Neck DirectInput proxy."""

from pathlib import Path
import subprocess


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]


def build_proxy(output, compiler="g++"):
    subprocess.run([
        compiler, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-shared",
        "-static", "-static-libgcc", "-static-libstdc++", "-Wl,--no-insert-timestamp",
        "-Wl,--nxcompat,--dynamicbase,--high-entropy-va", "-Wl,--image-base,0x29ec40000",
        "-D_WIN32_WINNT=0x0A00", "-o", str(output), str(HERE / "proxy.cpp"), "-lbcrypt", "-lgdi32",
    ], check=True)


if __name__ == "__main__":
    build_proxy(HERE / "team-runtime.dll")
