"""Apply an upstream lanetag-klipper commit through the fork's rewrite map.

Usage (from the valve-tag clone):

    python3 tools/upstream_pick.py <upstream commit>           # dry run
    python3 tools/upstream_pick.py <upstream commit> --apply   # apply + gate + commit

The upstream commit reaches this tree as a patch, not a merge: every
touched path goes through PATH_MAP, every text line through CONTENT_MAP
(the same ordered map the valvetag rename used, so a rewritten context
matches our files). Files on surfaces the fork dropped are skipped and
reported; everything else is classified before anything applies:

    apply        the mapped path exists here; the mapped patch applies
    skip-dropped the file is on a dropped surface (or already gone here)
    new-review   upstream added the file; review it before applying
    review       mapped path missing here for no known reason

A dry run prints the classification and writes the mapped patch to
out/upstream-pick-<sha>.patch. --apply refuses on a dirty tree, applies
with --3way, runs the gate (make check), and only on a green gate
commits with provenance. A failed gate leaves the changes in the working
tree for hand work; nothing is committed red. Wire keys (lanetag_uid,
lanetag_name, lanetag_slot*, the lanetag log channel) are not in the map
and survive a pick untouched.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

UPSTREAM_REMOTE = "upstream"
UPSTREAM_URL = "https://github.com/DIEHARDave/lanetag-klipper"

# The ordered rewrite map from the valvetag rename: path rules first, then
# content rules. First match wins; outputs never re-match an input.
FULL_MAP: list[tuple[str, str]] = [
    ("python/lanetag/", "python/valvetag/"),
    ("qidi/lanetag_klipper.py", "qidi/valvetag.py"),
    ("qidi/lanetag-klipper.conf", "qidi/valvetag.conf"),
    ("qidi/99-lanetag-klipper.rules", "qidi/99-valvetag.rules"),
    ("qidi/lanetag-qidi-reconcile.service", "qidi/valvetag-qidi-reconcile.service"),
    ("lanetag_klipper.cfg", "valvetag.cfg"),
    ("from lanetag", "from valvetag"),
    ("import lanetag", "import valvetag"),
    ("LaneTag for Klipper", "valve-tag"),
    ("LANETAG_", "VALVETAG_"),
    ("lanetag_klipper", "valvetag"),
    ("lanetag-klipper", "valve-tag"),
]

# Surfaces the fork dropped: a commit touching only these is a no-op here.
DROPPED_SUFFIXES: tuple[str, ...] = (
    "python/lanetag/pressure_advance.py",
    "python/lanetag/qr.py",
    "python/lanetag/camera.py",
    "python/lanetag/beeper.py",
    "python/lanetag/remote.py",
    "python/lanetag/print_options.py",
    "python/lanetag/readers/fm175xx.py",
    "python/lanetag/transport/spidev_bus.py",
    "python/lanetag/decoders/crypto.py",
    "docs/remote-api.md",
    "docs/pressure-advance.md",
)
DROPPED_PREFIXES: tuple[str, ...] = ("klipper/",)


@dataclass
class Verdict:
    """What happens to one upstream-touched file."""

    upstream_path: str
    ours_path: str
    action: str  # apply | skip-dropped | new-review | review
    note: str


def map_path(path: str) -> str:
    for old, new in FULL_MAP:
        if old.endswith("/") and path.startswith(old):
            return new + path[len(old) :]
        if path == old or path.startswith(old):
            return path.replace(old, new, 1)
    return path


def is_dropped(path: str) -> bool:
    """A dropped surface, or an upstream vendor platform (this fork keeps
    only the klipper base and its own qidi extension of it)."""
    if path in DROPPED_SUFFIXES:
        return True
    if path.startswith("python/lanetag/platforms/"):
        return not path.endswith(("klipper.py", "qidi.py", "__init__.py"))
    return path.startswith(DROPPED_PREFIXES)


def map_text(text: str) -> str:
    for old, new in FULL_MAP:
        text = text.replace(old, new)
    return text


def git(repo: Path, *args: str) -> str:
    run = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )
    if run.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed:\n{run.stderr}")
    return run.stdout


def file_exists_in(repo: Path, rev_path: str) -> bool:
    """rev_path is <rev>:<path> as git cat-file takes it."""
    run = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "-e", rev_path],
        capture_output=True,
        text=True,
        check=False,
    )
    return run.returncode == 0


def tracked(repo: Path, path: str) -> bool:
    run = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--error-unmatch", path],
        capture_output=True,
        text=True,
        check=False,
    )
    return run.returncode == 0


def blob_sha(repo: Path, rev: str, path: str) -> str | None:
    """The blob sha of <rev>:<path>, or None when it does not exist."""
    run = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", f"{rev}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return run.stdout.strip() if run.returncode == 0 else None


def classify(repo: Path, commit: str, paths: list[str]) -> list[Verdict]:
    """Classify each upstream-touched path against our tree and the map.
    Blob comparison against the upstream parent decides verbatim from
    diverged, so a ledgered divergence in an exempt file is visible in
    the report instead of assumed away."""
    verdicts: list[Verdict] = []
    for path in paths:
        ours = map_path(path)
        upstream_deleted = file_exists_in(repo, f"{commit}~1:{path}") and not file_exists_in(
            repo, f"{commit}:{path}"
        )
        if is_dropped(path):
            verdicts.append(Verdict(path, ours, "skip-dropped", "dropped surface"))
            continue
        if not tracked(repo, ours):
            if file_exists_in(repo, f"{commit}~1:{path}"):
                note = "existed upstream, absent here: renamed beyond the map?"
                verdicts.append(Verdict(path, ours, "review", note))
            else:
                verdicts.append(Verdict(path, ours, "new-review", "upstream adds this file"))
            continue
        note = "mapped path tracked here"
        if upstream_deleted:
            note = "upstream deletes this file"
        elif blob_sha(repo, "HEAD", ours) == blob_sha(repo, f"{commit}~1", path):
            note = "our copy is verbatim upstream at the parent"
        else:
            note = "our copy diverged from upstream (check the ledger)"
        verdicts.append(Verdict(path, ours, "apply", note))
    return verdicts


def ensure_upstream(repo: Path, url: str) -> None:
    run = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", UPSTREAM_REMOTE],
        capture_output=True,
        text=True,
        check=False,
    )
    if run.returncode != 0:
        git(repo, "remote", "add", UPSTREAM_REMOTE, url)
    git(repo, "fetch", "--quiet", UPSTREAM_REMOTE)


def map_patch(diff: str) -> str:
    """The upstream diff with every line through the rewrite map."""
    return map_text(diff)


def pick(
    repo: Path,
    commit: str,
    apply: bool,
    gate: Callable[[], tuple[int, str]],
    upstream_url: str = UPSTREAM_URL,
) -> bool:
    """Dry-run or apply one upstream commit. Returns whether the pick is
    fully landed (only true for a successful --apply with a green gate)."""
    ensure_upstream(repo, upstream_url)
    commit = git(repo, "rev-parse", commit).strip()
    subject = git(repo, "log", "-1", "--format=%s", commit).strip()
    paths = git(repo, "diff", "--name-only", f"{commit}~1", commit).splitlines()
    if not paths:
        print(f"{commit[:12]} {subject!r}: no textual diff (a merge?), nothing to pick")
        return False

    verdicts = classify(repo, commit, paths)
    for v in verdicts:
        print(f"{v.action:13} {v.upstream_path} -> {v.ours_path}  ({v.note})")
    patch_paths = [v.upstream_path for v in verdicts if v.action in ("apply", "new-review")]
    if not patch_paths:
        print("nothing but dropped surfaces and reviews: record it in UPSTREAM.md's ledger")
        return False

    # Skipped files' hunks must not ride in the patch: the mapped paths of
    # dropped surfaces do not exist here, and apply would fail on them.
    diff = git(repo, "diff", f"{commit}~1", commit, "--", *patch_paths)
    mapped = map_patch(diff)
    patch_path = repo / "out" / f"upstream-pick-{commit[:12]}.patch"
    patch_path.parent.mkdir(exist_ok=True)
    patch_path.write_text(mapped, encoding="utf-8")
    print(f"mapped patch written to {patch_path}")

    if not apply:
        print("dry run: re-run with --apply to land it")
        return False

    # Untracked files (this tool's own patch under out/) are not dirt.
    if subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
        text=True,
    ).stdout.strip():
        raise SystemExit("--apply needs a tree with no uncommitted changes")
    run = subprocess.run(
        ["git", "-C", str(repo), "apply", "--3way", str(patch_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if run.returncode != 0:
        raise SystemExit(f"the mapped patch does not apply cleanly:\n{run.stdout}{run.stderr}")
    print("patch applied; running the gate")
    code, output = gate()
    if code != 0:
        print(
            f"gate FAILED ({code}); changes are in the working tree, nothing committed:\n{output}"
        )
        return False
    # The commit carries the pick's files, never this tool's patch under out/.
    git(repo, "add", "-A", "--", ".", ":(exclude)out")
    git(
        repo,
        "commit",
        "-m",
        f"Pick upstream {commit[:12]}: {subject}",
        "-m",
        f"Applied through the fork rewrite map (UPSTREAM.md).\n"
        f"Upstream commit {commit} from {UPSTREAM_URL}.",
        "-m",
        "Co-authored-by: ZCode (GLM) <noreply@zcode.dev>\n"
        f"(cherry picked from upstream commit {commit})",
    )
    print("picked and committed; the gate is green")
    return True


def main() -> int:
    doc = __doc__ or ""
    parser = argparse.ArgumentParser(description=doc.splitlines()[0])
    parser.add_argument("commit", help="an upstream commit-ish (sha, branch, tag)")
    parser.add_argument("--apply", action="store_true", help="apply, gate, and commit")
    parser.add_argument("--upstream", default=UPSTREAM_URL, help="upstream repository URL")
    parser.add_argument("--repo", default=".", help="the valve-tag clone (default: here)")
    args = parser.parse_args()
    repo = Path(args.repo).resolve()
    landed = pick(
        repo,
        args.commit,
        args.apply,
        gate=lambda: _gate(repo),
    )
    return 0 if landed or not args.apply else 1


def _gate(repo: Path) -> tuple[int, str]:
    run = subprocess.run(
        ["make", "check"], cwd=str(repo), capture_output=True, text=True, check=False
    )
    return run.returncode, run.stdout[-4000:] + run.stderr[-4000:]


if __name__ == "__main__":
    sys.exit(main())
