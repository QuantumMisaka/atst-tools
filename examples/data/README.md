# Example pseudopotentials and orbitals

The Li–Si NEB example uses **ABACUS-APNS-PPORBs-v1**, efficiency orbitals:

| Element | Pseudopotential | Orbital |
| --- | --- | --- |
| Li | `Li.upf` | `Li_gga_9au_100Ry_4s1p.orb` |
| Si | `Si.upf` | `Si_gga_7au_100Ry_2s2p1d.orb` |

These files are copied from the `PP/` and `ORB/` directories of
`QuantumMisaka/abacus-pp-orb`, whose README records the APNS dataset provenance
(AISSquare dataset 326), at commit
`f4711b7ed8a5ac1a4f6d4a28683eeef3328e7908`. Both orbitals declare a 100 Ry cutoff.

Other examples retain their explicitly named resources. Historical reference
results retain the numerical values and resource conditions of their original runs.
