# Li diffusion in Si: APNS NEB and staged D2S

This 65-atom, three-dimensionally periodic LiSi64 example compares a complete
image-parallel CI-NEB path with an independent coarse NEB followed by Sella or
CCQN. Li is atom 1 in the preserved input order; the cubic cell is 10.862 Å.

All ABACUS stages use PBE/LCAO, 100 Ry, a Gamma-centered 2×2×2 grid, SCF threshold
1e-6 and the APNS efficiency PP/ORB files in [`../data`](../data/README.md).
`calculator.abacus.mpi: 1` means one ABACUS rank per image. Launch NEB with three
outer MPI ranks, one GPU per interior image. Run single-ended refinement with
one rank/GPU. Select the site's compatible MPI and GPU allocation before running.

## A complete staged run

`staged_d2s.py` generates ordinary `atst run` YAML files and scientific inputs.
It performs no calculations or job submissions. The commands below are run from
this example folder; `work/` is a new working directory.

```bash
python staged_d2s.py prepare --output work
cd work
mpirun -np 3 atst run config_neb.yaml
atst neb summary neb.traj --n-max 3 --strict
cd ..
```

The preparation removes historical energy/force labels from the supplied
endpoints. The full run generates an IDPP chain with `no_align: true` and
relaxes both endpoints to 0.05 eV/Å (at most 30 steps each) before running
ordinary NEB to 0.20 (20 steps maximum) and CI-NEB to 0.05 eV/Å
(100 steps maximum).

Generate the coarse run from the completed full run's **endpoints**:

```bash
python staged_d2s.py coarse --source work/neb.traj --output work/coarse
cd work/coarse
mpirun -np 3 atst run config_coarse.yaml
atst neb summary neb.traj --n-max 3 --strict
cd ../..
```

The coarse stage independently builds a fresh IDPP chain. It preserves the
evaluated endpoint energies/forces and uses ordinary/CI thresholds of 1.2/0.8
eV/Å with 10/30 step budgets. The initial chain may already satisfy these
thresholds; zero optimization steps are a valid result.

Materialize the **actual highest-energy frame** of that coarse path:

```bash
python staged_d2s.py refine --source work/coarse/neb.traj --output work/refine
cd work/refine/sella
atst run config_sella.yaml
atst sella summary sella.traj
```

For a CCQN comparison, run `atst run config_ccqn.yaml` from
`work/refine/ccqn/`, followed by `atst ccqn summary ccqn.traj`. Both refinements
use fmax 0.05 eV/Å and at most 60 steps. CCQN uses `interp/product` toward the
same FS with Hessian initialization disabled. `candidate_source.json` records
which source frame and energy were selected; no precomputed TS is substituted.

The existing `config.yaml` is the direct full-NEB example using the supplied
five-image chain. All three direct configurations set
`endpoint_singlepoint: always`, so their endpoint energy/force values are computed with APNS rather
than taken from the supplied historical chain. The main configuration also
relaxes endpoints with `skip_if_has_results: false`.
`config_parallel_smoke.yaml` intentionally has one-step
budgets for process checks; `config_parallel_long.yaml` is a longer bounded run.
The staged example is the path for comparing both methods under shared endpoint
conditions. The native `d2s` workflow's serial DyNEB is a separate option; these
commands use ordinary image-parallel NEB.

## AutoNEB insertion and refinement check

An AutoNEB-specific check can reuse the completed coarse run's endpoints and
middle-frame geometry:

```bash
python staged_d2s.py autoneb --source work/coarse/neb.traj --output work/autoneb
cd work/autoneb
mpirun -np 2 atst run config_autoneb.yaml
atst neb summary --autoneb-prefix run_autoneb
```

The helper selects frames 0/2/4 from the final five-image band. It retains the
two endpoint energies/forces and clears the middle frame's calculator labels,
so the new run evaluates that geometry. The initial three-frame chain grows to
at most five frames, with two images optimized concurrently, one GPU/rank per
image. AutoNEB uses fmax `[0.20, 0.05]`, `maxsteps: 30` per iteration and CI
refinement. Inspect its actual image insertion, iteration and convergence
records separately from the fixed-image NEB comparison above. A completed full
NEB band is also accepted as the source, preserving the same endpoint mapping.

The helper's schema and three-frame handoff are verified locally. Paimon's
frozen toolbox backend completed the corresponding SAI AutoNEB run on
2026-11-13 (job `2431780`): bootstrap 3→4 images, adaptive insertion 4→5,
two GPUs for 622 s (1244 GPU·s), and 7/3/7 optimizer steps with all window
stages converged. The CI window projected force was 0.043638 eV/Å; the
0.5933846677 eV barrier differs from fixed NEB by −2.071 meV, with peak
structure RMSD 0.002024 Å. The final inserted-chain springs were all
0.2 eV/Å²; recomputing the complete five-image projected force gave
0.221022 eV/Å. This run establishes insertion, window parallelism and final-chain
handoff; fixed-image NEB remains the converged full-MEP reference. These
observations belong to the Paimon backend run, while the standalone helper
above has local configuration and handoff verification.

## Verified scientific reference

Paimon's SAI local E2E on 2026-11-13 used the same APNS conditions with three
image-parallel GPUs:

| Route | Barrier / eV | Final force / (eV/Å) | Core elapsed |
| --- | --- | --- | --- |
| Full CI-NEB | 0.595455 | 0.038321, projected | 7:37 |
| Coarse NEB → Sella | 0.589518 | 0.018505, atomic | 0:57 + 7:55 |
| Same coarse candidate → CCQN | 0.592123 | 0.044090, atomic | 0:57 + 8:46 |

Full NEB and Sella structures differ by a periodic minimum-image RMSD of
0.009606 Å and 5.937 meV in barrier. A Li-only partial Hessian has one
211.264i cm⁻¹ mode along the [111] diffusion direction. These results establish
the representative pipeline; full-system modes and IRC are separate scientific
checks.

The fmax/CI study also completed 1.2→0.4, 1.2→0.2, 0.2→0.2,
0.8→0.4 and 0.8→0.2 paths. The initial projected force is about 0.524 eV/Å,
so both 1.2 and 0.8 switch thresholds start CI immediately. The tighter coarse
paths reduced CCQN iterations from 20 to 17, but did not offset their added
NEB GPU cost. Retain 0.8 as this example's coarse threshold.

The older 0.618346 eV / 18:41 reference used ONCV/8-au resources; its
historical values in `examples/reference_results.json` retain those conditions.
The APNS pipeline was exercised through Paimon's frozen 1.2.93 toolbox backend;
the standalone staged helper here is schema/hand-off tested locally, with
standalone ABACUS execution following the commands above.
