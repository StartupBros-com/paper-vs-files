#!/usr/bin/env python3
"""Rebuilds docs/ from the real example report and docs/notes.json, so the pages can't drift from what the tool prints.   make_docs.py example-report.json"""
import html
import json
import pathlib
import sys

import paper_vs_files as t

DOCS = pathlib.Path(__file__).resolve().parent / "docs"


def e(x):
    return html.escape(str(x))


record = json.loads((t.HERE / "track-record.json").read_text())
name = t.title(t.HERE / "example", "example")
(DOCS / "example.html").write_text(t.page(name, json.loads(pathlib.Path(sys.argv[1]).read_text()), record))

MORE = """a{color:inherit;text-underline-offset:3px}input{background:var(--card);color:inherit;font:inherit;width:100%;padding:.6rem .8rem;border:1px solid var(--line);border-radius:6px;box-sizing:border-box;margin:.5rem 0 1rem}pre{overflow-x:auto}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.45rem .6rem .45rem 0;border-bottom:1px solid var(--line);vertical-align:top}.scroll{overflow-x:auto}"""


def shell(title, body):
    return f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{t.CSS}{MORE}</style><main>{body}</main></html>'


def row(label, r):
    return f"<tr><td>{label}</td><td>{sum(r.values())}</td><td>{r['agreed']}</td><td>{r['said_wrong']}</td><td>{r['still_checking']}</td><td>{r['no_answer_yet']}</td></tr>"


notes = json.loads((DOCS / "notes.json").read_text())
(DOCS / "index.html").write_text(shell("paper-vs-files", f"""<h1>paper-vs-files</h1>
<p>Give it an arXiv number, or your own draft before you post it. AI reads the paper next to the files that come with it, and you get a page with what the paper says next to what its files say.</p>
<p><a href="example.html">See a real report</a> on a made-up paper with 3 mistakes planted in it, or <a href="https://github.com/StartupBros-com/paper-vs-files">get the tool</a>. It's free and open source.</p>
<pre>python3 paper_vs_files.py 2611.NNNNN</pre>
<h2>How often do authors agree?</h2>
<p>AI can be wrong about a paper, so we ask the people who wrote it. This is every answer so far to our first 50-paper study, as of {e(record["as_of"])}.</p>
<div class="scroll"><table><tr><th></th><th>Asked</th><th>Agreed</th><th>Said the AI was wrong</th><th>Still checking</th><th>No answer yet</th></tr>
{row("All our checks kept it", record["kept"])}{row("One of our checks threw it out", record["doubted"])}</table></div>
<p class="soft">Only {e(record["authors"])} authors are behind the ones that agreed, and we picked what to ask about, so that's too few to trust yet. These came from an earlier version that was partly run by hand.</p>
<h2>Notes for readers</h2>
<p>When an author agrees that something's off and says we can name the paper, we put up a <a href="notes.html">short note</a> so people who already have the paper can see it.</p>"""))

cards = "".join(f"""<article data-id="{e(n['arxiv'])}"><h3><a href="https://arxiv.org/abs/{e(n['arxiv'])}">{e(n['title'])}</a></h3><p class="soft">{e(n['authors'])}, arXiv {e(n['arxiv'])}</p>
<div class="two"><div><b>The paper says</b>{e(n['paper_says'])}</div><div class="files"><b>Its files say</b>{e(n['files_say'])}</div></div><p><b>What the author said, in short:</b> {e(n['author_says'])}</p><p class="soft">{e(n['status'])}</p></article>""" for n in notes)
(DOCS / "notes.html").write_text(shell("Notes on arXiv papers", f"""<h1>Notes on arXiv papers</h1>
<p>Each of these is something AI found by reading a paper next to its own files. The author checked it, agreed, and said we could name the paper.</p>
<label>Search by arXiv number, title or author<input id="q" type="search" placeholder="2611.NNNNN"></label><p id="none" hidden>No notes match that. It doesn't mean the paper is right, only that there's nothing here about it.</p>{cards or '<p>None yet. The first ones go up when their authors say yes.</p>'}
<script>const q=document.getElementById("q"),c=[...document.querySelectorAll("article")],n=document.getElementById("none");function f(){{const w=q.value.trim().toLowerCase();let k=0;for(const a of c){{a.hidden=!a.textContent.toLowerCase().includes(w);k+=!a.hidden}}n.hidden=k>0||!w}}q.oninput=f;f()</script>"""))
