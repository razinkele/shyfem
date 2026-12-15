# Shared brief: SHYFEM codebase review, 2026-12-15

You are one of eight reviewers, each owning a different set of files. Your
report goes to a coordinator who verifies every finding before it reaches the
owner, so a wrong finding costs more than a missing one.

## The project

SHYFEM is a finite element hydrodynamic model (Fortran 90, some C tools) with a
Python Shiny web UI in `shyfem-ui/`. This fork is at core v8.7.0 and
shyfem-ui 0.8.5. The repository's conventions are in `CLAUDE.md` and
`DEVELOPER_GUIDE.md` at the root.

- Read the code here: `/home/razinka/wt-review-1215` (a clean checkout of
  `main` = 3b98f241). Use absolute paths.
- `/home/razinka/shyfem` is the LIVE tree that serves production. Do not write
  there, do not run `make` there, do not check out anything there.

## What is wanted

Defects in the current code of your files, plus structural improvements.
Weight your reading toward code that changed since the last whole-codebase
review, because each of those changes was reviewed alone, pull request by pull
request, and nobody has read them together:

- core (Fortran, tools, build): changed since commit `598c9656` (2026-07-23)
- shyfem-ui: changed since commit `d011fd9f` (2026-10-20)

`git -C /home/razinka/wt-review-1215 diff <base> main -- <file>` shows what is
new. `git log --oneline <base>..main -- <file>` shows the pull requests.
Report a defect in older code too when you meet one in your files; say which
it is.

Look hardest for what a per-pull-request review cannot see:

- two changes that are each right and wrong together (a field added in one
  place and not in the pack, unpack, restart or dummy counterpart);
- a guard that does not reach the place where the decision is taken;
- a test or gate row that cannot fail;
- an error path that reports success (exit status 0, a swallowed exception,
  a fallback that hides the fault).

## Already known: do not report these

- Every open issue: `/tmp/claude-1000/s/368134351854/scratchpad/review/open_issues.txt`
  (30 lines). `gh issue view <N>` reads one; read those that touch your files
  before you start. A new angle on a known issue is welcome if you say which
  issue it extends.
- The sweep of bare `stop` statements that exit with status 0 (#338, about
  3500 sites) is known as a class. Report a single `stop` only when it does
  something worse than exit 0 (a hang, a lost file, a stop inside an OpenMP
  region).
- Decisions the owner has taken and that stay: Docker is unsupported;
  PostgreSQL is unsupported (SQLite is); the Celery queue is unused on the
  production host (the local queue runs); the weutro defaults are frozen;
  the solvers GAUSS, PARDISO and PARALUTION are refused at build time;
  k-epsilon (`iturb = 2`) is documented as less accurate than GOTM.
- Earlier reports, for reference: `docs/reviews/2026-07-18-full-codebase-deep-review.md`
  and `docs/reviews/2026-10-19-shyfem-ui-deep-review.md`. Their findings were
  fixed; do not re-report one unless the fix is wrong or was undone.

## Rules

1. Read only. Change no file in `/home/razinka/wt-review-1215` or
   `/home/razinka/shyfem`. No `git` command that writes (commit, checkout,
   stash, branch, worktree, reset). No `gh` command that writes (no issue,
   comment or pull request).
2. The root disk is 100% full (4.6 GB free). No builds, no model runs, no copy
   of the repository, no output files over a few megabytes.
3. A small probe is allowed when it proves a point: a few lines of Python, or
   one call of an already built tool from `/home/razinka/shyfem/bin` on a tiny
   input. Run it in your own folder
   `/tmp/claude-1000/s/368134351854/scratchpad/review/<your key>/` (create it;
   if you cannot write there, do without a probe and say so). Start anything
   that might crash under `prlimit --core=1:1`. Use `python3 -B`.
4. Do not stop or signal any process you did not start. Leave the work trees
   `~/wt-lgr-dep`, `~/wt-lgr-hold`, `~/wt-m283`, `~/wt-r5` and the branches
   `investigate/*` alone.
5. Before you report a finding, try to refute it: follow the callers, look for
   a guard elsewhere, check whether the path can be reached with real input.
   Drop what does not survive. Do not pad the list.

## What to return

Your final message is the report; it is read by the coordinator, not by the
owner. Plain text, in this order:

**Findings**, most severe first, at most 12. For each:

- `ID` (your key and a number, for example `RST-1`), severity (high, medium or
  low) and a one-line title
- `file:line` in the current code
- new since the baseline, or older
- what is wrong, in two to five sentences
- the failure: which input or state gives which wrong result
- evidence: the code lines quoted, and the output of a probe if you ran one
- the suggested fix, in one to three sentences
- your confidence (high, medium or low) and what would settle it
- one command that the coordinator can run to check the claim, and what it
  prints if you are right

**Improvements** that are not defects, at most 6: what to change and what it
buys.

**Coverage**: which files you read whole, which in part, which not at all.
If you found nothing in a file, say so.
