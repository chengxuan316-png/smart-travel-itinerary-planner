"""Report reviewed record revisions from Git, without writing or approving data."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = "backend/app/tokyo.json"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True)


def revisions():
    old = {}
    for rev in git("rev-list", "--reverse", "--first-parent", "HEAD", "--", CATALOG).split():
        data = json.loads(git("show", rev + ":" + CATALOG))
        new = {r["id"]: r for r in (data if isinstance(data, list) else data["docs"])}
        for key in sorted(old.keys() | new.keys()):
            a, b = old.get(key, {}), new.get(key, {})
            if a == b:
                continue
            yield dict(commit=rev, id=key, action="remove" if not b else "update" if a else "add",
                       changed=sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k)),
                       previous_expiry=a.get("expires"), expires=b.get("expires"),
                       checked=b.get("checked"), source=(b or a).get("source"))
        old = new


if __name__ == "__main__":
    for event in revisions():
        print(json.dumps(event, ensure_ascii=False))
