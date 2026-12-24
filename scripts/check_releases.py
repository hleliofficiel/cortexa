#!/usr/bin/env python3
"""Report upstream stable releases without changing the installation."""
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
SERVICES = (
    ('LibreChat', 'LibreChat-AI/LibreChat', 'registry.librechat.ai/librechat-ai/librechat'),
    ('LiteLLM', 'BerriAI/litellm', 'ghcr.io/berriai/litellm'),
    ('LibreChat Admin', 'LibreChat-AI/admin-panel', None),
)


def version(tag):
    match = re.fullmatch(r'v?(\d{1,5})\.(\d{1,5})\.(\d{1,5})', tag)
    return tuple(map(int, match.groups())) if match else None


def compare(pin, release):
    if release is None:
        return 'upstream has no release marked stable at this endpoint; keep existing pin'
    tag = release.get('tag_name')
    if release.get('prerelease') is not False or release.get('draft') is not False:
        raise ValueError('upstream release is not marked stable')
    if not isinstance(tag, str) or not version(tag) or not version(pin):
        raise ValueError('unexpected release tag format')
    if version(tag) > version(pin):
        return f'newer stable release {tag}; review release notes and stage new pins'
    if version(tag) < version(pin):
        return f'upstream stable release {tag} is older than checked-in pin; no downgrade'
    return f'upstream stable tag is {tag}'


def fetch_latest(repo):
    request = Request(f'https://api.github.com/repos/{repo}/releases/latest', headers={
        'Accept': 'application/vnd.github+json', 'User-Agent': 'Cortexa-Release-Check',
    })
    try:
        with urlopen(request, timeout=5) as response:
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError('upstream release response exceeds limit')
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError('unexpected upstream response')
            return payload
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def main():
    compose = (ROOT / 'docker-compose.yml').read_text()
    unknown = False
    for name, repo, image in SERVICES:
        # Native Admin is built from a pinned commit. The version label is next to that pin.
        pattern = r'# Native Admin release: (v[\d.]+)\b' if image is None else (
            r'(?m)^\s*image:\s*' + re.escape(image) + r':([^@\s]+)@sha256:[0-9a-f]{64}\s*$'
        )
        match = re.search(pattern, compose)
        pin = match.group(1) if match else ''
        try:
            if not version(pin):
                raise ValueError('could not read checked-in pin')
            status = compare(pin, fetch_latest(repo))
        except (URLError, TimeoutError, ValueError):
            status = 'could not verify upstream status; no changes made'
            unknown = True
        print(f'{name} [{pin or "unknown"}]: {status}\n  https://github.com/{repo}/releases')
    return 1 if unknown else 0


if __name__ == '__main__':
    sys.exit(main())
