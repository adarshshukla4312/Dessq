"""Repository hygiene checks run locally and in CI.

Validates:
- No tracked .env or private key files (only .env.example allowed)
- No accidental leaked API keys/tokens in tracked text files
- No leftover Render deployment files
- Well-formed XML in assets/readme/*.svg
- All relative README image references resolve on disk
- frontend/nginx.conf keeps no-store caching and microphone permissions
- docker-compose.prod.yml uses prebuilt images only (no build: blocks)
"""

from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_FILES = {"render.yaml", "DEPLOY_RENDER.md"}

SECRET_PATTERNS = [
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("langsmith_key", re.compile(r"\blsv2_(?:pt|sk)_[A-Za-z0-9_]{16,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_like_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{24,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("nace_live_key", re.compile(r"\bnace_sk_[A-Za-z0-9]{24,}\b")),
]

TEXT_EXTENSIONS = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".json",
    ".yml",
    ".yaml",
    ".toml",
    ".md",
    ".sql",
    ".sh",
    ".conf",
    ".css",
    ".html",
    ".svg",
    ".example",
}

SCAN_ALLOW_FILES = {
    "tests/test_observability.py",
}


def tracked_files() -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def main() -> int:
    errors: list[str] = []
    files = tracked_files()
    file_set = set(files)

    # 1. Forbidden files / tracked secrets
    for rel in files:
        name = Path(rel).name
        if rel in FORBIDDEN_FILES:
            errors.append(f"Forbidden file tracked: {rel}")
        if (name == ".env" or name.startswith(".env.")) and name != ".env.example":
            errors.append(f"Secret env file tracked: {rel}")
        if name.endswith((".pem", ".key", ".p12", ".pfx")):
            errors.append(f"Key/certificate file tracked: {rel}")

    # 2. Secret scan across tracked text files
    for rel in files:
        if rel in SCAN_ALLOW_FILES:
            continue
        p = ROOT / rel
        if not p.is_file():
            continue
        if p.suffix.lower() not in TEXT_EXTENSIONS and p.name not in {"Dockerfile", ".dockerignore", ".gitignore"}:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            errors.append(f"Could not read {rel}: {exc}")
            continue
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                errors.append(f"Possible secret ({label}) found in {rel}")

    # 3. Validate SVG XML under assets/readme/
    svg_paths = sorted((ROOT / "assets" / "readme").glob("*.svg"))
    if not svg_paths:
        errors.append("No SVG files found in assets/readme/")
    for svg in svg_paths:
        try:
            ET.parse(svg)
        except ET.ParseError as exc:
            errors.append(f"Invalid SVG XML in {svg.relative_to(ROOT)}: {exc}")

    # 4. Verify README relative image links
    readme = ROOT / "README.md"
    if not readme.is_file():
        errors.append("README.md is missing")
    else:
        content = readme.read_text(encoding="utf-8")
        refs = sorted(set(re.findall(r'(?:src|srcset)="\.\/([^"]+)"', content)))
        for ref in refs:
            if not (ROOT / ref).is_file():
                errors.append(f"README broken local asset reference: ./{ref}")

    # 5. Verify nginx no-cache and microphone header policy
    nginx_conf = ROOT / "frontend" / "nginx.conf"
    if nginx_conf.is_file():
        ng = nginx_conf.read_text(encoding="utf-8")
        if "no-store" not in ng:
            errors.append("frontend/nginx.conf is missing Cache-Control no-store")
        if "immutable" in ng:
            errors.append("frontend/nginx.conf must not set immutable caching")
        if "microphone=(self)" not in ng:
            errors.append("frontend/nginx.conf is missing Permissions-Policy microphone=(self)")
    else:
        errors.append("frontend/nginx.conf is missing")

    # 6. Verify production compose uses prebuilt images only
    prod_compose = ROOT / "docker-compose.prod.yml"
    if prod_compose.is_file():
        pc = prod_compose.read_text(encoding="utf-8")
        if re.search(r"^\s+build:", pc, flags=re.MULTILINE):
            errors.append("docker-compose.prod.yml must use prebuilt images (found build: block)")
        if "ghcr.io/" not in pc:
            errors.append("docker-compose.prod.yml must reference ghcr.io images")
    else:
        errors.append("docker-compose.prod.yml is missing")

    if errors:
        print("HYGIENE CHECK FAILED:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(f"HYGIENE_OK (tracked={len(files)}, svgs={len(svg_paths)}, checked_files_in_repo={len(file_set)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
