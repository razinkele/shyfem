#!/bin/bash
#------------------------------------------------------------------------
# MPI gate for the Mar Menor test cases.
#
# A run that ends on several processes is not yet a correct run, and a
# feature that only works serially should say so. This gate checks, on
# NP processes (default 4):
#   1. mm_hyd_01: the per-step energy lines of the .inf file agree with
#      the serial run (relative difference <= 1e-4)
#   2. mm_hyd_11 (tilted open boundary, serial only): stops with the
#      "not supported with MPI" message and a non-zero exit
#   3. mm_rst_write, then mm_rst_read: a restart written and read on NP
#      processes ends normally; the write run starts without
#      mm_rst_write.rst and leaves it, not empty, and the read run says
#      "A restart has been performed" once from each process and never
#      "Continuing with cold start" (it has ityrst = 1: without the file,
#      or with an empty one, it went on from a cold start and ended
#      normally, RST-3)
#   4. ../restart_strip (a 6-node mesh), when NP >= 3: stops with the
#      "use fewer MPI processes" message and a non-zero exit, with no
#      floating-point exception
#   5. mm_lgr_w (Lagrangian particles, one release polygon around the
#      whole basin, so that the release is split between processes on any
#      partition): the particle file of NP processes against the serial one
#      with check_lgr_mpi.sh, mode pos (positions against the floors
#      measured on the serial reference, layers, types, times), mode ids
#      (the same ids in the same blocks at every output, counts per block,
#      valid elements and layers), run at levdbg = 2 (LGR_LEVDBG=2: the
#      built-in consistency check of the particle state is active at every
#      step on NP processes and must stay silent), and mode handover with
#      --min-changed 1 (the debug dump at levdbg = 3: a particle that
#      changes process must stay where the serial run has it, judged
#      against the particles that stay on their process; at least one pair
#      must change process).  The geographic basin GRID/MM_geo.bas, which
#      `make init` does not build, is made first when it is missing
#      (shypre -noopti MM_geo.grd).  Logs: mm_lgr_w.pos.gate.log,
#      mm_lgr_w.ids.gate.log, mm_lgr_w.handover.gate.log, and those of the
#      driver.
#   6. check_mpi_3d.sh NP: 3D runs with GOTM and k-epsilon (open boundary,
#      closed basins, ireib = 6, two area codes), serial against NP
#      processes, byte for byte (#230); PASS line "MPI 3D CHECK: PASS"
#   7. check_setnod_mpi.sh: node classification and angle sums of setnod on
#      2, 4 and 8 processes (it chooses its own counts, not NP) and on the
#      two hand-written partitions of docs/reviews/evidence/2026-11-lagrange-mpi/d5,
#      against the serial run (#238); PASS line "SETNOD TEST: PASS"
#   8. check_flux_sections_mpi.sh NP: the flux file of 129 flux sections
#      on NP processes byte-identical to the serial one (#238); PASS line
#      "FLUX SECTIONS: PASS"
#   9. check_itlin.sh NP: the semi-Lagrangian option itlin = 1 (serial runs
#      end and stay bounded; on NP processes and on a geographic grid it
#      stops with a clear message) (#227); PASS line "ITLIN CHECK: PASS"
#  10. check_iheat8.sh NP: the MFS bulk heat flux (iheat = 8) runs six hours
#      of mm_hyd_41, serial and on NP processes; before #319 it stopped at
#      the first heat step (pressure in Pa given to rh2dp) with exit 0;
#      the sensible and latent heat flux of the first step at node 868
#      are those of the 10 m wind (before #364: of the surface current,
#      and 0), also with the wind given as wind stress (iwtype = 2), the
#      UTM basin gives one warning line (serial and NP processes), and
#      a run through a calm wind record ends;
#      PASS line "IHEAT8 CHECK: PASS"
#  11. check_tvd_omp.sh NP: an error of the TVD upwind value (itvd = 2),
#      forced with the test hook TVD_TEST_ERROR, inside the OpenMP tasks of
#      conz3d_omp ends the run with one message and exit code 33 on one
#      thread, on 4 threads and on NP processes (#317); PASS line
#      "TVD OMP CHECK: PASS"
#  12. check_stress_wind.sh NP: the wind given as wind stress (iwtype = 2):
#      the wind components wxv/wyv have the size of the wind speed (before
#      #376 they were the wind times rho_air/rho_water), the wind limit
#      wslim gives the stress of the limited wind, serial and on NP
#      processes; shyelab -node writes the two components to wind-x and
#      wind-y (before #377 it stopped at the second one); PASS line
#      "STRESS WIND CHECK: PASS"
#  13. check_averbas.sh (serial only, no NP): shyelab -averbas (the UI's
#      Basin Average) on a meteo file with the wind, a T/S and a hydro
#      file: the averages are numbers (before #380 Infinity, without
#      -percentile) and the wind and velocity components get files of
#      their own (before #380 shyelab stopped at the second one);
#      -percentile 100 and 0.001 give the maximum and the minimum, also
#      of the area with -areas (before #382 the basin's, or unset
#      values); the zeta of the hydro file (19 layers) is the one of the
#      -split zeta.shy (before #386 not the water level); PASS line
#      "AVERBAS CHECK: PASS"
#  14. check_str_errors.sh: an STR line the reader cannot read (a text
#      without quotes, no closing quote, no "=", a name that is no
#      parameter, a name where a value is read) ends shyfem with exit 7
#      and the reader's message; a section the model's reading pass
#      refuses (a $title that is not complete, a section out of place,
#      unknown, removed or given twice, a bad $extra line, a $bound
#      without a number or given twice, a node of $extra that is not in
#      the basin) ends it with exit 33 and the message; both also on NP
#      processes (mpirun ends, with a status that is not 0); before #378
#      and #388 no simulation either, but exit 0 (the $extra node on NP
#      processes: no message on stdout); a $sedtr that switches the
#      sediment module on without a grain size above 0 ends with exit 33
#      and the message (before #392 a SIGFPE in the first time step),
#      and with grain sizes, or switched off, the run ends; a set-up
#      the model refuses after the reading (the levels, ibarcl, iwtype,
#      ihtype, iheat, a boundary of one node, a saltin file that does
#      not exist, lines of $close and $sedtr) ends with exit 33 and the
#      message, also on NP processes when only one of them meets the
#      stop (before the second batch of #388: exit 0); a forcing file
#      that is missing, wrong or ends too early, an output file that
#      cannot be opened and a file that is no offline file end with exit
#      33 and the message (#391, #338); PASS line
#      "STR ERRORS CHECK: PASS"
#  15. check_tool_exit.sh (serial only, no NP): the tools the web UI runs
#      end with exit 7 and a message on input they cannot use (a missing
#      or wrong file, an option value or a file name longer than the
#      program keeps, a damaged file, a FEM file with NaN), and
#      shyelab -diff gives 99 (identical), 1 (different) or 7 (error) as
#      the elaborated records of the two files say, the same in both
#      orders of the files; PASS line "TOOL EXIT: PASS"
#  16. check_nc_fill.sh (serial only, no NP): shyelab -outformat nc writes
#      the declared fill value, not 0.0, below the bottom of each node
#      and in layers 2..n of a 2D record; PASS line "NC FILL GATE: PASS".
#      A shyelab without NetCDF (NETCDF=false, the default of Rules.make
#      and of CI) cannot write the file: the script prints "NC FILL GATE:
#      SKIP", which counts as passed and is printed, so the log says the
#      check did not run.  Its rows of the 3D weutro file SKIP when the
#      file is not there (it is not in the repository)
#  17. check_rst_cold_start_warn.sh NP: a run read from a restart file
#      says when the ice model, the sediment transport or the ecological
#      model start from their initial values (the file holds no state of
#      theirs) and goes on; the sediment warning says whether the depth is
#      restored; serial and on NP processes (the sediment rows serial
#      only: the sediment model stops on several processes, check 28);
#      the AQUABC rows SKIP without
#      AQUABC_BIN_DIR; PASS line "COLD START WARNING CHECK: PASS"
#  18. check_debug_compare.sh (serial only, no NP): check_shympi_debug,
#      which compares two debug files of shyfem -debout, compares every
#      time record and exits 0 (no difference), 1 (differences) or 7 (an
#      error: a file with fewer time records, a time record that ends
#      early, another time), on small debug files the script writes; a
#      NaN against a number differs, the same NaN or infinity in both
#      files does not; PASS line "DEBUG COMPARE CHECK: PASS"
#  19. check_ssedi_mpi.sh NP: the simple sediment model (issedi = 1) on NP
#      processes against the serial run: the output files (hydro, conz,
#      ssed, csed) and the restart file of a write run and of a run read
#      from the serial restart file are the same bytes, the ghost check of
#      the output gathers finds nothing, the sedimt: lines of the .inf
#      file are the serial ones (#262, #264, #268, #220); PASS line "SSEDI
#      MPI CHECK: PASS"
#  20. check_ssedi_restart.sh 1 NP: a simple-sediment run read from a
#      restart file goes on as the run that was not interrupted (bed mass
#      and height rebuilt from the stored bed), 2D and 3D, serial and on
#      NP processes; PASS line "SSEDI RESTART CHECK: PASS"
#  21. check_rain_units.sh (serial only, no NP): a constant rain of
#      10 mm/day with rfact left out, 0.25 and 2.4: the meteo file holds
#      10, 2.5 and 24 mm/day (before, the output was a million times too
#      small, and rfact was read with nint: 0 and 20); PASS line "RAIN
#      UNITS CHECK: PASS"
#  22. check_partition_quality.sh NP: the partition quality limit pqual:
#      a METIS partition above it stops the run before the time loop
#      (exit 33, the explanation once), below it the run ends; one
#      process is never stopped; a partition stored in the basin is not
#      limited (before, the check compared 0 and never fired); PASS line
#      "PARTITION QUALITY CHECK: PASS"
#  23. check_femelab_split.sh (serial only, no NP): femelab -split on FEM
#      files the script writes with 11, 11 (a wind x/y pair: three files)
#      and 27 output files: every file written with both time records
#      (before, the 11th file stopped it: "nfill>nmax", exit 0); PASS line
#      "FEMELAB SPLIT CHECK: PASS"
#  24. check_shybas_part.sh (serial only, no NP): shybas -part on a
#      regular grid the script writes: two domains and one domain pass
#      the connection check (exit 0), a C-shaped domain has one
#      connection error, node 42, and ends with exit 7 (before, the
#      partitions of two domains or more that were tried stopped in that
#      check: "STOP error stop insert_item_in_list", exit 0); PASS line
#      "SHYBAS PART CHECK: PASS"
#  25. check_lgr_connect.sh (serial only, no NP): Lagrangian connectivity
#      (icnn = 2) for one day on the cartesian and on the geographic Mar
#      Menor basin: both runs end, and each station receives in the
#      elements whose centre is within radcnn (plane distance on the
#      cartesian basin, great-circle on the geographic one), or in the
#      element that holds it when no centre is; idtcnn = 0 is refused
#      (before, every connectivity run that was tried stopped at its first
#      step with "error stop lagr_connect_count: no source", the cartesian
#      basin received in one element per station, and idtcnn = 0 ended
#      with a floating-point exception); PASS line
#      "LGR CONNECT CHECK: PASS"
#  26. check_shyelab_2d.sh (serial only, no NP): shyelab -2d of the T/S
#      file of a 2 hour run of mm_hyd_41.str (19 layers) writes in fem,
#      gis and nc, with and without -reg 1000, what shyelab writes from
#      the one-layer file of shyelab -2d -out (fem and gis byte for byte,
#      nc as ncdump prints it; the nc rows SKIP without NetCDF), and -2d
#      of its hydro file refuses fem, gis and nc with exit 7; lgrelab
#      -lgdens -lg2d -outformat nc of a 19-layer run (mm_lgr_c.str) has
#      the values of its shy output; nc of a run of 10 sigma layers is
#      that of its one-layer file too, the level a depth (#445: fem and
#      gis read the one value per node as nlv layers, -reg wrote past its
#      array, nc crashed); PASS line "SHYELAB 2D CHECK: PASS"
#  27. check_shyelab_computed.sh (serial only, no NP): on a 2 hour run of
#      mm_hyd_41.str (19 layers, 12 records), shyelab -averdir of the
#      current direction writes in each layer of each node the most
#      frequent 22.5 degree class of the records (recomputed in python
#      from the gis files of the records), in shy, fem, gis and nc (nc
#      only with NetCDF), and refuses a value that is not a direction;
#      -sumvar is refused (exit 7) but for shy, and -sumvar and
#      -influencemap of a hydro file in every format, and every time
#      average of a hydro file but for shy (#449: -averdir segfaulted,
#      the others wrote the hydro record or ended with SIGFPE; #531: the
#      averages of a hydro file wrote no average); PASS line "SHYELAB
#      COMPUTED CHECK: PASS"
#  28. check_serial_only.sh NP: the sediment transport model (isedi > 0)
#      and the parametric wind wave model (iwave = 1) stop a run on NP
#      processes at start-up with exit code 33 and one message each (their
#      results depended on the partition), and run serially and with
#      mpirun -np 1; so does the non-hydrostatic model (inohyd = 1, #612),
#      which has no 3D solution on several processes; PASS line "SERIAL ONLY CHECK: PASS"
#  29. check_wave_repeat.sh: two runs of the parametric wind wave model
#      (iwave = 1) give the same output files byte for byte, with one
#      OpenMP thread and with four (#536: a node hit of the fetch walk
#      moved the point by random_number, whose seed differs in each run);
#      PASS line "WAVE REPEAT CHECK: PASS"
#  30. check_subset_order_mpi.sh (no NP: 2, 4 and 8 processes, and 4
#      with each of two hand-written partitions): every own node of a
#      process gets the contributions of its elements in the serial order
#      and with the serial element subsets (#263: each process coloured
#      its own part of the mesh); PASS line "SUBSET ORDER TEST: PASS"
#  31. check_wetdry_mpi.sh (no NP: 2 and 4 processes): mm_hyd_12b
#      (wetting and drying, 10 dry elements at the start) for one day,
#      its files byte-identical to the serial ones (#295: the dry-element
#      counter was started only in a serial run); PASS line "WETDRY MPI
#      CHECK: PASS"
#  32. check_sedimt_mpi.sh NP: the older sediment routine sedimt
#      (icust = 82): its files byte-identical to the serial ones, and its
#      sedimt: lines of the .inf file those of the serial run, written once
#      (#274); PASS line "SEDIMT MPI CHECK: PASS"
#  33. check_ghost_gather_mpi.sh NP: a 2D and a 3D case; the output and
#      restart files take every node from its owner and every element
#      from its main process, and the ghost check (SHYFEM_GHOST_CHECK)
#      names every array whose ghosts are put out of step on purpose
#      (SHYFEM_GHOST_DESYNC) while no file changes (#268); PASS line
#      "GHOST GATHER CHECK: PASS"
#  34. check_partition_areas.sh NP: check_partition leaves the element
#      areas of the master as they were (#290); PASS line "PARTITION
#      AREAS: PASS"
#  35. check_partition_file.sh (no NP: 12 runs on 4 processes, the
#      only NP its balance window is set for): the partition files are
#      the same in every run and the element partition is balanced
#      (#279); PASS line "PARTITION FILE: PASS"
#  36. check_mpi_venlag.sh NP: venlag_assim (Venice lagoon, 3D, one
#      $assimil section) byte-identical to the serial run (#263: the
#      element order of the scalar transport rounded a salinity to the
#      next value); the slowest sub-check after check 15; PASS line
#      "MPI VENLAG CHECK: PASS"
#  37. check_nc2fem_exit.sh (serial only, no NP): nc2fem and ts2nc end with
#      exit 7 and a message on an option or a file they cannot use, and
#      nc2fem puts the values of a grid that is not regular at their
#      places (#570), cuts -domain to the grid (#574), keeps a depth
#      of 0 (#575) and takes NaN as missing (#576, #580); PASS
#      line "NC2FEM EXIT: PASS".  A build without NetCDF has no nc2fem: the
#      script prints "NC2FEM EXIT: SKIP", which counts as passed
#  38. check_poisson.sh NP: the built-in test of the matrix solvers
#      (ipoiss) ends, and its 2D and 3D solutions are the exact ones,
#      serially and with mpirun -np 1; on NP processes it stops at
#      start-up with exit code 33 and a message (#624: it never came to
#      its end); and a grid of 6 nodes, where the solver stopped on an
#      exact solution (#629); PASS line "POISSON CHECK: PASS"
#  39. check_close.sh (serial only, no NP): a closing section ($close)
#      with two or more times in itb closes and opens at these times and
#      the run ends (#598: it hung at the last time); a list that ends
#      with two -999 entries repeats them, and no -999 entry is skipped
#      (#633); PASS line
#      "CLOSE CHECK: PASS"
#  40. check_lgr_traj.sh (serial only, no NP): a trajectory file of the
#      particles (lgrtrj) that is missing, empty or has a line that is no
#      point stops the run at start-up with exit code 33 and names the
#      line; good files release every point (#605); PASS line
#      "LGR TRAJ CHECK: PASS"
#  41. test_lgr_drivers.sh (no NP, no model run: fake programs): the
#      particle and flux section checks do not pass when a run fails, times
#      out or does not start, and pass when every run is good (#606); PASS
#      line "LGR DRIVER TEST: PASS"
#   Checks 6 to 41 are separate scripts in this folder; each counts as
#   passed only when it exits with 0 and prints its own PASS line (the
#   whole line, anywhere in its output) (log: NAME.gate.log, with NAME = mpi_3d, setnod, flux_sections,
#   itlin, iheat8, tvd_omp, stress_wind, averbas, str_errors, tool_exit, nc_fill,
#   rst_cold_start_warn, debug_compare, ssedi_mpi, ssedi_restart, rain_units, partition_quality, femelab_split, shybas_part, lgr_connect, shyelab_2d, shyelab_computed, serial_only, wave_repeat, subset_order,
#   wetdry, sedimt, ghost_gather, partition_areas, partition_file, venlag, nc2fem_exit, poisson, close, lgr_traj, lgr_drivers; the wall time of each is printed, and the rows it
#   skipped, at most 5).  A failure of one makes
#   "MPI GATE: FAIL" and names the check.  They need what the scripts
#   themselves need: shyelab and shypre on PATH (check 15: the other tools
#   the UI runs too; check 18: check_shympi_debug; check 24: shybas; check 25: shyfem and shypre), python3 (with numpy for
#   checks 19 and 20, with netCDF4 only
#   for the optional variable-by-variable report of check 6), git (checks 7 and 30
#   find the d5 partitions through the checkout; check 41 makes a small repository), ncdump (checks 16 and 26, only
#   with a NetCDF build); they work in scratch
#   folders and find their inputs relative to their own folder.
# The runs of checks 1 to 3 on NP > 1 processes must also show NP
# processes: the line "shympi initialized: ID NP" once from each rank 0
# to NP-1 (an mpirun that does not match the binary's MPI, or a binary
# without MPI, would run NP serial copies, which end and write the
# serial results).
#
# Needs shyfem, shypre, shyelab, mpirun and python3 (with numpy) on PATH (an
# OpenMPI build of shyfem), and `make init` done.
# Usage:  ./check_mpi.sh [NP]
#------------------------------------------------------------------------
set -u
NP="${1:-4}"
cd "$(dirname "$0")" || exit 1
rc=0
fail() { echo "MPI GATE FAIL: $*"; rc=1; }
mpi() { mpirun --oversubscribe -np "$NP" shyfem "$1.str" > "$1.mpi.log" 2>&1; }
# ranks_ok LOG: for NP > 1, each of the NP ranks printed once "shympi
# initialized: ID NP" (shympi_setup, src/utils/shympi/mpi_node.f90, only
# in a parallel run). An mpirun that does not match the binary's MPI, or
# a binary without MPI, runs NP serial copies that end and write the
# serial results, and would pass the checks below.
ranks_ok() {
  [ "$NP" -gt 1 ] || return 0
  awk -v np="$NP" '/shympi initialized:/ { n++; if ($4 == np && $3 >= 0 && $3 < np) seen[$3]++ }
    END { ok = (n == np); for (i = 0; i < np; i++) if (seen[i] != 1) ok = 0; exit !ok }' "$1"
}
ranks_msg() { echo "$1: the log does not show $NP MPI processes ($(grep -c 'shympi initialized:' "$1") 'shympi initialized:' lines, expected one from each rank 0 to $((NP - 1)))"; }

echo "=== 1. mm_hyd_01: serial vs $NP processes"
if shyfem mm_hyd_01.str > mm_hyd_01.serial.log 2>&1 && grep -q "simulation end" mm_hyd_01.serial.log; then
  cp mm_hyd_01.inf mm_hyd_01.serial.inf
  if mpi mm_hyd_01 && grep -q "simulation end" mm_hyd_01.mpi.log; then
    if ! ranks_ok mm_hyd_01.mpi.log; then
      fail "$(ranks_msg mm_hyd_01.mpi.log)"
    else
    python3 - mm_hyd_01.serial.inf mm_hyd_01.inf <<'PY' || fail "mm_hyd_01: energy lines differ between serial and MPI"
import sys


def energy(path):
    rows = []
    with open(path) as fh:
        for line in fh:
            if line.lstrip().startswith("energy:"):
                rows.append([float(x) for x in line.split()[2:]])
    return rows


a, b = energy(sys.argv[1]), energy(sys.argv[2])
if not a or len(a) != len(b):
    print(f"energy lines: serial {len(a)}, MPI {len(b)}")
    sys.exit(1)
scale = [max(abs(r[j]) for r in a) or 1.0 for j in range(len(a[0]))]
worst = max(abs(x - y) / scale[j] for ra, rb in zip(a, b) for j, (x, y) in enumerate(zip(ra, rb)))
print(f"{len(a)} energy lines, largest relative difference {worst:.2e} (limit 1e-4)")
sys.exit(0 if worst <= 1e-4 else 1)
PY
    fi
  else
    tail -5 mm_hyd_01.mpi.log; fail "mm_hyd_01 did not end on $NP processes"
  fi
else
  tail -5 mm_hyd_01.serial.log; fail "mm_hyd_01 did not end serially"
fi

echo "=== 2. mm_hyd_11 (boundary tilting) must stop with a clear message"
if mpi mm_hyd_11; then
  fail "mm_hyd_11 ran on $NP processes: boundary tilting is serial only"
elif [ "$(grep -c 'not supported with MPI' mm_hyd_11.mpi.log)" != 1 ]; then
  tail -5 mm_hyd_11.mpi.log; fail "mm_hyd_11 stopped without the 'not supported with MPI' message (or printed it more than once)"
elif ! ranks_ok mm_hyd_11.mpi.log; then
  fail "$(ranks_msg mm_hyd_11.mpi.log)"
else
  echo "stopped as expected: $(grep 'not supported with MPI' mm_hyd_11.mpi.log | tr -s ' ')"
fi

echo "=== 3. restart written and read on $NP processes"
# mm_rst_read has ityrst = 1: without the file it goes on from a cold
# start and ends normally (RST-3), so a left-over file must not stand in
# for the one the write run makes
rm -f mm_rst_write.rst
for sim in mm_rst_write mm_rst_read; do
  if mpi "$sim" && grep -q "simulation end" "$sim.mpi.log"; then
    if ranks_ok "$sim.mpi.log"; then echo "$sim: ended"; else fail "$(ranks_msg "$sim.mpi.log")"; fi
  else
    tail -5 "$sim.mpi.log"; fail "$sim did not end on $NP processes"
  fi
done
if [ -s mm_rst_write.rst ]; then
  echo "mm_rst_write: wrote mm_rst_write.rst"
else
  fail "mm_rst_write wrote no mm_rst_write.rst (or an empty one)"
fi
nrst=$(grep -c "A restart has been performed" mm_rst_read.mpi.log)
if grep -q "Continuing with cold start" mm_rst_read.mpi.log; then
  fail "mm_rst_read went on from a cold start: it did not read mm_rst_write.rst"
elif [ "$nrst" != "$NP" ]; then
  fail "mm_rst_read: 'A restart has been performed' $nrst times, not once from each of $NP processes"
else
  echo "mm_rst_read: read the restart file on each of the $NP processes"
fi

echo "=== 4. a 6-node mesh on $NP processes must stop with a clear message"
if [ "$NP" -lt 3 ]; then
  echo "skipped: the 6-node mesh can be split into $NP domains"
elif ! ( cd ../restart_strip && shypre -silent strip.grd > shypre.mpi.log 2>&1 ); then
  fail "shypre failed on ../restart_strip/strip.grd"
else
  log=../restart_strip/strip_rst.mpi.log
  if ( cd ../restart_strip && mpirun --oversubscribe -np "$NP" shyfem strip_rst.str > strip_rst.mpi.log 2>&1 ); then
    fail "strip_rst ran on $NP processes: a 6-node mesh cannot fill $NP domains"
  elif [ "$(grep -c 'use fewer MPI processes' "$log")" != 1 ]; then
    tail -5 "$log"; fail "strip_rst stopped without the 'use fewer MPI processes' message (or printed it more than once)"
  elif grep -q 'SIGFPE' "$log"; then
    fail "strip_rst: a process died with a floating-point exception"
  else
    echo "stopped as expected:$(grep -B3 'use fewer MPI processes' "$log" | tr -s ' ' | tr '\n' ';')"
  fi
fi

echo "=== 5. mm_lgr_w (particles): particle file of $NP processes vs serial"
# built when missing; one that is not what today's shypre writes is replaced,
# with a line saying so (check_geo_bas.sh, #280)
if ! ./check_geo_bas.sh --build-missing . "MPI GATE"; then
  fail "GRID/MM_geo.bas is not usable (check_geo_bas.sh)"
else
  for mode in pos ids handover; do
    log="mm_lgr_w.$mode.gate.log"
    # the consistency check (levdbg 2) for ids only; an empty LGR_LEVDBG
    # counts as unset (the driver refuses LGR_LEVDBG in mode handover)
    lev=""; extra=""
    [ "$mode" = ids ] && lev=2
    [ "$mode" = handover ] && extra="--min-changed 1"
    if LGR_LEVDBG="$lev" bash check_lgr_mpi.sh mm_lgr_w "$NP" "$mode" $extra > "$log" 2>&1; then
      grep -E '^(floor|tt):|^LGR COMPARE|^lgr inf: (energy|identical|lagrange)|consistency check|^  changed process +[0-9]|^  rule:|^lgr_dbg_compare part:' "$log" \
        | sed 's/^ *//' | cut -c1-200 | sed "s/^/mm_lgr_w $mode: /"
    else
      tail -25 "$log"; fail "mm_lgr_w: mode $mode of check_lgr_mpi.sh failed on $NP processes (log: $log)"
    fi
  done
fi

# sub_check N NAME PASSLINE SCRIPT [ARGS...]: run a separate check script of
# this folder; passed only on exit 0 and PASSLINE as a line of its output
# (check_mpi_3d.sh and check_setnod_mpi.sh print the path of their scratch
# folder after it).  The scratch folder of a passed check is removed; that
# of a failed one is kept and named in the log.
sub_check() {
  sub_check_or_skip "$1" "$2" "$3" "" "${@:4}"
}

# print_skips N LOG: the rows a check did not run (its lines "skip ...",
# "SKIP: ...", "SKIP row ...", "...: SKIPPED (...)"), at most 5, so the log
# of a passed check also says what it left out (a build without NetCDF,
# AQUABC or EUTRO).
print_skips() {
  grep -E '^ *(SKIP|skip)[ :]|: SKIPPED' "$2" | head -n 5 | sed "s/^ */check $1: /" | cut -c1-200
}

# sub_check_or_skip N NAME PASSLINE SKIPLINE SCRIPT [ARGS...]: as sub_check,
# but SKIPLINE (the script's own line for a build it cannot check, such as
# NETCDF=false), with exit 0, also counts as passed; it is printed, so the
# log says the check did not run.  An empty SKIPLINE is never accepted.
sub_check_or_skip() {
  local n="$1" name="$2" pass="$3" skip="$4" script="$5" log t0 st last
  shift 5
  log="$name.gate.log"
  t0=$(date +%s)
  if ! [ -f "$script" ]; then
    fail "check $n ($name): $script is missing"
    return
  fi
  bash "$script" "$@" > "$log" 2>&1 < /dev/null; st=$?
  echo "check $n ($script $*): exit $st, $(( $(date +%s) - t0 )) s"
  if [ "$st" = 0 ] && grep -qxF "$pass" "$log"; then
    echo "check $n: $pass"
    print_skips "$n" "$log"
    last=$(tail -n 1 "$log")
    case "$last" in
      */mpi3d.*|*/setnod.*|*/ssedi.*|*/subsetorder.*|*/wetdry.*|*/sedimt.*|*/ghostgather.*|*/mpivenlag.*)
        # the sub-script's own scratch folder, directly in TMPDIR (kept on FAIL)
        if [ "${last%/*}" = "${TMPDIR:-/tmp}" ] && [ -d "$last" ]; then rm -rf "$last"; fi ;;
    esac
  elif [ "$st" = 0 ] && [ -n "$skip" ] && grep -qxF "$skip" "$log"; then
    echo "check $n: $skip"
    print_skips "$n" "$log"
  else
    tail -n 25 "$log"; fail "check $n ($name): $script did not end with exit 0 and '$pass' (log: $log)"
  fi
}

echo "=== 6. 3D runs with GOTM and k-epsilon: $NP processes vs serial, byte for byte"
sub_check 6 mpi_3d "MPI 3D CHECK: PASS" check_mpi_3d.sh "$NP"

echo "=== 7. node classification (setnod) on 2, 4 and 8 processes and two hand-written partitions"
sub_check 7 setnod "SETNOD TEST: PASS" check_setnod_mpi.sh

echo "=== 8. flux sections: flux file of $NP processes vs serial, byte for byte"
sub_check 8 flux_sections "FLUX SECTIONS: PASS" check_flux_sections_mpi.sh "$NP"

echo "=== 9. semi-Lagrangian advection of momentum (itlin = 1)"
sub_check 9 itlin "ITLIN CHECK: PASS" check_itlin.sh "$NP"

echo "=== 10. MFS bulk heat flux (iheat = 8): runs, fluxes at node 868, calm record"
sub_check 10 iheat8 "IHEAT8 CHECK: PASS" check_iheat8.sh "$NP"

echo "=== 11. TVD upwind error (itvd = 2) inside the OpenMP tasks: one message, exit 33"
sub_check 11 tvd_omp "TVD OMP CHECK: PASS" check_tvd_omp.sh "$NP"

echo "=== 12. wind given as wind stress (iwtype = 2): wind components, wind limit"
sub_check 12 stress_wind "STRESS WIND CHECK: PASS" check_stress_wind.sh "$NP"

echo "=== 13. basin average (shyelab -averbas): numbers, wind and velocity components, -areas percentiles, zeta"
sub_check 13 averbas "AVERBAS CHECK: PASS" check_averbas.sh

echo "=== 14. an STR the model cannot read or refuses: exit 7 (a line) or 33 (a section, a set-up) and the message, serial and on $NP processes"
sub_check 14 str_errors "STR ERRORS CHECK: PASS" check_str_errors.sh "$NP"

echo "=== 15. the tools on input they cannot use: exit 7 and the message; shyelab -diff: 99, 1 or 7, the same in both orders"
sub_check 15 tool_exit "TOOL EXIT: PASS" check_tool_exit.sh

echo "=== 16. shyelab -outformat nc: the fill value, not 0.0, where a node has no data (SKIP without NetCDF)"
sub_check_or_skip 16 nc_fill "NC FILL GATE: PASS" "NC FILL GATE: SKIP" check_nc_fill.sh

echo "=== 17. a restart without ice, sediment-transport or ecology state says so and goes on, serial and on $NP processes"
sub_check 17 rst_cold_start_warn "COLD START WARNING CHECK: PASS" check_rst_cold_start_warn.sh "$NP"

echo "=== 18. check_shympi_debug compares every time record of two debug files (NaN included): exit 0, 1 (differences) or 7 (error)"
sub_check 18 debug_compare "DEBUG COMPARE CHECK: PASS" check_debug_compare.sh

echo "=== 19. simple sediment on $NP processes vs serial: output and restart files byte for byte"
sub_check 19 ssedi_mpi "SSEDI MPI CHECK: PASS" check_ssedi_mpi.sh "$NP"

echo "=== 20. simple sediment read from a restart file goes on as the continuous run, serial and on $NP processes"
sub_check 20 ssedi_restart "SSEDI RESTART CHECK: PASS" check_ssedi_restart.sh 1 "$NP"

echo "=== 21. rain units: the rain factor rfact is a real number, the meteo file has the rain in mm/day"
sub_check 21 rain_units "RAIN UNITS CHECK: PASS" check_rain_units.sh

echo "=== 22. partition quality limit pqual: a worse METIS partition stops the run, a basin partition is not limited"
sub_check 22 partition_quality "PARTITION QUALITY CHECK: PASS" check_partition_quality.sh "$NP"

echo "=== 23. femelab -split: every output file written, however many (11, a wind pair, 27)"
sub_check 23 femelab_split "FEMELAB SPLIT CHECK: PASS" check_femelab_split.sh

echo "=== 24. shybas -part: the connection check of each domain runs (two domains, one domain, a C-shaped domain with one error)"
sub_check 24 shybas_part "SHYBAS PART CHECK: PASS" check_shybas_part.sh

echo "=== 25. Lagrangian connectivity on one process: runs end on a cartesian and a geographic basin, stations receive in the right elements, idtcnn = 0 refused"
sub_check 25 lgr_connect "LGR CONNECT CHECK: PASS" check_lgr_connect.sh

echo "=== 26. shyelab -2d: fem, gis and nc (also -reg) write the vertical average; a 3D hydro file is refused but for shy"
sub_check 26 shyelab_2d "SHYELAB 2D CHECK: PASS" check_shyelab_2d.sh
echo "=== 27. shyelab -averdir (the most frequent direction class), -sumvar only as shy, -sumvar and -influencemap of a hydro file refused, time averages of a hydro file only as shy"
sub_check 27 shyelab_computed "SHYELAB COMPUTED CHECK: PASS" check_shyelab_computed.sh

echo "=== 28. the sediment transport model, the parametric wind waves and the non-hydrostatic model stop a run on $NP processes at start-up, and run on one process"
sub_check 28 serial_only "SERIAL ONLY CHECK: PASS" check_serial_only.sh "$NP"

echo "=== 29. the parametric wind waves: two runs give the same files (one and four OpenMP threads)"
sub_check 29 wave_repeat "WAVE REPEAT CHECK: PASS" check_wave_repeat.sh

echo "=== 30. element order at every own node: 2, 4 and 8 processes and two hand-written partitions against serial"
sub_check 30 subset_order "SUBSET ORDER TEST: PASS" check_subset_order_mpi.sh

echo "=== 31. wetting and drying (mm_hyd_12b): 2 and 4 processes vs serial, byte for byte"
sub_check 31 wetdry "WETDRY MPI CHECK: PASS" check_wetdry_mpi.sh

echo "=== 32. the older sediment routine sedimt (icust = 82): $NP processes vs serial, files and .inf lines"
sub_check 32 sedimt "SEDIMT MPI CHECK: PASS" check_sedimt_mpi.sh "$NP"

echo "=== 33. output gathers take the owners' values; the ghost check reports ghosts out of step (2D and 3D)"
sub_check 33 ghost_gather "GHOST GATHER CHECK: PASS" check_ghost_gather_mpi.sh "$NP"

echo "=== 34. check_partition leaves the element areas of the master as they were"
sub_check 34 partition_areas "PARTITION AREAS: PASS" check_partition_areas.sh "$NP"

echo "=== 35. the partition files are the same in 12 runs on 4 processes"
sub_check 35 partition_file "PARTITION FILE: PASS" check_partition_file.sh

echo "=== 36. venlag_assim (Venice lagoon, 3D, \$assimil): $NP processes vs serial, byte for byte"
sub_check 36 venlag "MPI VENLAG CHECK: PASS" check_mpi_venlag.sh "$NP"

echo "=== 37. nc2fem and ts2nc on input they cannot use: exit 7 and the message (SKIP without NetCDF)"
sub_check_or_skip 37 nc2fem_exit "NC2FEM EXIT: PASS" "NC2FEM EXIT: SKIP" check_nc2fem_exit.sh

echo "=== 38. the built-in Poisson test (ipoiss): the exact solution in 2D and 3D on one process, refused on $NP"
sub_check 38 poisson "POISSON CHECK: PASS" check_poisson.sh "$NP"

echo "=== 39. closing sections (\$close): the times in itb are kept and the run ends, one process"
sub_check 39 close "CLOSE CHECK: PASS" check_close.sh

echo "=== 40. the trajectory file of the particles (lgrtrj): every point released, or a stop at start-up, one process"
sub_check 40 lgr_traj "LGR TRAJ CHECK: PASS" check_lgr_traj.sh

echo "=== 41. the particle and flux checks fail when a run fails (fake programs, no model run)"
sub_check 41 lgr_drivers "LGR DRIVER TEST: PASS" test_lgr_drivers.sh

if [ "$rc" = 0 ]; then echo "MPI GATE: PASS"; else echo "MPI GATE: FAIL"; fi
exit "$rc"
