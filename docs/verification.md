# How bearskin is verified

[Example catalogue](../examples/README.md) · [Development setup](../README.md#development-setup)

The full comparisons run on Windows with SOFiSTiK 2027. The tests read the
vendor examples from the local installation. CI runs a smaller suite without
SOFiSTiK, so a green CI run alone does not establish numerical agreement.

## What the tests compare

| Model | Evidence |
| --- | --- |
| [Two-span tutorial](../tests/test_tutorial.py) | The script matches the tutorial, including the reported forces and reactions. The tutorial also derives the expected values by hand. |
| [Continuous beam](../tests/test_continuous_beam.py) | The generated deck matches the supplied VIKTOR example byte for byte, including its implicit gravity setting. |
| [Wommelsdorff beam](../tests/test_wommelsdorf.py) | All 114 design rows agree to the precision SOFiSTiK prints. |
| [Punching shear](../tests/test_punching.py) | A slab supported by a central column matches the printed quantities of the reference punching check. |
| [Composite girder](../tests/test_composite_beam.py) | With matching meshes, AQB stresses agree as the section grows through the stages. |
| [Concrete block](../tests/test_brick_compression.py) | Nodal displacements and reactions agree for a patch load on 500 hexahedra. |
| [Volume beam](../tests/test_volume_beam.py) | Integrated forces and design results for the hexahedral beam agree to the printed digit. |
| [Modular bridge](../tests/test_quad_bridge.py) | The six-module project produces the same deck as the single-file T-beam model. |
| [Integral bridge](../tests/test_integral_bridge.py) | Independent hand calculations check the printed load sums for the staged model. |

The tests also run one model, a steel cantilever on a rolled profile, in every
SOFiSTiK release that is installed. It has run in 2026 and 2027. The
comparisons above run only in the newest.

## Reproduce a comparison

After [development setup](../README.md#development-setup), run a single test
file or the full suite. The `-rs` option lists skipped tests and their reasons.

```powershell
python -m pytest -rs tests/test_wommelsdorf.py
python -m pytest -rs
```

These comparisons cover specific models and outputs. The engineer remains
responsible for checking each model, generated input and result.
