#!/usr/bin/env python3
"""Does a paper match the files that came with it?

  paper_vs_files.py 2611.NNNNN         an arXiv paper, downloaded with its attached files
  paper_vs_files.py path/to/folder     your own draft: the .tex or .pdf, plus the code and data

Writes report.html and report.json. Needs Python 3.12+ and Claude Code, signed in (https://code.claude.com).
Your folder is copied first and never changed. Nothing is sent to the paper's authors.
"""
import argparse
import datetime
import html
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent

FIND = "Check the paper in this folder against its files."
EVERY = " List every problem you find, big or small."  # with more than one reader, as we tested it
RECALC = """{main} is a research paper. The other files here are the code, data and proofs that come with it. review.md is another reader's check of the paper against those files. That reader can be wrong.
Take only the claims in review.md that a number, a result or a conclusion printed in the paper is wrong. Leave out wording, missing files, how a check was described, references and style. If several notes are the same problem, make them one.
For each one, calculate it again yourself from the files, and look for a fair reading under which the paper is right. You may run programs that finish within 5 minutes. Then decide.

Write claims.json in this folder: a JSON list, one entry per claim, each
{{"claim": at most 40 words, "paper_says": the exact words or number and where, "files_say": the number you got, "how": the file and the calculation in at most 60 words, so somebody can repeat it, "verdict": "holds" | "paper is right" | "cannot tell", "size": "headline" if the abstract or the conclusion changes, else "smaller", "why": at most 40 words}}
An empty list is a fine answer."""
SHOW = """{main} is a research paper. The other files here are the code, data and proofs that come with it. claims.json lists places where another reader thinks the paper and its files don't match.
For each one, write a short Python script show_<n>.py (n is its number in the list) that reads only the paper's own files, works the number out again and prints two lines: what the paper says, and what the files give. Run it. If the claim can't be shown that way, or the script gives the paper's number, say so.

Write shown.json in this folder: a JSON list, one entry per claim, each
{{"n": its number, "shown": true | false, "printed": what the script printed, or why there is none, at most 60 words}}"""
AUTHOR = """{main} is a research paper. The other files here are the code, data and proofs that come with it. claims.json lists places where somebody says the paper is wrong.
You are on the authors' side. For each one, look for the best honest defence: a fair reading of the sentence, a definition or a caption elsewhere in the paper, a reason in the code. Check it against the paper and the files. Don't invent one.

Write defence.json in this folder: a JSON list, one entry per claim, each
{{"n": its number, "good_reason": true if a fair reader would say the paper is right as it stands, else false, "defence": the best defence in at most 40 words}}"""
OTHER = """{main} is a research paper. The other files here are the code, data and proofs that come with it. review.md is another reader's notes on the paper and those files. That reader can be wrong. claims.json lists the wrong numbers and results in those notes, which somebody else is already checking.
Take the other problems in review.md that matter to somebody who wants to rely on this paper or repeat it: something that's missing from the files, work that was done differently than the paper describes, or a claim that goes further than what the files show. Include results the reader couldn't check because their files aren't there. Leave out anything in claims.json, wording, typos, references and small packaging notes. If several notes are the same problem, make them one.
Check each one yourself in the paper and the files, and look for a fair reading under which the paper is right. You may run programs that finish within 5 minutes.

Write others.json in this folder: a JSON list, the most important first, one entry per problem, each
{{"point": the problem in at most 40 words, "kind": "missing" | "done differently" | "goes too far", "how": where in the paper and in which file to see it, at most 50 words, "verdict": "holds" | "paper is right" | "cannot tell", "why": at most 40 words}}
An empty list is a fine answer."""

TOOLS = "Bash,Read,Write,Edit,Glob,Grep"
OLDEST = (2, 1, 341)  # the first Claude Code that hides common sign-in files from sandboxed commands
ARXIV = r"\d{4}\.\d{4,5}(v\d+)?"
VERDICTS = ("holds", "paper is right", "cannot tell")
KINDS = {"missing": "Missing from the files", "done differently": "Done differently than the paper says", "goes too far": "Goes further than the files show"}

# What Claude Code gets from your environment: enough to start and sign in. Shell commands don't get the secret ones.
PASS = re.compile(r"PATH|HOME|USER|LOGNAME|SHELL|LANG|LC_\w+|TERM|TMPDIR|XDG_\w+|ANTHROPIC_\w+|AWS_\w+|GOOGLE_\w+|CLOUD_ML_REGION|CLAUDE_CONFIG_DIR|CLAUDE_CODE_OAUTH_TOKEN"
                  r"|CLAUDE_CODE_(?:USE|SKIP|CLIENT)_\w+|VERTEX_REGION_\w+|https?_proxy|no_proxy|HTTPS?_PROXY|NO_PROXY|NODE_EXTRA_CA_CERTS|SSL_CERT_FILE")
SECRET = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|HEADERS|CREDENTIAL")


def limits(work, env):
    """Shell commands can write only in the copied folder, can't reach the network and can't see your home folder, other temp files or keys.
    If that sandbox can't start, nothing runs."""
    temp = sorted({"/tmp", "/var/tmp", tempfile.gettempdir(), str(pathlib.Path(tempfile.gettempdir()).resolve())})
    return {"sandbox": {"enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
                        "network": {"allowedDomains": [], "strictAllowlist": True},
                        "filesystem": {"denyRead": temp, "allowRead": [str(work)]},
                        "credentials": {"envVars": [{"name": k, "mode": "deny"} for k in sorted(env) if SECRET.search(k)]}},
            "permissions": {"blockReadsOutsideWorkingDirectories": True}}


def stop(message):
    sys.exit(f"paper_vs_files: {message}")


def download(arxiv_id, dest):
    req = urllib.request.Request(f"https://arxiv.org/src/{arxiv_id}", headers={"User-Agent": "paper-vs-files"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read(200_000_001)
    except OSError as e:
        stop(f"couldn't download {arxiv_id} from arXiv ({e})")
    if len(raw) > 200_000_000:
        stop(f"{arxiv_id} is over 200 MB. Download it yourself and pass the folder.")
    try:
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            if sum(m.size for m in t) > 1_000_000_000:
                stop(f"{arxiv_id} unpacks to over 1 GB. Unpack it yourself and pass the folder.")
            t.extractall(dest, filter="data")
    except tarfile.FilterError as e:
        stop(f"{arxiv_id} has a file that would be unpacked somewhere unsafe ({e}). Unpack it yourself, look at it, and pass the folder.")
    except tarfile.TarError:
        stop(f"{arxiv_id} is a paper with no attached files, so there's nothing to check it against.")
    if not (dest / "anc").is_dir():
        stop(f"{arxiv_id} has no attached files on arXiv. If its code is somewhere else, put the paper and the code in one folder and pass that.")


def copy(src, dest):
    """A copy without links (they can point outside the folder), .env files or this tool's own old reports."""
    def skip(d, names):
        d = pathlib.Path(d)
        return [n for n in names if (d / n).is_symlink() or n in (".git", "node_modules", ".venv", "__pycache__") or n == ".env" or n.startswith(".env.")
                or ((d / n).is_dir() and (d / n / "report.html").is_file() and (d / n / "report.json").is_file())]
    links = [p for p in pathlib.Path(src).rglob("*") if p.is_symlink()]
    shutil.copytree(src, dest, ignore=skip)
    return [str(p.relative_to(src)) for p in links]


def main_file(folder):
    real = lambda kind: [f for f in folder.glob(kind) if f.is_file() and not f.is_symlink()]  # noqa: E731  a link could point at something endless
    tex = [f for f in real("*.tex") if "\\documentclass" in f.read_text(errors="replace")]
    found = sorted(tex, key=lambda f: (f.name != "main.tex", -f.stat().st_size)) or sorted(real("*.pdf"), key=lambda f: -f.stat().st_size)
    if not found:
        stop(f"there's no .tex or .pdf paper at the top of {folder}")
    return found[0].name


def title(folder, name):
    """The paper's own title with its simple formatting taken off, else the folder or arXiv number."""
    main = folder / main_file(folder)
    text = re.sub(r"(?<!\\)%.*", "", main.read_text(errors="replace")) if main.suffix == ".tex" else ""
    m = re.search(r"\\(?:icml|sn)?title\s{0,99}(?:\[[^\]]{0,500}\]\s{0,99})?\{", text)
    if not m:
        return name
    depth, rest = 1, text[m.end():m.end() + 1000]
    for brace in re.finditer(r"\\.|[{}]", rest, re.S):  # "\\." steps over \{ and \\ so only real braces count
        depth += {"{": 1, "}": -1}.get(brace[0], 0)
        if not depth:
            break
    else:
        return name
    t = rest[:brace.start()]
    t = re.sub(r"\\(?:thanks|footnote|vspace|hspace|fontsize|titlerunning|label)\*?\s*\{[^{}]*\}(?:\{[^{}]*\})?", " ", t)
    t = re.sub(r"\\\\(?:\s*\[[^\]]*\])?|~|\\(?:newline|linebreak|break)\b", " ", t)
    t = re.sub(r"\\(?:bfseries|bf|LARGE|Large|large|huge|Huge|sffamily|scshape|itshape|normalfont|centering|selectfont|textbf|textit|textrm|textsc|texttt|emph|mbox|boldmath|uppercase)\b\s*", "", t)
    t = re.sub(r"\s+", " ", re.sub(r"[{}]", "", t).replace("\\&", "&").replace("---", "\u2014").replace("--", "\u2013")).strip()
    return t if t and "\\" not in t and "$" not in t else name


def answers(found, want, n):
    """One entry for each complaint, in order, or stop. A missing answer must never read as a good one."""
    by = {x["n"]: x for x in found if type(x.get("n")) is int}
    if sorted(by) != list(range(1, n + 1)) or len(found) != n:
        stop(f"Claude didn't answer for every complaint in {want}, so this run can't be trusted. Run it again.")
    return [by[i] for i in range(1, n + 1)]


class Checker:
    def __init__(self, paper, model, minutes):
        self.paper, self.model, self.minutes, self.cost, self.scripts = paper, model, minutes, 0.0, {}
        self.env = {k: v for k, v in os.environ.items() if PASS.fullmatch(k)}

    def ask(self, prompt, give=(), want=None):
        """One fresh Claude on a fresh copy of the paper. Returns its answer, or the JSON list it wrote."""
        with tempfile.TemporaryDirectory(prefix="paper-vs-files-") as t:
            work = pathlib.Path(t).resolve() / "paper"
            copy(self.paper, work)
            text = prompt.format(main=main_file(work))
            for name, content in give:
                if (work / name).is_dir():
                    stop(f"the paper has a folder called {name}, a name this tool needs. Rename it.")
                (work / name).write_text(content, errors="replace")  # an AI can write half a character
            # the paper's own files must not pass for Claude's answer
            if want and (work / want).is_dir():
                stop(f"the paper has a folder called {want}, a name this tool needs. Rename it.")
            for old in [work / want] if want else []:
                old.unlink(missing_ok=True)
            for old in work.glob("show_*.py") if want == "shown.json" else []:
                if re.fullmatch(r"show_\d+\.py", old.name) and not old.is_dir():
                    old.unlink()
            cmd = ["claude", "-p", text, "--model", self.model, "--output-format", "json", "--restricted", "--strict-mcp-config", "--tools", TOOLS, "--allowedTools", TOOLS,
                   "--permission-mode", "dontAsk", "--settings", json.dumps(limits(work, self.env)), "--no-session-persistence"]
            try:
                r = subprocess.run(cmd, cwd=work, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=self.minutes * 60)
            except subprocess.TimeoutExpired:
                stop(f"a step took longer than {self.minutes} minutes. Try --minutes {self.minutes * 2}.")
            try:
                out = json.loads(r.stdout)
            except ValueError:
                stop(f"Claude Code stopped: {(r.stderr or r.stdout).strip()[-600:]}")
            self.cost += out.get("total_cost_usd") or 0
            if r.returncode or out.get("is_error"):
                stop(f"Claude Code stopped: {str(out.get('result'))[:600]}")
            if want is None:
                if not (out.get("result") or "").strip():
                    stop("Claude gave an empty answer, so this run can't be trusted. Run it again.")
                return out["result"]
            f = work / want
            if not f.is_file() or f.is_symlink():
                stop(f"Claude didn't write {want}, so this run can't be trusted. Run it again.")
            try:
                found = json.loads(f.read_text())
                assert isinstance(found, list) and all(isinstance(x, dict) for x in found)
            except (ValueError, AssertionError):
                stop(f"Claude wrote a {want} that can't be read. Run it again.")
            if want == "shown.json":
                self.scripts = {p.name: p.read_text(errors="replace") for p in work.glob("show_*.py") if p.is_file() and not p.is_symlink()}
            return found


def check(paper, model, minutes, say, readers=1, notes=None):
    c = Checker(paper, model, minutes)
    if notes:
        say("1 of 4  using your list instead of reading the paper")
        review = notes
    else:
        say("1 of 4  reading the paper next to its files" + (f", {readers} AIs on their own" if readers > 1 else ""))
        with ThreadPoolExecutor(readers) as ex:
            found = list(ex.map(lambda _: c.ask(FIND + EVERY if readers > 1 else FIND), range(readers)))
        review = "\n\n".join(f"# Reader {i}\n\n{x}" for i, x in enumerate(found, 1)) if readers > 1 else found[0]
    say("2 of 4  a second AI does the math again")
    claims = c.ask(RECALC, [("review.md", review)], "claims.json")
    if not all(x.get("claim") and x.get("verdict") in VERDICTS for x in claims):
        stop("Claude left something out of claims.json, so this run can't be trusted. Run it again.")
    holds = [{**x, "n": i + 1} for i, x in enumerate(x for x in claims if x["verdict"] == "holds")]
    say("3 of 4  checking what else the notes list")
    others = c.ask(OTHER, [("review.md", review), ("claims.json", json.dumps(claims, indent=1))], "others.json")
    if not all(all(isinstance(x.get(k), str) and x[k].strip() for k in ("point", "kind", "how", "verdict", "why")) and x["kind"] in KINDS and x["verdict"] in VERDICTS for x in others):
        stop("Claude left something out of others.json, so this run can't be trusted. Run it again.")
    if holds:
        given, n = [("claims.json", json.dumps(holds, indent=1))], len(holds)
        say(f"4 of 4  writing a script for each wrong number ({n}), then two more AIs argue the authors' side")
        shown = answers(c.ask(SHOW, given, "shown.json"), "shown.json", n)
        with ThreadPoolExecutor(2) as ex:
            sides = [answers(s, "defence.json", n) for s in ex.map(lambda _: c.ask(AUTHOR, given, "defence.json"), range(2))]
        for x, s, *d in zip(holds, shown, *sides):
            if type(s.get("shown")) is not bool or not all(type(y.get("good_reason")) is bool for y in d):
                stop("Claude left out a yes or no, so this run can't be trusted. Run it again.")
            x["script"] = f"show_{x['n']}.py" if f"show_{x['n']}.py" in c.scripts else None
            x["shown"], x["printed"] = s["shown"] and x["script"] is not None, s.get("printed") or ""
            x["good_reason"] = sum(y["good_reason"] for y in d)
            x["defence"] = next((y["defence"] for y in sorted(d, key=lambda y: not y["good_reason"]) if y.get("defence")), "")
    return {"claims": holds, "cannot_tell": [x for x in claims if x["verdict"] == "cannot tell"], "turned_down": [x for x in claims if x["verdict"] == "paper is right"],
            "others": others, "review": review, "readers": 0 if notes else readers, "cost_usd": round(c.cost, 2), "model": model}, {k: v for k, v in c.scripts.items() if any(k == x["script"] for x in holds)}


def groups(claims):
    """Nothing is thrown away. The last check only decides the order."""
    first = [x for x in claims if x["shown"] and not x["good_reason"]]
    reason = [x for x in claims if x["shown"] and x["good_reason"]]
    return first, reason, [x for x in claims if not x["shown"]]


CSS = """:root{color-scheme:light dark;--bg:#fbfaf7;--ink:#1d1c1a;--soft:#6b675f;--line:#dedad0;--card:#fff;--bad:#a3261b;--ok:#1d6b45}
@media(prefers-color-scheme:dark){:root{--bg:#171614;--ink:#eeebe4;--soft:#a39e93;--line:#38352f;--card:#201e1b;--bad:#ff9d90;--ok:#7fd3a6}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:17px/1.55 Georgia,serif}main{max-width:860px;margin:auto;padding:48px 20px 80px}
h1{font-size:34px;line-height:1.15;margin:0 0 8px}h2{font-size:22px;margin:48px 0 4px}p{margin:8px 0}.soft,small{color:var(--soft)}
article{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:20px;margin:16px 0}h3{font-size:18px;line-height:1.35;margin:0 0 14px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:16px}.two>div{border-top:3px solid var(--line);padding-top:8px;overflow-wrap:anywhere}.two>.files{border-color:var(--bad)}
.two b{display:block;font:600 13px/1.4 system-ui,sans-serif;color:var(--soft)}pre,code{font:13px/1.5 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere}
details{margin-top:12px}summary{cursor:pointer;color:var(--soft)}@media(max-width:560px){.two{grid-template-columns:1fr}main{padding-top:28px}h1{font-size:27px}}"""


def page(name, r, record):
    e = lambda x: html.escape("" if x is None else str(x))  # noqa: E731  everything below comes from a paper or an AI, so all of it is escaped
    first, reason, rest = groups(r["claims"])
    unsure = r["cannot_tell"]
    theirs = r.get("readers") == 0  # reports from before --notes don't say

    def card(x):
        more = "".join(f"<p><b>{t}</b> {e(v)}</p>" for t, v in (("How to check it:", x.get("how")), ("The authors' side:", x.get("defence")), ("What the script printed:", x.get("printed")),
                                                                ("The script:", x.get("script") and f"scripts/{x['script']}. AI wrote it, so read it first. Then copy it into the folder with the paper and its files, and run it there."), ("Why it's unclear:", x.get("why") if x["verdict"] == "cannot tell" else None)) if v)
        big = ' <span class="soft">(this one would change the abstract or the conclusion)</span>' if x.get("size") == "headline" else ""
        return (f'<article><h3>{e(x["claim"])}{big}</h3><div class="two"><div><b>The paper says</b>{e(x.get("paper_says"))}</div>'
                f'<div class="files"><b>Its files say</b>{e(x.get("files_say"))}</div></div><details><summary>Check it yourself</summary>{more}</details></article>')

    def section(title, note, xs):
        return f"<h2>{title}</h2><p class='soft'>{note}</p>" + "".join(map(card, xs)) if xs else ""

    def rate(k):
        t = record[k]
        if theirs:  # the answers we have are about complaints our own readers made
            return "The list came from somebody else, and we don't know how often authors agree with lists like that."
        return f"We've asked authors about {sum(t.values())} like this: {t['agreed']} agreed, {t['said_wrong']} said the AI was wrong, {t['still_checking']} still checking, {t['no_answer_yet']} with no answer yet."

    def other(x):
        return (f'<article><h3>{e(x["point"])}</h3><p class="soft">{KINDS[x["kind"]]}{". The AI that checked this couldn\'t tell for sure" if x["verdict"] == "cannot tell" else ""}.</p>'
                f'<details><summary>Check it yourself</summary><p><b>Where to look:</b> {e(x.get("how"))}</p><p><b>Why it matters:</b> {e(x.get("why"))}</p></details></article>')

    also = [x for x in r["others"] if x["verdict"] != "paper is right"]
    n = len(r["claims"])
    top = f"{n} place{'s' if n > 1 else ''} where the paper and its files don't seem to match." if n else "Nothing held up when the AI did the math again." if not unsure else "Nothing the AI could be sure of."
    if unsure:
        top += f" {len(unsure)} more it couldn't settle."
    if also:
        top += f" {len(also)} other thing{'s' if len(also) > 1 else ''} to know before you rely on it."
    is_id = re.fullmatch(ARXIV, r["paper"])
    source = f'<p class="soft">arXiv {r["paper"]}: <a href="https://arxiv.org/abs/{r["paper"]}">the paper</a> and <a href="https://arxiv.org/src/{r["paper"]}">its files</a> (a .tar.gz)</p>' if is_id else ""
    right = [(x["claim"], x.get("why")) for x in r["turned_down"]] + [(x["point"], x.get("why")) for x in r["others"] if x["verdict"] == "paper is right"]
    answered = "" if theirs else f" The authors' answers are as of {e(record['as_of'])}, about complaints from an earlier version of these steps that was partly run by hand. Only {e(record['authors'])} authors are behind the ones that agreed, and we picked what to ask about, so that's too few to trust yet."
    down = "".join(f"<li>{e(what)} <small>({e(why)})</small></li>" for what, why in right)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(name)}, checked against its files</title><style>{CSS}</style><main>
<h1>{e(name)}</h1><p>{top}</p>{source}
<p class="soft">{"The list of possible problems was made before this tool ran. AI checked it and wrote the rest," if theirs else "AI wrote all of this"} and it can be wrong. The authors know the paper best, so ask them before you repeat any of it.</p>
{section("Look at these first", "A script shows the difference, and two more AIs couldn't find a good reason for it. " + rate("kept"), first)}
{section("There may be a good reason", "A script shows the difference, but at least one AI thinks the authors may have a fair reason. " + rate("doubted") + (" Don't skip these." if theirs else " So don't skip these."), reason)}
{section("Not shown by a script", "The AI that did the math again thinks these are wrong, but a script didn't show it.", rest)}
{section("Couldn't settle", "The AI that did the math again couldn't tell who's right.", unsure)}
{"<h2>What else to know before you rely on it</h2><p class='soft'>These aren't wrong numbers. They're missing files, work that was done differently than the paper says, and claims that go further than the files. They come from the notes at the bottom, and another AI checked each one. We don't know yet how often authors agree with ones like these.</p>" + "".join(map(other, also)) if also else ""}
{f"<details><summary>{len(right)} where the paper turned out to be right</summary><ul>{down}</ul></details>" if down else ""}
<details><summary>{"The list these came from" if theirs else "The full notes these came from"}</summary><pre>{e(r["review"])}</pre></details>
<p class="soft"><small>{e(r["date"])}, {e(r["model"])}, about ${r["cost_usd"]:.2f} of AI at API prices.{answered}</small></p></main></html>"""


def ready():
    if sys.version_info < (3, 12):
        stop("this needs Python 3.12 or newer")
    try:
        v = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=60).stdout
    except FileNotFoundError:
        stop("Claude Code isn't installed. See https://code.claude.com")
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", v)
    if not m or tuple(map(int, m.groups())) < OLDEST:
        stop(f"this needs Claude Code {'.'.join(map(str, OLDEST))} or newer, because older ones let a paper's code read more of your files. Run: claude update")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paper", help="an arXiv number, or a folder with the paper and its files")
    ap.add_argument("--out", type=pathlib.Path, help="where the report goes (default: ./report-<name>)")
    ap.add_argument("--model", default="opus", help="which Claude to use (default: opus)")
    look = ap.add_mutually_exclusive_group()
    look.add_argument("--readers", type=int, default=1, choices=range(1, 6), metavar="N", help="how many AIs look for problems, each on its own, before the checks (default: 1). 3 found a bit more than 1 when we tried it, for about 3 times the money")
    look.add_argument("--notes", type=pathlib.Path, help="a text file with possible problems from somebody else, like another tool's report. The checks run on that, and nobody looks for more")
    ap.add_argument("--minutes", type=int, default=45, help="longest one step may take (default: 45)")
    a = ap.parse_args()
    folder = pathlib.Path(a.paper).expanduser()
    is_id = re.fullmatch(ARXIV, a.paper)
    if not is_id and not folder.is_dir():
        stop(f"{a.paper} isn't a folder or an arXiv number like 2611.NNNNN")
    if not is_id:
        main_file(folder)  # stop here, with the folder they typed, if there's no paper in it
    notes = None
    if a.notes:
        try:
            notes = pathlib.Path(os.path.expanduser(a.notes)).read_text("utf-8-sig").strip()
        except OSError as e:
            stop(f"couldn't read {a.notes}: {e.strerror}")
        except UnicodeDecodeError:
            notes = "\0"
        if "\0" in notes:
            stop(f"{a.notes} isn't UTF-8 text. Save it as plain text in UTF-8 first.")
        if not notes:
            stop(f"{a.notes} is empty")
    ready()
    name = a.paper if is_id else folder.resolve().name
    out = a.out or pathlib.Path(f"report-{name}")
    for f in (out, out / "scripts", out / "report.html", out / "report.json"):
        if f.is_symlink():
            stop(f"{f} is a link, so the report could end up somewhere else. Use --out with a new folder.")
    with tempfile.TemporaryDirectory(prefix="paper-vs-files-") as t:
        paper = pathlib.Path(t) / "paper"
        if is_id:
            download(a.paper, pathlib.Path(t) / "arxiv")
            folder = pathlib.Path(t) / "arxiv"
        links = copy(folder, paper)
        if links:
            print(f"Left out {len(links)} links, because they can point outside the folder: {', '.join(links[:5])}{' ...' if len(links) > 5 else ''}")
        called = title(paper, name)
        r, scripts = check(paper, a.model, a.minutes, lambda m: print(m, flush=True), a.readers, notes)
    r = {"paper": name, "title": called, "date": datetime.date.today().isoformat(), **r}
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(r, indent=1))
    (out / "report.html").write_text(page(called, r, json.loads((HERE / "track-record.json").read_text())), errors="replace")
    if scripts:
        (out / "scripts").mkdir(exist_ok=True)
        for old in (out / "scripts").iterdir():
            if re.fullmatch(r"show_\d+\.py", old.name):
                old.unlink()  # from an earlier run, or a link
        for k, v in scripts.items():
            (out / "scripts" / k).write_text(v, errors="replace")
    first, reason, rest = groups(r["claims"])
    print(f"\n{len(first)} to look at first, {len(reason)} where there may be a good reason, {len(rest)} without a script, {len(r['cannot_tell'])} it couldn't settle, {(more := sum(x['verdict'] != 'paper is right' for x in r['others']))} other thing{'s' if more != 1 else ''} to know. About ${r['cost_usd']:.2f}.\n{out / 'report.html'}")


if __name__ == "__main__":
    main()
