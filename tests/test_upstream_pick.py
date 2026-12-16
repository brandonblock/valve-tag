"""The upstream-pick helper against offline fixture repositories: path and
content mapping, drop-surface classification, blob-honesty notes, the
dry-run patch, and the apply flow's gate discipline."""

import subprocess
import unittest
from collections.abc import Callable
from pathlib import Path

from tools.upstream_pick import (
    Verdict,
    classify,
    is_dropped,
    map_path,
    map_text,
    pick,
)

BASE_WIDGET = 'VALUE = 1\nNAME = "lanetag_klipper"\n'


def run(cwd: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return out.stdout.strip()


def make_repo(path: Path) -> Callable[..., str]:
    """An empty git repo with an identity; returns a commit() helper."""
    path.mkdir(parents=True)
    run(path, "init", "-q", "-b", "main")

    def commit(message: str) -> str:
        run(path, "add", "-A")
        run(
            path,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "-m",
            message,
        )
        return run(path, "rev-parse", "HEAD")

    return commit


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class MapTest(unittest.TestCase):
    def test_paths_and_content_map(self):
        self.assertEqual(
            map_path("python/lanetag/platforms/qidi.py"), "python/valvetag/platforms/qidi.py"
        )
        self.assertEqual(map_path("lanetag_klipper.cfg"), "valvetag.cfg")
        self.assertEqual(map_path("qidi/lanetag_klipper.py"), "qidi/valvetag.py")
        self.assertIn('NAME = "valvetag"', map_text(BASE_WIDGET))

    def test_map_preserves_wire_keys(self):
        # The lanetag_* lane_data keys, saved-variable keys and the log
        # channel are wire surface: no map rule may touch them.
        text = (
            'UID_KEY = "lanetag_uid"\nSAVE_VARIABLE VARIABLE=lanetag_slot1_spool\n'
            'logging.getLogger("lanetag")\nlanetag_pa_settings: dead but kept\n'
        )
        mapped = map_text(text)
        self.assertIn('"lanetag_uid"', mapped)
        self.assertIn("lanetag_slot1_spool", mapped)
        self.assertIn('getLogger("lanetag")', mapped)

    def test_dropped_surfaces(self):
        self.assertTrue(is_dropped("python/lanetag/qr.py"))
        self.assertTrue(is_dropped("klipper/install.sh"))
        self.assertTrue(is_dropped("python/lanetag/platforms/zmod.py"))
        # The kept platforms are not dropped surfaces.
        self.assertFalse(is_dropped("python/lanetag/platforms/klipper.py"))
        self.assertFalse(is_dropped("python/lanetag/platforms/qidi.py"))
        self.assertFalse(is_dropped("python/lanetag/__init__.py"))


class FixtureTest(unittest.TestCase):
    """Two fixture repositories: an upstream with the pre-rename layout and
    a fork clone holding the same content under the mapped paths."""

    def setUp(self):
        import tempfile

        self.dir = Path(tempfile.mkdtemp(prefix="upstream-pick-"))
        self.addCleanup(_rmtree, self.dir)
        upstream = self.dir / "upstream"
        ours = self.dir / "ours"
        upstream_commit = make_repo(upstream)
        write(upstream / "python/lanetag/widget.py", BASE_WIDGET)
        write(upstream / "lanetag_klipper.cfg", "[ff_nfc]\n")
        write(upstream / "python/lanetag/qr.py", "DEAD = True\n")
        self.base = upstream_commit("base")
        # The picked commit: changes widget.py, adds a helper, deletes qr.py.
        write(upstream / "python/lanetag/widget.py", 'VALUE = 2\nNAME = "lanetag_klipper"\n')
        write(upstream / "python/lanetag/widget_helper.py", "HELLO = 'from upstream'\n")
        (upstream / "python/lanetag/qr.py").unlink()
        self.commit = upstream_commit("upstream change")
        # The fork: upstream content under the mapped paths — i.e. what the
        # valvetag rename actually produced, so the incoming patch's remapped
        # context matches our files byte for byte. widget.py's blob differs
        # from upstream's (the rename), which the classify note must surface.
        commit = make_repo(ours)
        write(ours / "python/valvetag/widget.py", map_text(BASE_WIDGET))
        write(ours / "valvetag.cfg", "[ff_nfc]\n")
        commit("fork base")
        run(ours, "remote", "add", "upstream", str(upstream))
        run(ours, "fetch", "-q", "upstream")
        self.ours = ours

    def test_classify(self):
        verdicts = classify(
            self.ours,
            self.commit,
            ["python/lanetag/widget.py", "python/lanetag/widget_helper.py", "python/lanetag/qr.py"],
        )
        by_path = {v.upstream_path: v for v in verdicts}
        self.assertEqual(by_path["python/lanetag/widget.py"].action, "apply")
        # The fork's copy differs from upstream only by the rename map's
        # text substitutions — no annotations anywhere — so the divergence
        # is semantic-free and the note must say so.
        self.assertIn("annotations-only", by_path["python/lanetag/widget.py"].note)
        self.assertEqual(by_path["python/lanetag/widget_helper.py"].action, "new-review")
        self.assertEqual(by_path["python/lanetag/qr.py"].action, "skip-dropped")

    def test_classify_flags_semantic_divergence(self):
        # A fork-side edit that changes semantics (not just names/hints)
        # must surface as semantic divergence, not annotations-only.
        widget = self.dir / "ours" / "python/valvetag/widget.py"
        widget.write_text(map_text(BASE_WIDGET) + 'EXTRA = "fork-side"\n')
        run(self.ours, "add", "-A")
        run(
            self.ours,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "-m",
            "fork-side semantic change",
        )
        verdicts = classify(self.ours, self.commit, ["python/lanetag/widget.py"])
        self.assertIn("semantic divergence", verdicts[0].note)

    def test_pick_dry_run_writes_the_mapped_patch(self):
        self.assertFalse(pick(self.ours, self.commit, apply=False, gate=lambda: (0, "unused")))
        patch = (self.dir / "ours" / "out" / f"upstream-pick-{self.commit[:12]}.patch").read_text()
        self.assertIn("python/valvetag/widget.py", patch)
        self.assertIn("VALUE = 2", patch)
        self.assertNotIn("python/lanetag/", patch)

    def test_pick_apply_commits_only_on_a_green_gate(self):
        self.assertTrue(pick(self.ours, self.commit, apply=True, gate=lambda: (0, "green")))
        widget = (self.dir / "ours" / "python/valvetag/widget.py").read_text()
        self.assertIn("VALUE = 2", widget)
        message = run(self.ours, "log", "-1", "--format=%B")
        self.assertIn("Pick upstream", message)
        self.assertIn("Co-authored-by: ZCode", message)
        # No tracked file is left dirty, and the commit carries no out/.
        self.assertEqual(run(self.ours, "status", "--porcelain", "--untracked-files=no"), "")
        self.assertNotIn("out/", run(self.ours, "show", "--stat", "--format=", "HEAD"))
        # The new-file verdict blocked nothing here: --apply carries the
        # whole patch, and the new helper lands under the mapped path.
        self.assertTrue((self.dir / "ours" / "python/valvetag/widget_helper.py").exists())

    def test_pick_partial_apply_leaves_rej_files_out_of_the_commit(self):
        # A fork-side semantic change on the line the incoming hunk rewrites
        # makes the widget hunk fail; the helper addition still applies.
        # --reject lands the applicable hunk and leaves the failed one as a
        # .rej for hand porting, and the commit must not sweep the .rej (or
        # out/) in. A fork-side edit outside the hunk would leave the hunk
        # applying cleanly, with nothing to reject.
        widget = self.dir / "ours" / "python/valvetag/widget.py"
        widget.write_text(
            map_text(BASE_WIDGET).replace("VALUE = 1", "VALUE = 10") + 'EXTRA = "fork-side"\n'
        )
        run(self.ours, "add", "-A")
        run(
            self.ours,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "-m",
            "fork-side semantic change",
        )
        self.assertTrue(pick(self.ours, self.commit, apply=True, gate=lambda: (0, "green")))
        rej = list((self.dir / "ours").rglob("*.rej"))
        self.assertTrue(rej, "expected a .rej file for the failed hunk")
        self.assertIn('EXTRA = "fork-side"', widget.read_text())
        committed = run(self.ours, "show", "--stat", "--format=", "HEAD")
        self.assertNotIn(".rej", committed)
        self.assertNotIn("out/", committed)

    def test_pick_red_gate_leaves_changes_uncommitted(self):
        self.assertFalse(pick(self.ours, self.commit, apply=True, gate=lambda: (1, "boom")))
        widget = (self.dir / "ours" / "python/valvetag/widget.py").read_text()
        self.assertIn("VALUE = 2", widget)
        self.assertEqual(len(run(self.ours, "log", "--oneline").splitlines()), 1)
        self.assertNotEqual(run(self.ours, "status", "--porcelain"), "")

    def test_verdict_dataclass_shape(self):
        v = Verdict("a", "b", "apply", "note")
        expected = ("a", "b", "apply", "note")
        self.assertEqual((v.upstream_path, v.ours_path, v.action, v.note), expected)


def _rmtree(path: Path) -> None:
    import shutil

    shutil.rmtree(path, True)
