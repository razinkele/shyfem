# Evidence: codebase review of 2026-12-15 (raw, unverified)

Leftovers of the first attempt at this review. Eight reviewers started at 00:43
EET on 2026-12-15, reading `main` = 3b98f241; all eight stopped at the usage
limit between 01:01 and 01:04, before any of them wrote a report. These files
were copied from that session's scratch folder (`/tmp`) so a reboot does not
lose them.

Nothing here is a finding yet. Each item still has to be checked by the
coordinator before it goes into the report.

- `BRIEF.md`, `open_issues.txt`: the reviewers' shared brief and the open
  issues at the time.
- `coord/tmpl/`: each UI simulation template (`gen.py`) fed to the live
  `shyfem`; `*.out` is what the model printed when reading it.
- `coord/wave/`: the Physics page's Wave Coupling save logic (`probe_ui.py`)
  and the model's answer to its STR (`ui_saved.out`), next to hand-made
  `$para` (`a_para`) and `$waves` (`b_waves`) variants.
- `coord/params*.py`, `coord/metrics.py`: the parameter/section scan of the
  Physics page.
- `uisvc/notes.txt`: the UI-services reviewer's leads; `probe1-3.py` and the
  `work*/`, `state/` folders are its probes of the local job queue.
- `uisec/`, `mpi/`, `phys/`, `tools/`, `gates/`: partial probe material of the
  other reviewers, without notes.

Left out: binary files (`*.nc`, `*.shy`, `*.db`, `*.grd`, `*.bas`, `fort.999`),
`*.pid`, and `phys/diff.txt` (156 KB; a `git diff` that can be made again).

## Paths in the check commands

The reviewers' and the coordinator's check commands name scratch folders
under `/tmp/claude-1000/s/612974136047/scratchpad/review/` (and
`.../review/coord/` for the coordinator's own re-runs). Those folders are
gone after a reboot. The scripts and their outputs are kept here, under
`round2/<area>/` and `coord-verify/`; to re-run one, copy it to a scratch
folder and change the path it names.
