"""Set KEY=<stdin> in an env file (mode 600) without the value touching argv or logs.
   python3 set_env.py media.env FORMATTER_MEDIA_TOKEN < value"""
import os, pathlib, sys

path, key = pathlib.Path(sys.argv[1]), sys.argv[2]
value = sys.stdin.read().strip()
if not value or "\n" in value:
    sys.exit(f"{key}: empty or multi-line value")
old = path.read_text().splitlines() if path.exists() else []
lines = [l for l in old if not l.startswith(key + "=")] + [f"{key}={value}"]
fd = os.open(path.with_suffix(".tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("\n".join(lines) + "\n")
os.replace(path.with_suffix(".tmp"), path)
print(f"{key} set in {path}")
