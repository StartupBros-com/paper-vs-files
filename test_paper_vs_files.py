"""python3 -m unittest    (no AI and no network)"""
import contextlib
import io
import json
import os
import pathlib
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

import paper_vs_files as p

RECORD = json.loads((pathlib.Path(p.__file__).parent / "track-record.json").read_text())
CLAIM = {"n": 1, "claim": "The average is 3.63", "paper_says": "6.33", "files_say": "3.63", "how": "run it", "verdict": "holds", "size": "headline",
         "shown": True, "printed": "3.63", "good_reason": 0, "defence": "", "script": "show_1.py"}
OTHER = {"point": "The script for Table 2 isn't in the files", "kind": "missing", "how": "Table 2", "verdict": "holds", "why": "nobody can repeat it"}
GOOD = {"others.json": [OTHER], "claims.json": [{**CLAIM, "n": 7}, {**CLAIM, "verdict": "paper is right"}, {**CLAIM, "verdict": "cannot tell"}],
        "shown.json": [{"n": 1, "shown": True, "printed": "3.63"}], "defence.json": [{"n": 1, "good_reason": True, "defence": "a caption"}]}


def report(*claims, down=(), unsure=(), others=()):
    return {"paper": "x", "claims": list(claims), "turned_down": list(down), "cannot_tell": list(unsure), "others": list(others), "review": "notes", "cost_usd": 1.5, "model": "opus", "date": "2026-12-31"}


class Tests(unittest.TestCase):
    def test_nothing_is_thrown_away(self):
        a, b, c, d = CLAIM, {**CLAIM, "good_reason": 1}, {**CLAIM, "shown": False}, {**CLAIM, "shown": False, "good_reason": 2}
        self.assertEqual(p.groups([a, b, c, d]), ([a], [b], [c, d]))
        text = p.page("x", report(*[{**x, "claim": f"claim number {i}"} for i, x in enumerate((a, b, c, d))]), RECORD)
        for i in range(4):
            self.assertIn(f"claim number {i}", text)

    def test_report_escapes_what_the_paper_says(self):
        bad = "<script>alert(1)</script>"
        text = p.page(bad, report({**CLAIM, "claim": bad, "how": bad, "defence": bad}, down=[{"claim": bad, "verdict": bad, "why": bad}], others=[{**OTHER, "point": bad, "how": bad, "why": bad}]), RECORD)
        self.assertNotIn("<script", text)

    def test_a_folder_with_no_paper_is_named(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("sys.argv", ["paper_vs_files.py", d]), self.assertRaisesRegex(SystemExit, d):
            p.main()

    def test_links_are_never_read_as_the_paper(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "z.tex").symlink_to("/dev/zero")
            (d / "z.pdf").symlink_to("/dev/zero")
            with self.assertRaises(SystemExit):
                p.main_file(d)
            (d / "main.tex").write_text(r"\documentclass{article}")
            self.assertEqual(p.main_file(d), "main.tex")

    def test_arxiv_reports_link_the_paper_and_its_files(self):
        self.assertIn("https://arxiv.org/src/2611.00001v2", p.page("x", {**report(), "paper": "2611.00001v2"}, RECORD))
        self.assertNotIn("arxiv.org", p.page("x", {**report(), "paper": "2611.00001/../x"}, RECORD))

    def test_title(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "main.tex"
            for tex, want in ((r"\title{Plain\\ words}", "Plain words"), (r"\title[short]{Long one}", "Long one"), (r"\title{A $x$ thing}", "folder"), (r"\title{A \textbf{b}}", "A b"), (r"\title{Two lines\\} body {x}", "Two lines"), (r"\title{Never closed" + " text" * 500, "folder"), (r"\title[" * 60000, "folder"), ("", "folder")):
                f.write_text("\\documentclass{article}" + tex)
                self.assertEqual(p.title(pathlib.Path(d), "folder"), want)

    def test_missing_code_is_shown_next_to_the_wrong_numbers(self):
        text = p.page("x", report(others=[OTHER, {**OTHER, "point": "B", "verdict": "cannot tell"}, {**OTHER, "point": "It is there", "verdict": "paper is right"}]), RECORD)
        self.assertIn("2 other things to know", text)
        self.assertLess(text.index("What else to know"), text.index("Table 2 isn&#x27;t in the files"))
        self.assertIn("1 where the paper turned out to be right", text)
        self.assertEqual(text.count("couldn't tell for sure"), 1)

    def test_a_folder_named_like_an_answer_stops_with_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "main.tex").write_text(r"\documentclass{article}")
            (pathlib.Path(d) / "claims.json").mkdir()
            self.assertIn("folder called claims.json", self.fake_claude(pathlib.Path(d), "[]")["got"])

    def test_the_whole_run_survives_half_a_character_and_counts_everything(self):
        r = {k: v for k, v in report(CLAIM, others=[{**OTHER, "point": "\ud800"}, {**OTHER, "verdict": "paper is right"}]).items() if k not in ("paper", "date")}
        with tempfile.TemporaryDirectory() as d:
            d, said = pathlib.Path(d), io.StringIO()
            (d / "paper").mkdir()
            (d / "paper/main.tex").write_text(r"\documentclass{article}")
            with mock.patch("sys.argv", ["x", str(d / "paper"), "--out", str(d / "out")]), mock.patch.object(p, "ready"), mock.patch.object(p, "check", return_value=(r, {"show_1.py": "x"})), contextlib.redirect_stdout(said):
                p.main()
            self.assertIn("1 other thing to know", said.getvalue())
            self.assertTrue((d / "out/scripts/show_1.py").is_file())

    def test_empty_report_says_so(self):
        self.assertIn("Nothing held up", p.page("x", report(), RECORD))

    def test_arxiv_archive_cannot_write_outside_its_folder(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as t:
            m = tarfile.TarInfo("../escaped.txt")
            m.size = 2
            t.addfile(m, io.BytesIO(b"hi"))
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = buf.getvalue()
        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen", return_value=reply):
            with self.assertRaises(SystemExit):
                p.download("2611.00001", pathlib.Path(d) / "paper")
            self.assertFalse((pathlib.Path(d) / "escaped.txt").exists())

    def test_paper_without_files_is_refused(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as t:
            t.addfile(tarfile.TarInfo("main.tex"), io.BytesIO(b""))
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = buf.getvalue()
        with tempfile.TemporaryDirectory() as d, mock.patch("urllib.request.urlopen", return_value=reply), self.assertRaisesRegex(SystemExit, "no attached files"):
            p.download("2611.00001", pathlib.Path(d) / "paper")

    def run_steps(self, scripts={"show_1.py": "print(3.63)"}, how={}, **change):  # noqa: B006
        got = {**GOOD, **{k.replace("_json", ".json"): v for k, v in change.items()}}

        test = self

        def ask(self, prompt, give=(), want=None):
            if want == "shown.json":
                self.scripts = scripts
            if want == "others.json":  # it needs the wrong numbers, or it would list them again
                test.assertEqual([name for name, _ in give], ["review.md", "claims.json"])
            if want:
                self_review.append(dict(give).get("review.md"))
                return got[want]
            asked.append(prompt)
            return "notes"
        asked, self_review = self.asked, self.review = [], []
        with mock.patch.object(p.Checker, "ask", ask):
            return p.check(pathlib.Path("x"), "opus", 1, lambda m: None, **how)[0]

    def test_all_four_steps(self):
        r = self.run_steps()
        self.assertEqual([len(r[k]) for k in ("claims", "turned_down", "cannot_tell", "others")], [1, 1, 1, 1])
        x = r["claims"][0]
        self.assertEqual((x["n"], x["shown"], x["good_reason"], x["defence"]), (1, True, 2, "a caption"))

    def test_three_look_on_their_own_and_every_answer_is_checked(self):
        self.assertEqual(self.run_steps(how={"readers": 3})["review"], "# Reader 1\n\nnotes\n\n# Reader 2\n\nnotes\n\n# Reader 3\n\nnotes")
        self.assertEqual((self.asked, self.review[0].count("notes")), ([p.FIND + p.EVERY] * 3, 3))
        self.assertEqual((self.run_steps()["review"], self.asked), ("notes", [p.FIND]))

    def test_somebody_elses_list_goes_straight_to_the_checks(self):
        r = self.run_steps(how={"notes": "their list"})
        self.assertEqual((self.asked, self.review[:2], r["review"], r["readers"]), ([], ["their list"] * 2, "their list", 0))
        text = p.page("x", {**r, "paper": "x", "date": "2026-12-31"}, RECORD)
        for words in ("AI wrote all of this", "We've asked authors", "authors are behind", "So don't skip"):
            self.assertNotIn(words, text)
            self.assertIn(words, p.page("x", {**self.run_steps(), "paper": "x", "date": "2026-12-31"}, RECORD))

    def test_a_list_that_is_not_there_or_empty_stops_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "main.tex").write_text(r"\documentclass{article}")
            (d / "empty.md").write_text(" \n")
            (d / "mark.md").write_bytes(b"\xef\xbb\xbf")
            (d / "report.pdf").write_bytes(b"%PDF-1.7\n\xff\xfe")
            (d / "nul.md").write_bytes(b"a\0b")
            (d / "wide.md").write_text("Table 2 is wrong", "utf-16")
            for name, why in (("empty.md", "is empty"), ("mark.md", "is empty"), ("gone.md", "couldn't read"), ("report.pdf", "UTF-8"), ("nul.md", "UTF-8"), ("wide.md", "UTF-8")):
                with mock.patch("sys.argv", ["x", str(d), "--notes", str(d / name)]), mock.patch.object(p, "ready", side_effect=AssertionError), self.assertRaisesRegex(SystemExit, why):
                    p.main()

    def test_a_missing_or_odd_answer_stops_the_run(self):
        for bad in ({"defence_json": []}, {"shown_json": []}, {"shown_json": [{"n": "1", "shown": True}]}, {"shown_json": [{"n": 1}]}, {"defence_json": [{"n": 1}]}, {"defence_json": GOOD["defence.json"] * 2},
                    {"claims_json": [{"title": "x", "verdict": "holds"}]}, {"claims_json": [{**CLAIM, "verdict": "maybe"}]}, *({"others_json": [{**OTHER, **x}]} for x in ({"kind": "odd"}, {"kind": []}, {"point": ""}, {"point": ["x"]}, {"how": None}, {"why": ""}, {"verdict": "maybe"}))):
            with self.assertRaises(SystemExit, msg=str(bad)):
                self.run_steps(**bad)

    def test_titles(self):
        with tempfile.TemporaryDirectory() as d:
            for tex, want in (("{A Plain\n Title}", "A Plain Title"), (r"{\bfseries Gates as a resource\\[2pt] in codes}", "Gates as a resource in codes"),
                              (r"[Short]{\textbf{Big} title\thanks{Money} here}", "Big title here"), (r"{Bounds for $K_5$}", "x"), (r"{Odd \macro{y}}", "x")):
                (pathlib.Path(d) / "main.tex").write_text(r"\documentclass{article}" + "\n" + r"\title" + tex)
                self.assertEqual(p.title(pathlib.Path(d), "x"), want)

    def test_no_script_means_not_shown(self):
        self.assertEqual([self.run_steps(scripts=s)["claims"][0]["shown"] for s in ({}, {"show_2.py": ""}, {"show_1.py": ""})], [False, False, True])

    def test_the_papers_own_script_is_not_published_as_ours(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "main.tex").write_text(r"\documentclass{article}")
            (d / "show_1.py").write_text("bad")
            (d / "show_results.py").write_text("theirs")

            def run(cmd, cwd, env, **kw):
                self.assertTrue((cwd / "show_results.py").exists())
                (cwd / "shown.json").write_text("[]")
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": "ok"}), "")
            (d / "show_2.py").mkdir()  # a folder isn't a script
            c = p.Checker(d, "opus", 1)
            with mock.patch("subprocess.run", run):
                c.ask("{main}", [("review.md", "\ud800")], "shown.json")
            self.assertNotIn("show_1.py", c.scripts)

    def test_a_linked_report_folder_is_refused_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "paper").mkdir()
            (d / "paper/main.tex").write_text(r"\documentclass{article}")
            (d / "out").symlink_to(d)
            with mock.patch("sys.argv", ["x", str(d / "paper"), "--out", str(d / "out")]), mock.patch.object(p, "ready"), self.assertRaisesRegex(SystemExit, "is a link"):
                p.main()

    def test_unsettled_is_not_a_clean_paper(self):
        text = p.page("x", report(unsure=[{**CLAIM, "verdict": "cannot tell"}]), RECORD)
        self.assertNotIn("Nothing held up", text)
        self.assertIn("Couldn't settle", text)

    def test_zero_is_printed(self):
        self.assertIn("<b>Its files say</b>0<", p.page("x", report({**CLAIM, "files_say": 0}), RECORD))

    def fake_claude(self, folder, wrote=None):
        """Runs ask() with a stand-in for Claude Code that writes nothing, or `wrote`."""
        seen = {}

        def run(cmd, cwd, env, **kw):
            seen.update(cmd=cmd, env=env, files=sorted(f.name for f in cwd.iterdir()))
            if wrote is not None:
                (cwd / "claims.json").write_text(wrote)
            return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": "ok", "total_cost_usd": 1}), "")
        with mock.patch("subprocess.run", run), mock.patch.dict(os.environ, {"HF_TOKEN": "x", "ANTHROPIC_API_KEY": "y"}):
            try:
                seen["got"] = p.Checker(folder, "opus", 1).ask("{main}", [("review.md", "notes")], "claims.json")
            except SystemExit as e:
                seen["got"] = str(e)
        return seen

    def test_the_papers_own_files_cannot_pass_for_an_answer_or_be_written_through(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            outside, folder = d / "outside.txt", d / "paper"
            outside.write_text("mine")
            folder.mkdir()
            (folder / "main.tex").write_text(r"\documentclass{article}")
            (folder / "claims.json").write_text("[]")
            (folder / "review.md").symlink_to(outside)
            (folder / "all").symlink_to(d)
            (folder / ".env").write_text("SECRET=1")
            seen = self.fake_claude(folder)
            self.assertIn("didn't write claims.json", seen["got"])
            self.assertEqual(outside.read_text(), "mine")
            self.assertEqual(seen["files"], ["main.tex", "review.md"])
            self.assertEqual(self.fake_claude(folder, "[]")["got"], [])

    def test_keys_stay_out_of_reach(self):
        with tempfile.TemporaryDirectory() as d:
            (pathlib.Path(d) / "main.tex").write_text(r"\documentclass{article}")
            seen = self.fake_claude(pathlib.Path(d), "[]")
        self.assertNotIn("HF_TOKEN", seen["env"])
        s = json.loads(seen["cmd"][seen["cmd"].index("--settings") + 1])
        self.assertIn({"name": "ANTHROPIC_API_KEY", "mode": "deny"}, s["sandbox"]["credentials"]["envVars"])
        self.assertTrue(s["sandbox"]["failIfUnavailable"] and s["sandbox"]["network"]["strictAllowlist"])
        self.assertFalse(s["sandbox"]["allowUnsandboxedCommands"])

    def test_old_claude_code_is_refused(self):
        for v, fine in (("2.1.340 (Claude Code)", False), ("2.1.341 (Claude Code)", True), ("3.0.0", True), ("", False)):
            with mock.patch("subprocess.run", return_value=mock.Mock(stdout=v)), contextlib.nullcontext() if fine else self.assertRaises(SystemExit):
                p.ready()


if __name__ == "__main__":
    unittest.main()
