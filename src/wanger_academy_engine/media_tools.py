"""Find external media tools and prepare files that FFmpeg needs."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

FONTS = Path(__file__).resolve().parent / "fonts"


def extend_tool_path() -> None:
    """Look where installers put FFmpeg and eSpeak NG without changing PATH.

    The Windows eSpeak NG installer does not update PATH, and a window opened
    before a winget or Homebrew installation still has the earlier PATH.
    """
    if os.name == "nt":
        folders = [
            os.path.join(os.environ.get(name, ""), *parts)
            for name, parts in (
                ("ProgramFiles", ("eSpeak NG",)),
                ("ProgramFiles(x86)", ("eSpeak NG",)),
                ("LOCALAPPDATA", ("Microsoft", "WinGet", "Links")),
                ("ProgramFiles", ("ffmpeg", "bin")),
            )
            if os.environ.get(name)
        ]
        folders += ["C:\\ffmpeg\\bin", "C:\\ProgramData\\chocolatey\\bin"]
    else:
        folders = ["/opt/homebrew/bin", "/usr/local/bin"]
    current = os.environ.get("PATH", "").split(os.pathsep)
    # Homebrew's plain ffmpeg cannot draw text; the full build can, and it is
    # installed outside PATH.
    full = [
        folder
        for folder in (
            "/opt/homebrew/opt/ffmpeg-full/bin",
            "/usr/local/opt/ffmpeg-full/bin",
        )
        if os.path.isdir(folder) and folder not in current
    ]
    known = {os.path.normcase(item) for item in current}
    added = [
        folder
        for folder in folders
        if os.path.normcase(folder) not in known and os.path.isdir(folder)
    ]
    if added or full:
        os.environ["PATH"] = os.pathsep.join([*full, *filter(None, current), *added])


def ass_filter(workspace: str | Path) -> str:
    """Copy the bundled Persian font beside the ASS file and use it from there.

    A relative folder avoids escaping Windows drive letters, spaces, and
    non-ASCII user names inside an FFmpeg filter description.
    """
    target = Path(workspace) / "fonts"
    if not target.is_dir():
        target.mkdir()
        for font in FONTS.glob("*.ttf"):
            shutil.copyfile(font, target / font.name)
    return "ass=overlay.ass:fontsdir=fonts"


def ffmpeg_problems(executable: str | None = None) -> list[str]:
    """Return missing FFmpeg features that finished videos depend on."""
    executable = executable or shutil.which("ffmpeg")
    if not executable:
        return ["ffmpeg"]
    missing = []
    for kind, names in (
        ("-encoders", ("libx264", "aac", "mov_text")),
        ("-filters", ("ass", "xfade", "zoompan", "sidechaincompress", "ebur128")),
    ):
        try:
            listed = subprocess.run(
                [executable, "-hide_banner", kind],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return ["ffmpeg"]
        present = set(re.findall(r"^\s*[A-Z.|]{2,8}\s+(\S+)", listed, re.MULTILINE))
        missing += [name for name in names if name not in present]
    return missing
