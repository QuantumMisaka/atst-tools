"""Verify the Li–Si example's scientific input and candidate handoffs."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest
from ase.calculators.singlepoint import SinglePointCalculator
from ase.io import read, write

from atst_tools.utils.config import ConfigLoader


EXAMPLE = Path("examples/01_neb_Li-Si")
SPEC = importlib.util.spec_from_file_location("li_si_staged", EXAMPLE / "staged_d2s.py")
STAGED = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STAGED)


def evaluated_band(path: Path):
    """Write a complete band with its energy peak at the second interior image."""
    band = read(EXAMPLE / "inputs/init_neb_chain.traj", index=":")
    for atoms, energy in zip(band, (-10.0, -9.8, -9.4, -9.7, -10.0)):
        atoms.calc = SinglePointCalculator(atoms, energy=energy, forces=np.zeros((len(atoms), 3)))
    write(path, band)
    return band


def test_prepare_removes_historical_results_and_keeps_apns_mapping(tmp_path):
    config = ConfigLoader.load(str(STAGED.prepare(tmp_path)))
    assert ConfigLoader.validate(config)
    for label in ("IS", "FS"):
        atoms = read(tmp_path / f"{label}.extxyz")
        assert atoms.calc is None
        assert atoms.get_chemical_formula() == "LiSi64"
    assert config["calculator"]["abacus"]["mpi"] == 1
    assert config["calculation"]["make"]["no_align"] is True
    assert config["calculation"]["endpoint_optimization"]["enabled"] is True
    assert config["calculator"]["abacus"]["parameters"]["basissets"]["Li"] == "Li_gga_9au_100Ry_4s1p.orb"
    for filename in ("config.yaml", "config_parallel_long.yaml", "config_parallel_smoke.yaml"):
        direct = ConfigLoader.load(str(EXAMPLE / filename))
        assert direct["calculation"]["endpoint_singlepoint"] == "always"
    direct = ConfigLoader.load(str(EXAMPLE / "config.yaml"))
    assert direct["calculation"]["endpoint_optimization"]["skip_if_has_results"] is False


def test_coarse_reuses_only_endpoints_and_refinement_uses_actual_peak(tmp_path):
    source = tmp_path / "full.traj"
    band = evaluated_band(source)
    earlier = []
    for index, image in enumerate(band):
        atoms = image.copy()
        atoms.calc = SinglePointCalculator(
            atoms, energy=-8.0 if index == 1 else -10.0,
            forces=np.zeros((len(atoms), 3)),
        )
        earlier.append(atoms)
    write(source, earlier + band)
    coarse_dir = tmp_path / "coarse"
    config = ConfigLoader.load(str(STAGED.coarse(source, coarse_dir)))
    assert ConfigLoader.validate(config)
    assert config["calculation"]["make"]["method"] == "IDPP"
    assert "init_chain" not in config["calculation"]
    assert config["calculation"]["fmax"] == 0.8
    assert read(coarse_dir / "IS.extxyz").get_potential_energy() == -10.0
    configs = STAGED.refine(source, tmp_path / "refine")
    for path in configs:
        config = ConfigLoader.load(str(path))
        assert ConfigLoader.validate(config)
        atoms = read(config["calculation"]["init_structure"])
        np.testing.assert_allclose(atoms.positions, band[2].positions, atol=1e-8, rtol=0)
        assert atoms.calc is None
        assert config["calculation"]["fmax"] == 0.05
        assert config["calculation"]["max_steps"] == 60
        if config["calculation"]["type"] == "ccqn":
            assert config["calculation"]["e_vector_method"] == "interp"
            assert config["calculation"]["hessian"] is False
            np.testing.assert_allclose(read(config["calculation"]["product_file"]).positions,
                                       band[-1].positions, atol=1e-8, rtol=0)


def test_handoff_rejects_incomplete_band(tmp_path):
    source = tmp_path / "partial.traj"
    band = evaluated_band(tmp_path / "full.traj")
    write(source, band[:-1])
    with pytest.raises(ValueError, match="complete five-image"):
        STAGED.coarse(source, tmp_path / "coarse")


def test_autoneb_starts_from_three_frames_and_preserves_only_endpoint_results(tmp_path):
    source = tmp_path / "coarse.traj"
    band = evaluated_band(source)
    path = STAGED.autoneb(source, tmp_path / "autoneb")
    config = ConfigLoader.load(str(path))
    assert ConfigLoader.validate(config)
    calculation = config["calculation"]
    assert calculation["type"] == "autoneb"
    assert calculation["n_simul"] == 2 and calculation["n_max"] == 5
    assert calculation["parallel"] is True
    assert calculation["fmax"] == [0.20, 0.05]
    assert calculation["maxsteps"] == 30
    assert calculation["endpoint_singlepoint"] == "never"
    assert config["calculator"]["abacus"]["mpi"] == 1
    frames = read(calculation["init_chain"], index=":")
    assert len(frames) == 3
    for actual, original in zip(frames, (band[0], band[2], band[-1])):
        np.testing.assert_allclose(actual.positions, original.positions)
    assert frames[1].calc is None
    for actual, original in ((frames[0], band[0]), (frames[-1], band[-1])):
        assert actual.get_potential_energy() == original.get_potential_energy()
        np.testing.assert_array_equal(actual.get_forces(), original.get_forces())
