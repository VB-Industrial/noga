#!/usr/bin/env python3
"""Fetch exact upstream commits and compile their DSDL. Never opens CAN or flashes."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(destination):
    manifest = json.loads((ROOT / "docs/upstream.lock.json").read_text())
    destination.mkdir(parents=True, exist_ok=True)
    for entry in manifest["dependencies"]:
        if not entry.get("install"):
            continue
        path = destination / entry["name"]
        if not path.exists():
            subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
            subprocess.run(
                ["git", "-C", str(path), "remote", "add", "origin", entry["url"]], check=True
            )
            subprocess.run(
                ["git", "-C", str(path), "fetch", "--depth", "1", "origin", entry["sha"]],
                check=True,
            )
            subprocess.run(
                ["git", "-C", str(path), "checkout", "--detach", "FETCH_HEAD"], check=True
            )
        revision = subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
        ).strip()
        dirty = subprocess.check_output(
            ["git", "-C", str(path), "status", "--porcelain"], text=True
        )
        if revision != entry["sha"] or dirty:
            raise RuntimeError(
                f"{path}: exact clean pinned checkout required; files were not changed"
            )
        for file, expected in entry.get("files", {}).items():
            actual = hashlib.sha256((path / file).read_bytes()).hexdigest()
            if actual != expected:
                raise RuntimeError(f"{path / file}: SHA256 mismatch")
    import pycyphal.dsdl

    output = destination / "types"
    standard = destination / "public_regulated_data_types" / "uavcan"
    pycyphal.dsdl.compile(standard, output_directory=output)
    pycyphal.dsdl.compile(
        destination / "cyphal-types" / "voltbro",
        lookup_directories=[standard],
        output_directory=output,
        allow_unregulated_fixed_port_id=True,
    )
    print(f"Generated DSDL: {output}. Add this directory to PYTHONPATH.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=ROOT / ".upstream")
    prepare(parser.parse_args().destination.resolve())
