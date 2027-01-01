"""Say when an optional app (external-apps/*/app.json) has a newer stable release on PyPI than the one it pins.
Dependabot cannot: our locks are named requirements.lock. CI's audit job runs this, report only.

Exit 0, also when a version is newer (a ::warning:: line); exit 1 when a lookup failed."""
import json
import re
import sys
import urllib.request
from pathlib import Path

APPS = Path(__file__).resolve().parent.parent / "external-apps"


def version_key(version):
    """A stable version as numbers that compare, or None for a pre-release, a dev release or another form."""
    match = re.fullmatch(r"(\d+(?:\.\d+)*)(?:\.post(\d+))?", version)
    if not match:
        return None
    numbers = [int(part) for part in match.group(1).split(".")]
    while numbers and numbers[-1] == 0:      # 1.0 and 1.0.0 are the same release
        numbers.pop()
    return tuple(numbers), int(match.group(2) or -1)


def pypi(name):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=30) as answer:
        return json.load(answer)


def newest(releases):
    """The newest stable release that has a file which is not yanked. ValueError when there is none."""
    return max((version for version, files in releases.items()
                if version_key(version) and any(not f.get("yanked") for f in files)), key=version_key)


def main(apps=APPS, fetch=pypi):
    failed = False
    manifests = sorted(Path(apps).glob("*/app.json"))
    for manifest in manifests:
        app = manifest.parent.name
        try:
            name, pin = json.loads(manifest.read_text(encoding="utf-8"))["package"].split("==")
            latest = newest(fetch(name)["releases"])
            if version_key(latest) > version_key(pin):
                print(f"::warning::{app}: {name} {latest} is newer than the pinned {pin}")
            else:
                print(f"{app}: {name} {pin} is up to date")
        except Exception as error:      # every failure is reported: a silent one would read as "up to date"
            failed = True
            print(f"::warning::{app}: the version lookup failed: {type(error).__name__}: {error}")
    if not manifests:
        print(f"::warning::no app.json found in {apps}")
    return 1 if failed or not manifests else 0


if __name__ == "__main__":
    sys.exit(main())
