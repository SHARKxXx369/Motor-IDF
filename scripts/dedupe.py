#!/usr/bin/env python3
"""Cambia enlaces duros repetidos por enlaces simbólicos relativos (Android no admite duros)."""
import os, stat, sys

seen, saved = {}, 0
for d, dirs, files in os.walk(sys.argv[1]):
    dirs.sort()
    for f in sorted(files):
        p = os.path.join(d, f)
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink < 2:
            continue
        key = (st.st_dev, st.st_ino)
        if key in seen:
            os.unlink(p)
            os.symlink(os.path.relpath(seen[key], d), p)
            saved += st.st_size
        else:
            seen[key] = p
print(f"enlaces duros deduplicados: {saved // 1_000_000} MB")
