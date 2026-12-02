#!/usr/bin/env python3
"""Lockfile-only fix for RustSec advisories and yanked crates, for rustsec-autofix.yml.

Usage: rustsec_autofix.py <out_dir>

For each workspace lockfile it runs `cargo audit`, then
`cargo update -p <crate>@<locked version> --recursive` for every vulnerable, unsound or yanked
crate, then audits again. Renovate cannot do this: its OSV alerts cover direct deps only,
and a crate pinned only in a lockfile waits for the weekly lockFileMaintenance. A yank
matters because deny.toml sets `yanked = "deny"`, so one turns every PR red.

Only the root `Cargo.lock` is in the list. `fuzz/Cargo.lock` is gitignored, so a change
to it never reaches a PR.

`--recursive` is required. Without it, cargo silently skips a fixed version that needs a
newer locked dependency, and still exits 0 (url 2.5.9 and form_urlencoded 1.2.3).
An update can also move a later crate on the list. So the script skips a spec that is no
longer locked, and does not update it.

`cargo update -p` stays inside the semver ranges that Cargo.toml allows, so it never
edits a manifest. The script reports every advisory in the second audit as remaining and
never forces it. This includes an advisory whose fix needs a manifest change, and one that
the update itself brought in. The script restores a lockfile in which the update fixed
nothing, so such a lockfile never makes a PR.

Writes into <out_dir>: `body.md` (PR body) and `summary.json`
({"fixed": [...], "remaining": [...]}; a yank shows as `yanked:<crate>@<version>`). If an
advisory was fixed, it also writes `.changeset/<first advisory id>.md` in the repo. The name
is per advisory, so a later run never overwrites an unreleased fragment from an earlier one.
A yank alone writes no fragment, because it is no security fix.
"""

import json
import pathlib
import subprocess
import sys
import time
import tomllib
from typing import NoReturn

WORKSPACES = (pathlib.Path("."),)
CHANGESETS = pathlib.Path(".changeset")


def die(msg: str) -> NoReturn:
    sys.exit(f"rustsec_autofix: {msg}")


def audit(ws: pathlib.Path) -> list[dict]:
    """The vulnerable, unsound and yanked crates of one lockfile. Unmaintained is ignored."""
    # cargo audit exits 1 when it finds something, so the exit code is no error signal.
    # A run that produced no JSON is one. The advisory-db fetch fails now and then,
    # so retry once before a scheduled run fails because of it.
    for attempt in (1, 2):
        proc = subprocess.run(
            ["cargo", "audit", "--json", "--file", str(ws / "Cargo.lock")],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            report = json.loads(proc.stdout)
            # A yanked entry has the same `package` shape, with `advisory: null`. An
            # unsound entry has an advisory, and a patched release often is in range.
            warnings = report["warnings"]
            return (
                report["vulnerabilities"]["list"]
                + warnings.get("unsound", [])
                + warnings.get("yanked", [])
            )
        except json.JSONDecodeError:
            if attempt == 1:
                time.sleep(30)
    die(f"cargo audit on {ws / 'Cargo.lock'} gave no JSON:\n{proc.stderr}")


def locked(ws: pathlib.Path) -> set[tuple[str, str]]:
    """The (name, version) pairs that a workspace's lockfile holds now."""
    lock = tomllib.loads((ws / "Cargo.lock").read_text())
    return {(p["name"], p["version"]) for p in lock.get("package", [])}


def new_versions(
    before: set[tuple[str, str]], after: set[tuple[str, str]], name: str
) -> str:
    """The versions of `name` that the update added, or "removed" if it added none."""
    # Only the new versions count. Another locked major of the same crate is not
    # what the old version moved to.
    added = sorted(v for n, v in after - before if n == name)
    return ", ".join(added) or "removed"


def ident(v: dict) -> str:
    """The advisory ID, or for a yank (no advisory) the crate and version it covers."""
    if v.get("advisory"):
        return v["advisory"]["id"]
    return f"yanked:{v['package']['name']}@{v['package']['version']}"


def is_yank(r: dict) -> bool:
    return r["id"].startswith("yanked:")


def row(ws: pathlib.Path, v: dict) -> dict:
    return {
        "workspace": str(ws),
        "id": ident(v),
        "crate": v["package"]["name"],
        "from": v["package"]["version"],
    }


def main() -> None:
    if len(sys.argv) != 2:
        die("usage: rustsec_autofix.py <out_dir>")
    out = pathlib.Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)

    fixed: list[dict] = []
    remaining: list[dict] = []
    for ws in WORKSPACES:
        original = (ws / "Cargo.lock").read_text()
        before = audit(ws)
        locked_before = locked(ws)
        for pkg in sorted(
            {(v["package"]["name"], v["package"]["version"]) for v in before}
        ):
            spec = f"{pkg[0]}@{pkg[1]}"
            # A recursive update of an earlier crate can move this one too. cargo then finds
            # no package to match the spec and fails, but nothing is wrong. So skip it.
            if pkg not in locked(ws):
                print(f"{spec} in {ws} already moved with an earlier update")
                continue
            upd = subprocess.run(
                [
                    "cargo",
                    "update",
                    "--manifest-path",
                    str(ws / "Cargo.toml"),
                    "-p",
                    spec,
                    "--recursive",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if upd.returncode != 0:
                print(
                    f"::warning::cargo update -p {spec} --recursive in {ws} failed:\n{upd.stderr}"
                )
        # Everything that the second audit finds is remaining. This includes an advisory
        # that the update brought in. A subtraction from the first audit would drop it.
        after = audit(ws)
        remaining += [row(ws, v) for v in after]
        after_ids = {ident(v) for v in after}
        locked_after = locked(ws)
        ws_fixed = 0
        for v in before:
            if ident(v) not in after_ids:
                r = row(ws, v)
                r["to"] = new_versions(locked_before, locked_after, r["crate"])
                fixed.append(r)
                ws_fixed += 1
        # An update can move a crate and still fix nothing, because the newer version is
        # also affected. Keep such a lockfile unchanged, so the workflow opens no PR for it.
        if not ws_fixed:
            (ws / "Cargo.lock").write_text(original)

    lines = [
        (
            "Automated by `rustsec-autofix.yml`. It ran `cargo update -p <crate>@<version> "
            "--recursive` for each RustSec advisory and yanked crate in `Cargo.lock`, so the "
            "crate's own dependencies can move too. Only the lockfile changed: no `Cargo.toml` "
            "edits, and every update stays within the semver ranges that the manifests allow."
        ),
        "",
        "| Advisory | Crate | From | To |",
        "|---|---|---|---|",
    ]
    for r in sorted(fixed, key=lambda r: r["id"]):
        if is_yank(r):
            what = "yanked"
        else:
            what = f"[{r['id']}](https://rustsec.org/advisories/{r['id']})"
        lines.append(f"| {what} | {r['crate']} | {r['from']} | {r['to']} |")
    if remaining:
        lines += [
            "",
            (
                "Still in `Cargo.lock` after the update (needs a manifest change, no "
                "newer release is in range, or the update brought it in):"
            ),
            "",
        ]
        lines += [
            f"- {r['id']}: {r['crate']} {r['from']}"
            for r in sorted(remaining, key=lambda r: r["id"])
        ]
    (out / "body.md").write_text("\n".join(lines) + "\n")

    advisories = [r for r in fixed if not is_yank(r)]
    if advisories:
        ids = sorted({r["id"] for r in advisories})
        crates = sorted({f"{r['crate']} {r['to']}" for r in advisories})
        # knope consumes every fragment at release, so the directory can be absent.
        # scripts/lint_changesets.sh requires a body of exactly one line.
        CHANGESETS.mkdir(exist_ok=True)
        (CHANGESETS / f"{ids[0].lower()}.md").write_text(
            "---\ndefault: security\n---\n\n"
            f"Update the lockfile ({', '.join(crates)}), which fixes {', '.join(ids)}.\n"
        )

    summary = {
        "fixed": sorted({r["id"] for r in fixed}),
        "remaining": sorted({r["id"] for r in remaining}),
    }
    (out / "summary.json").write_text(json.dumps(summary))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
