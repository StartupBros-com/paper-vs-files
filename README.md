# paper-vs-files

Lots of papers come with their data and code now. This checks if the paper and its files say the same thing.

```
python3 paper_vs_files.py 2611.NNNNN      # an arXiv paper, with its attached files
python3 paper_vs_files.py my-paper/       # your own draft and its files, before you post it
```

You get a page that puts what the paper says next to what its files say, with how to check each one yourself. Under that is what else to know before you rely on it, like missing code or a claim that goes further than the data. The scripts it wrote are next to it. AI wrote those, so read one before you run it.

![A report on the made-up paper in this folder](report.png)

## Try it on a paper with mistakes in it

`example/` has a short made-up paper, its data and its script. Three things in the paper don't match the files.

```
python3 paper_vs_files.py example
```

<details><summary>The three mistakes</summary>

- The abstract says people gained 6.33 words a minute. The table and the script say 3.63.
- It says all 48 people finished and are in the results. The script leaves out 5 who didn't finish.
- It says 95% intervals. The script uses 1.645, which gives 90%.
</details>

## What you need

- Python 3.12 or newer
- [Claude Code](https://code.claude.com) 2.1.341 or newer, signed in. If you sign in with settings in `~/.claude/settings.json` (Bedrock, a gateway or an `apiKeyHelper`), set those as environment variables instead, because this doesn't read that file.
- On Linux or WSL, `bubblewrap` and `socat` (`sudo apt install bubblewrap socat`). A Mac has what it needs.

On 13 real papers it took 2 to 35 minutes and $1 to $10 of AI each, at API prices, and usually $3 to $4. If you have a Claude plan, it comes out of that.

## Two options

```
python3 paper_vs_files.py 2611.NNNNN --readers 3        # three AIs look for problems instead of one
python3 paper_vs_files.py my-paper/ --notes theirs.md   # check somebody else's list instead of making one
```

`--readers 3` finds a bit more. We ran the tool on 6 papers where other AIs had read the paper and its files and picked the 17 problems they'd most want fixed. The normal way caught 10 of them, for about $3 a paper. With 3 readers, who are also told to list everything, it caught 12, for about $9. That's one run each, so don't read much into it.

`--notes` is for a list of possible problems you already have, like another tool's report, as a plain text file. We gave steps 2 and 3 below 332 things that [Dude](https://github.com/VinnyLiu0817/Dude), another tool, had listed on 5 of those 6 papers. They came out as 50, for about $2.30 of AI a paper. (`--notes` runs step 4 too, which costs more. We left it out of that test.) Dude had caught 13 of the 17 (it listed nothing on the sixth paper). 10 of those were still there, one more was split over 4 entries, and the checks turned down the other 2 and said why.

## How it works

1. An AI gets one line: "Check the paper in this folder against its files." (With `--readers`, a few of them do, separately, and they're told to list everything.)
2. A second AI does the math again for everything the first one said was wrong, and looks for a way the paper could be right.
3. Another one checks what else is in those notes: missing files, work that was done differently than the paper says, and claims that go further than the files. Those get their own list.
4. Each wrong number needs a short script that shows it, and two more AIs argue the authors' side.

Nothing is hidden. What gets turned down is listed at the bottom of the report with the reason, next to the full notes everything came from. If the last check thinks the authors have a good reason, the report says so and shows you anyway. That's because we asked some authors about complaints that check had thrown out, and they agreed with the first 3 they answered.

## How often it's right

We don't know yet. An earlier version of these steps, partly run by hand, went over 50 random arXiv papers from November 2026 that said they came with files. 3 ran out of time, 22 got no complaints, and the other 25 got 113. We've emailed the authors of 13 of them. As of December 31, 2026:

| | Asked | Authors agreed | Said the AI was wrong | Still checking | No answer yet |
|---|---|---|---|---|---|
| All our checks kept it | 15 | 7 | 0 | 4 | 4 |
| One of our checks threw it out | 8 | 4 | 0 | 0 | 4 |

The 11 complaints that authors agreed with come from only 6 authors, and we picked what to ask about, so don't read much into it. Every report shows the numbers from `track-record.json`. All 113 complaints are in [this table](evidence/first-50-papers.csv), with what each check said, what GPT said without seeing any of that, and where the author stands. It doesn't say what each complaint was. "Dropped" at the script step means there was no script for it, or it wasn't about a wrong number. It doesn't name the papers, because most of the authors haven't said we can.

One run also doesn't find everything. Run it twice and you can get different things.

## Before you email anybody

Read the files yourself first. The AI can be wrong, and the author has to spend an hour finding out. If you do write, ask them if it's wrong instead of telling them it is. One email is enough.

## Is it safe to run on a stranger's files?

The AI works on a copy of the folder, with links left out. The commands it runs can't reach the network, and they can't see your home folder (except your git settings and some of `~/.claude`), other temporary files or the keys in your environment. They can still read the rest of the computer, like installed programs, and on a Mac the Keychain isn't covered. If that sandbox can't start, nothing runs.

Claude Code's own docs say its sandbox [isn't a security boundary](https://code.claude.com/docs/en/sandboxing), so for files you don't trust at all, run this in a container or a virtual machine.

MIT licence. Made by [Will Mitchell](https://willmitchell.com) with AI agents.
