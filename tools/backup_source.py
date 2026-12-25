"""Make a verified zip of Claudia's source, for the ignored backups/ folder.

    python tools/backup_source.py [REVISION] [--out FOLDER] [--kind source|release]

Only files git tracks at that revision go in, so keys, state and logs cannot. The zip carries BACKUP_MANIFEST.json
(path, size and SHA-256 of every file). After writing, the zip is opened again, every path is checked, everything is
unpacked into a fresh temporary folder and compared with the manifest. An existing backup is never overwritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "BACKUP_MANIFEST.json"
MAX_TOTAL = 200_000_000


def git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


def tracked(rev: str) -> list[tuple[str, str, str]]:
    """(mode, blob id, path) of every file at that revision."""
    rows = []
    for raw in git("ls-tree", "-r", "-z", rev).split(b"\0"):
        if raw:
            meta, path = raw.split(b"\t", 1)
            mode, kind, blob = meta.decode().split()
            if kind != "blob" or mode == "120000":
                raise SystemExit(f"refusing to back up a link or submodule: {path.decode()}")
            rows.append((mode, blob, path.decode("utf-8")))
    return rows


def safe(name: str) -> bool:
    p = PurePosixPath(name)
    return not (p.is_absolute() or ".." in p.parts or "\\" in name or re.match(r"^[A-Za-z]:", name))


def verify(path: Path) -> int:
    """Unpack into a fresh folder and compare every file with the manifest. Returns the number of files."""
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
        if z.testzip():
            raise SystemExit("the zip is damaged")
        names = [i.filename for i in z.infolist()]
        if len(names) != len(set(n.lower() for n in names)) or not all(safe(n) for n in names):
            raise SystemExit("the zip holds an unsafe or duplicate path")
        if sum(i.file_size for i in z.infolist()) > MAX_TOTAL:
            raise SystemExit("the zip unpacks to a suspicious size")
        z.extractall(tmp)
        top = names[0].split("/", 1)[0]
        manifest = json.loads((Path(tmp) / top / MANIFEST).read_text(encoding="utf-8"))
        want = {f["path"]: f for f in manifest["files"]}
        have = {p.relative_to(Path(tmp) / top).as_posix() for p in (Path(tmp) / top).rglob("*") if p.is_file()} - {MANIFEST}
        if have != set(want):
            raise SystemExit("the unpacked files do not match the manifest")
        for rel, f in want.items():
            data = (Path(tmp) / top / rel).read_bytes()
            if len(data) != f["size"] or hashlib.sha256(data).hexdigest() != f["sha256"]:
                raise SystemExit(f"{rel} does not match the manifest")
        return len(want)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("revision", nargs="?", default="HEAD")
    ap.add_argument("--out", type=Path, default=ROOT / "backups")
    ap.add_argument("--kind", default="source", choices=["source", "release"])
    args = ap.parse_args(argv)
    commit = git("rev-parse", args.revision + "^{commit}").decode().strip()
    version = re.search(r'^version = "([^"]+)"', git("show", f"{commit}:pyproject.toml").decode(), re.M).group(1)
    top = f"Claudia-v{version}"
    out = args.out / f"{top}-{args.kind}-{commit[:7]}.zip"
    if out.exists():
        print(f"already there, checking it: {out.name}: {verify(out)} files verified")
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    crlf = (".bat", ".cmd")
    files, blobs = [], []
    for mode, blob, path in tracked(commit):
        data = git("cat-file", "blob", blob)
        if path.lower().endswith(crlf):                      # Windows needs these with CRLF line endings
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        files.append({"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "mode": mode})
        blobs.append((path, data, mode))
    manifest = {"program": "Claudia", "version": version, "kind": args.kind, "commit": commit,
                "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": files}
    tmp = out.with_suffix(".partial")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(f"{top}/{MANIFEST}", json.dumps(manifest, indent=1))
        for path, data, mode in blobs:
            info = zipfile.ZipInfo(f"{top}/{path}", datetime.now().timetuple()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if mode == "100755" else 0o644) << 16
            z.writestr(info, data)
    n = verify(tmp)
    tmp.rename(out)
    print(f"{out}\n{n} files, {out.stat().st_size:,} bytes, sha256 {hashlib.sha256(out.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
