#!/usr/bin/env python3
"""
Delete files older than X minutes across multiple folders, recurse into subfolders,
and remove empty folders. Config is read from `.env`.

.env example:

FOLDERS_TO_CHECK=C:\temp,D:\logs
MINUTES_THRESHOLD=30
NEEDS_CONFIRM=true
LOG_FOLDER=./logs
"""

import os
import time
from pathlib import Path
from typing import List, Tuple
from dotenv import load_dotenv

# ---------------------- LOAD CONFIG ----------------------
load_dotenv()  # reads .env in current working directory

# Folders: comma-separated list of paths
folders_to_check = [
    p.strip() for p in os.getenv("FOLDERS_TO_CHECK", r"C:\temp").split(",") if p.strip()
]

minutes_threshold = float(os.getenv("MINUTES_THRESHOLD", "30"))
needsConfirm = os.getenv("NEEDS_CONFIRM", "true").lower() in ("1", "true", "yes", "y")
log_folder = os.getenv("LOG_FOLDER", "./logs")
# ---------------------------------------------------------

FileRow = Tuple[Path, Path, Path, float, int]

def gather_old_files(root: Path, minutes_threshold: float) -> List[FileRow]:
    now = time.time()
    cutoff_secs = minutes_threshold * 60.0
    candidates: List[FileRow] = []

    for dirpath, _, filenames in os.walk(root, topdown=True, followlinks=False):
        folder = Path(dirpath)
        for name in filenames:
            fp = folder / name
            try:
                st = fp.stat()
            except Exception as e:
                print(f"[WARN] Skipping (stat failed): {fp} ({e})")
                continue
            age_secs = now - st.st_mtime
            if age_secs >= cutoff_secs:
                age_min = int(age_secs // 60)
                candidates.append((folder, Path(name), fp, st.st_size, age_min))
    return candidates

def format_plan(files: List[FileRow]) -> str:
    if not files:
        return "No files meet the age threshold. Nothing to delete.\n"
    lines = []
    lines.append("\nFiles scheduled for deletion:")
    lines.append("-" * 72)
    for folder, name, full, size_b, age_min in files:
        lines.append(
            f"[FILE] Folder: {folder}\n"
            f"       Name: {name}\n"
            f"       Age:  {age_min} min\n"
            f"       Size: {size_b} bytes\n"
            f"       Path: {full}\n"
        )
    lines.append("-" * 72)
    lines.append(f"Total files: {len(files)}")
    lines.append("")  # trailing newline
    return "\n".join(lines)

def delete_files(files: List[FileRow]) -> int:
    deleted = 0
    for _, _, full, _, _ in files:
        try:
            full.unlink()
            deleted += 1
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"[ERROR] Failed to delete: {full} ({e})")
    return deleted

def find_empty_dirs(root: Path) -> List[Path]:
    empty_dirs = []
    for dirpath, _, _ in os.walk(root, topdown=False, followlinks=False):
        folder = Path(dirpath)
        try:
            if not any(folder.iterdir()):
                empty_dirs.append(folder)
        except Exception as e:
            print(f"[WARN] Could not inspect folder {folder}: {e}")
    return empty_dirs

def format_empty_dirs(empties: List[Path], header: str) -> str:
    if not empties:
        return ""
    lines = [f"\n{header}"]
    for d in empties:
        lines.append(f"[DIR] {d}")
    return "\n".join(lines) + "\n"

def remove_empty_dirs(empty_dirs: List[Path]) -> int:
    removed = 0
    for d in empty_dirs:
        try:
            d.rmdir()
            removed += 1
        except OSError:
            pass
        except Exception as e:
            print(f"[ERROR] Failed to remove folder {d}: {e}")
    return removed

def ensure_log_dir(path_str: str) -> Path:
    p = Path(path_str)
    p.mkdir(parents=True, exist_ok=True)
    return p

def timestamp_filename() -> str:
    return time.strftime("%Y-%m-%d_%H-%M-%S") + ".log"

def write_log_if_deletion(log_text: str):
    log_dir = ensure_log_dir(log_folder)
    log_path = log_dir / timestamp_filename()
    try:
        log_path.write_text(log_text, encoding="utf-8")
        print(f"\n[LOG] Wrote log: {log_path}")
    except Exception as e:
        print(f"[ERROR] Could not write log to {log_path}: {e}")

def main():
    paths = [Path(p) for p in folders_to_check]

    all_files: List[FileRow] = []
    for folder in paths:
        if not folder.exists() or not folder.is_dir():
            print(f"[WARN] Folder does not exist or is not a directory: {folder}")
            continue
        all_files.extend(gather_old_files(folder, minutes_threshold))

    plan_text = format_plan(all_files)
    print(plan_text, end="")

    if not all_files:
        for folder in paths:
            empties = find_empty_dirs(folder)
            if empties:
                ed_text = format_empty_dirs(empties, "Empty folders scheduled for deletion:")
                print(ed_text, end="")
                removed = remove_empty_dirs(empties)
                print(f"Removed empty folders: {removed}")
        return

    proceed = True
    if needsConfirm:
        resp = input("\nProceed to delete ALL files listed above? [y/N]: ").strip().lower()
        proceed = resp in ("y", "yes")

    if not proceed:
        print("Aborted. No files deleted.")
        return

    deleted_files = delete_files(all_files)
    result_text = f"\nDeleted files: {deleted_files} / {len(all_files)}\n"
    print(result_text, end="")

    post_empty_summary = []
    for folder in paths:
        empties = find_empty_dirs(folder)
        if empties:
            ed_text = format_empty_dirs(empties, "Empty folders scheduled for deletion:")
            print(ed_text, end="")
            post_empty_summary.append(ed_text)
            removed_dirs = remove_empty_dirs(empties)
            rd_text = f"Removed empty folders: {removed_dirs}\n"
            print(rd_text, end="")
            post_empty_summary.append(rd_text)
        else:
            no_text = f"No empty folders in {folder}\n"
            print(no_text, end="")
            post_empty_summary.append(no_text)

    full_log_text = plan_text + result_text + "".join(post_empty_summary)
    write_log_if_deletion(full_log_text)

if __name__ == "__main__":
    main()
