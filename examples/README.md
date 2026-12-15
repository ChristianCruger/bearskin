# Choose an example

Run these commands from the repository root after [installation](../README.md#try-your-first-model).

```powershell
bearskin examples beam
bearskin view examples/tutorial.py
bearskin check examples/integral_bridge
```

Select a picture to open its Python source. The [tutorial](../docs/tutorial.md)
walks through the first model and checks the result by hand.

| Two-span beam | Post-tensioned bridge | Solid block |
| --- | --- | --- |
| [![Live load on span one](../docs/gallery/tutorial.png)](tutorial.py) | [![Tendon profiles](../docs/gallery/post_tensioned_bridge.png)](post_tensioned_bridge.py) | [![Brick mesh](../docs/gallery/brick_compression.png)](brick_compression.py) |
| **Punching shear** | **Varying section** | **Shell T-beam** |
| [![Column support](../docs/gallery/punching_check.png)](punching_check.py) | [![Section variation](../docs/gallery/varying_section.png)](varying_section.py) | [![Flange and web](../docs/gallery/quad_tbeam.png)](quad_tbeam.py) |

## Getting started

| Engineering task | Example |
| --- | --- |
| Build a two-span beam and check reactions by hand | [`tutorial.py`](tutorial.py) |
| Read beam forces and reactions by handle | [`beam_results.py`](beam_results.py) |
| Reproduce the vendor beam deck byte for byte | [`continuous_beam.py`](continuous_beam.py) |

## Beams and sections

| Engineering task | Example |
| --- | --- |
| Define a polygon section with bars and shear cuts | [`polygon_section.py`](polygon_section.py) |
| Design a rectangular concrete beam | [`wommelsdorf_beam.py`](wommelsdorf_beam.py) |
| Design a reinforced concrete T-beam | [`wommelsdorf_tbeam.py`](wommelsdorf_tbeam.py) |
| Integrate shell forces for T-beam design | [`quad_tbeam.py`](quad_tbeam.py) |
| Calculate buckling modes of a bar | [`buckling_bar.py`](buckling_bar.py) |

## Bridges and stages

| Engineering task | Example |
| --- | --- |
| Build an integral bridge in construction stages | [`integral_bridge`](integral_bridge/) |
| Split the T-beam model across Python modules | [`quad_bridge`](quad_bridge/) |
| Design a staged bridge with prestressing tendons | [`post_tensioned_bridge.py`](post_tensioned_bridge.py) |
| Follow a curved, climbing alignment | [`alignment.py`](alignment.py) |
| Vary a section along a bridge axis | [`varying_section.py`](varying_section.py) |
| Cast a deck on a precast girder | [`composite_beam.py`](composite_beam.py) |
| Study creep in a two-span beam | [`creep_two_span.py`](creep_two_span.py) |
| Organise elements into secondary groups | [`secondary_groups.py`](secondary_groups.py) |

## Slabs and foundations

| Engineering task | Example |
| --- | --- |
| Check punching shear in a flat slab | [`punching_check.py`](punching_check.py) |
| Investigate plate buckling | [`plate_buckling.py`](plate_buckling.py) |
| Model uplift on elastic bedding | [`bed_uplift.py`](bed_uplift.py) |
| Analyse a footing on compression-only bedding | [`bedded_footing.py`](bedded_footing.py) |
| Apply a wheel load to a fibre concrete slab | [`fibre_slab_on_grade.py`](fibre_slab_on_grade.py) |
| Model nonlinear steel fibre concrete | [`steel_fibre_concrete.py`](steel_fibre_concrete.py) |
| Design steel fibre concrete with BEMESS | [`steel_fibre_design.py`](steel_fibre_design.py) |

## Solids and post-processing

| Engineering task | Example |
| --- | --- |
| Mesh and design a concrete block in compression | [`brick_compression.py`](brick_compression.py) |
| Plot stress slices through a solid block | [`brick_slices.py`](brick_slices.py) |
| Integrate brick stresses into shell forces | [`brick_cantilever.py`](brick_cantilever.py) |
| Compare solid and shell cantilever models | [`stack_shell.py`](stack_shell.py) |
| Recover beam forces from volume elements | [`volume_beam.py`](volume_beam.py) |
| Study a cracked girder with solid elements | [`smeared_girder.py`](smeared_girder.py) |
| Load a cube of Mohr-Coulomb soil to failure | [`mohr_cube.py`](mohr_cube.py) |

The continuous beam reference deliberately leaves gravity implicit. Use
`bearskin run examples/continuous_beam.py --no-run` to inspect its deck.
The polygon example defines a section alone, so the 3D viewer has no members
to draw. For post-processing, follow each script's own usage notes.
