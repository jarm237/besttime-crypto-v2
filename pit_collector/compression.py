"""Zstandard codec; production uses the Python package, offline CI may use zstd CLI."""
import shutil
import subprocess

try:
    import zstandard as zstd
except ImportError:
    zstd = None


def _cli(args: list[str], body: bytes) -> bytes:
    exe = shutil.which("zstd")
    if not exe:
        raise RuntimeError("Install Python package 'zstandard' (or zstd CLI for offline tests)")
    proc = subprocess.run([exe, *args], input=body, capture_output=True, check=True)
    return proc.stdout


def compress(data: bytes) -> bytes:
    if zstd is not None:
        return zstd.ZstdCompressor(level=3).compress(data)
    return _cli(["-3", "-q", "-c"], data)


def decompress(data: bytes) -> bytes:
    if zstd is not None:
        return zstd.ZstdDecompressor().decompress(data)
    return _cli(["-d", "-q", "-c"], data)
