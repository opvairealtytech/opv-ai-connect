"""Resolve declared dependencies with pip, independent of installed packages."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements.lock"


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def resolve() -> dict[str, str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    requirements = project["dependencies"] + project["optional-dependencies"]["dev"]
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "report.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--dry-run",
                "--ignore-installed",
                "--only-binary=:all:",
                "--quiet",
                "--report",
                str(report),
                "--constraint",
                str(LOCK),
                *requirements,
            ],
            check=True,
        )
        packages = json.loads(report.read_text("utf-8"))["install"]
    return {
        normalize(item["metadata"]["name"]): item["metadata"]["version"]
        for item in packages
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    pins: dict[str, str] = {}
    for line in LOCK.read_text("utf-8").splitlines():
        match = re.fullmatch(r"([\w.-]+)==([\w.+!-]+)", line)
        if not match or normalize(match[1]) in pins:
            raise SystemExit(f"Expected a unique exact pin, got {line!r}")
        pins[normalize(match[1])] = match[2]

    required = resolve()
    if args.write:
        # Include dependencies conditional on Windows, such as colorama.
        if sys.platform != "win32":
            raise SystemExit("Regenerate on Windows and verify on both CI platforms.")
        content = "".join(f"{k}=={v}\n" for k, v in sorted(required.items()))
        LOCK.write_text(content, encoding="utf-8", newline="\n")
        return

    missing = sorted(f"{k}=={v}" for k, v in required.items() if pins.get(k) != v)
    if missing:
        raise SystemExit("Missing or incorrect pins: " + ", ".join(missing))
    if sys.platform == "win32" and (unused := pins.keys() - required.keys()):
        raise SystemExit("Unused pins: " + ", ".join(sorted(unused)))
    print(f"Verified {len(required)} required packages against {len(pins)} pins.")


if __name__ == "__main__":
    main()
