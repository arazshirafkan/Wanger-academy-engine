"""Minimal command-line entry point."""

from wanger_academy_engine import __version__


def main() -> int:
    """Print the application name and version, then return a success status."""
    print(f"Wanger Academy Engine {__version__}")
    return 0
