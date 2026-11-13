"""Prepare the APNS Li–Si full-NEB, coarse-NEB and single-ended stages."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

import numpy as np
from ase.io import read, write
from ruamel.yaml import YAML

from atst_tools.utils.config import ConfigLoader


HERE = Path(__file__).resolve().parent


def calculator() -> dict:
    """Return the same APNS calculator for every stage, one rank per image."""
    config = copy.deepcopy(ConfigLoader.load(str(HERE / "config.yaml"))["calculator"])
    abacus = config["abacus"]
    abacus["mpi"] = 1
    abacus["parameters"]["pseudo_dir"] = str(HERE.parent / "data")
    abacus["parameters"]["orbital_dir"] = str(HERE.parent / "data")
    return config


def write_config(directory: Path, name: str, calculation: dict) -> Path:
    """Write a schema-validated stage configuration in its own working folder."""
    directory.mkdir(parents=True, exist_ok=True)
    config = {"calculation": calculation, "calculator": calculator()}
    config["calculator"]["abacus"]["directory"] = f"run_{calculation['type']}"
    ConfigLoader.validate(config)
    path = directory / name
    with path.open("w", encoding="utf-8") as handle:
        YAML().dump(config, handle)
    return path


def final_band(path: Path):
    """Read the last complete five-image LiSi64 band with finite results."""
    frames = read(path, index=":")
    if not frames or len(frames) % 5:
        raise ValueError("A complete five-image Li–Si band is required.")
    band = frames[-5:]
    for atoms in band:
        if (atoms.get_chemical_formula() != "LiSi64"
                or not np.array_equal(atoms.numbers, band[0].numbers)
                or not atoms.pbc.all()
                or not np.allclose(atoms.cell, band[0].cell)):
            raise ValueError("The LiSi64 composition, order and periodic cell must match.")
        if not (np.isfinite(atoms.get_potential_energy())
                and np.isfinite(atoms.get_forces()).all()):
            raise ValueError("The source band must contain finite energies and forces.")
    return band


def neb_calculation(directory: Path, *, coarse: bool) -> dict:
    """Construct independent IDPP paths with fixed atom mapping."""
    return {
        "type": "neb",
        "make": {
            "init_structure": str(directory / "IS.extxyz"),
            "final_structure": str(directory / "FS.extxyz"),
            "n_images": 3, "method": "IDPP", "no_align": True,
        },
        "climb": True, "two_stage": True,
        "stage1_steps": 10 if coarse else 20,
        "stage1_fmax": 1.2 if coarse else 0.2,
        "fmax": 0.8 if coarse else 0.05,
        "max_steps": 30 if coarse else 100,
        "parallel": True, "k": 0.1, "algorism": "improvedtangent",
        "endpoint_singlepoint": "never" if coarse else "always",
        "endpoint_optimization": {
            "enabled": not coarse, "skip_if_has_results": False,
            "fmax": 0.05, "max_steps": 30,
        },
    }


def prepare(output: Path) -> Path:
    """Extract unlabelled raw endpoints and prepare a full APNS NEB."""
    output.mkdir(parents=True, exist_ok=True)
    frames = read(HERE / "inputs/init_neb_chain.traj", index=":")
    for label, frame in (("IS", frames[0]), ("FS", frames[-1])):
        atoms = frame.copy()
        atoms.calc = None
        atoms.info.clear()
        write(output / f"{label}.extxyz", atoms)
    return write_config(output, "config_neb.yaml", neb_calculation(output, coarse=False))


def coarse(source: Path, output: Path) -> Path:
    """Reuse evaluated full-NEB endpoints and generate a fresh coarse IDPP path."""
    band = final_band(source)
    output.mkdir(parents=True, exist_ok=True)
    for label, atoms in (("IS", band[0]), ("FS", band[-1])):
        write(output / f"{label}.extxyz", atoms)
    return write_config(output, "config_coarse.yaml", neb_calculation(output, coarse=True))


def autoneb(source: Path, output: Path) -> Path:
    """Seed AutoNEB with evaluated endpoints and an unlabelled middle geometry."""
    band = final_band(source)
    output.mkdir(parents=True, exist_ok=True)
    middle = band[2].copy()
    middle.calc = None
    middle.info.clear()
    chain = output / "autoneb_initial.traj"
    write(chain, [band[0], middle, band[-1]])
    return write_config(output, "config_autoneb.yaml", {
        "type": "autoneb", "init_chain": str(chain),
        "prefix": "run_autoneb", "n_simul": 2, "n_max": 5,
        "parallel": True, "algorism": "improvedtangent", "optimizer": "FIRE",
        "fmax": [0.20, 0.05], "maxsteps": 30, "climb": True,
        "endpoint_singlepoint": "never",
    })


def refine(source: Path, output: Path) -> list[Path]:
    """Materialize the actual coarse-band energy peak for Sella and CCQN."""
    band = final_band(source)
    energies = [atoms.get_potential_energy() for atoms in band]
    peak = int(np.argmax(energies))
    paths = []
    for method in ("sella", "ccqn"):
        directory = output / method
        directory.mkdir(parents=True, exist_ok=True)
        # Clear stale calculator labels; the refinement evaluates this geometry.
        write(directory / "candidate.extxyz", band[peak].copy())
        write(directory / "FS.extxyz", band[-1].copy())
        calculation = {
            "type": method, "init_structure": str(directory / "candidate.extxyz"),
            "trajectory": f"{method}.traj", "fmax": 0.05, "max_steps": 60,
        }
        if method == "ccqn":
            calculation.update(e_vector_method="interp", interp_direction="product",
                               product_file=str(directory / "FS.extxyz"),
                               align_product_indices=False, hessian=False)
        paths.append(write_config(directory, f"config_{method}.yaml", calculation))
    (output / "candidate_source.json").write_text(json.dumps({
        "source_trajectory": str(source), "peak_image_0based": peak,
        "candidate_energy_eV": energies[peak],
        "candidate_barrier_eV": energies[peak] - energies[0],
    }, indent=2) + "\n", encoding="utf-8")
    return paths


def main() -> None:
    """Generate stage inputs; calculations remain explicit ``atst run`` calls."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "coarse", "autoneb", "refine"))
    parser.add_argument("--source", type=Path, help="Completed full/coarse NEB trajectory.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.stage != "prepare" and args.source is None:
        parser.error("--source is required for coarse/autoneb/refine")
    output = args.output.resolve()
    if args.stage == "prepare":
        result = prepare(output)
    else:
        result = {"coarse": coarse, "autoneb": autoneb, "refine": refine}[args.stage](
            args.source.resolve(), output
        )
    print(result)


if __name__ == "__main__":
    main()
