"""Searchable index of example paths relative to the repository."""

EXAMPLES = {
    "tutorial.py": "Build a two-span beam and check reactions by hand",
    "beam_results.py": "Read beam forces and reactions by handle",
    "continuous_beam.py": "Reproduce the vendor beam deck byte for byte",
    "polygon_section.py": "Define a polygon section with bars and shear cuts",
    "wommelsdorf_beam.py": "Design a rectangular concrete beam",
    "wommelsdorf_tbeam.py": "Design a reinforced concrete T-beam",
    "quad_tbeam.py": "Integrate shell forces for T-beam design",
    "buckling_bar.py": "Calculate buckling modes of a bar",
    "integral_bridge": "Build an integral bridge in construction stages",
    "quad_bridge": "Split the T-beam model across Python modules",
    "post_tensioned_bridge.py": "Design a staged bridge with prestressing tendons",
    "alignment.py": "Follow a curved, climbing alignment",
    "varying_section.py": "Vary a section along a bridge axis",
    "composite_beam.py": "Cast a deck on a precast girder",
    "creep_two_span.py": "Study creep in a two-span beam",
    "secondary_groups.py": "Organise elements into secondary groups",
    "punching_check.py": "Check punching shear in a flat slab",
    "plate_buckling.py": "Investigate plate buckling",
    "bed_uplift.py": "Model uplift on elastic bedding",
    "bedded_footing.py": "Analyse a footing on compression-only bedding",
    "fibre_slab_on_grade.py": "Apply a wheel load to a fibre concrete slab",
    "steel_fibre_concrete.py": "Model nonlinear steel fibre concrete",
    "steel_fibre_design.py": "Design steel fibre concrete with BEMESS",
    "brick_compression.py": "Mesh and design a concrete block in compression",
    "brick_slices.py": "Plot stress slices through a solid block",
    "brick_cantilever.py": "Integrate brick stresses into shell forces",
    "stack_shell.py": "Compare solid and shell cantilever models",
    "volume_beam.py": "Recover beam forces from volume elements",
    "smeared_girder.py": "Study a cracked girder with solid elements",
    "mohr_cube.py": "Load a cube of Mohr-Coulomb soil to failure",
}


def examples_for(query: str) -> int:
    """List matching examples without importing or executing a model."""
    print("From the repository root, try: bearskin view examples/tutorial.py")
    found = False
    for name, task in EXAMPLES.items():
        if query.casefold() in f"{name} {task}".casefold():
            print(f"examples/{name:<28}  {task}")
            found = True
    if not found:
        print(f"No examples match {query!r}. Run 'bearskin examples' for all models.")
    return 0 if found else 1
