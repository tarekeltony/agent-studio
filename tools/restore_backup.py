"""Rebuild Agent Studio's data folder from one backup folder (12-Nov-2026, for a new or repaired computer; see RESTORE.md).

usage: python tools/restore_backup.py <backup folder> [<data folder>]
The data folder defaults to %LOCALAPPDATA%\\AgentStudio\\data. It must not exist or be empty: close Agent Studio first;
if the app already made a new empty data folder, rename it before running this. Every file is checked against the
backup's manifest before it is written (backup.restore_full); nothing is written into a folder that holds data.
"""
import json
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    src = Path(argv[0]).resolve()
    dst = Path(argv[1]) if len(argv) > 1 else Path(os.environ["LOCALAPPDATA"]) / "AgentStudio" / "data"
    if not (src / "manifest.json").is_file():
        print(f"no manifest.json in {src}: not an Agent Studio backup folder")
        return 1
    if dst.exists() and any(dst.iterdir()):
        print(f"{dst} already holds files. Close Agent Studio and rename that folder first; nothing was changed.")
        return 1
    os.environ.setdefault("STUDIO_DATA", str(dst))
    from studio import backup
    out = backup.restore_full(src, dst)
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str)[:2000])
    print(f"restored into {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
