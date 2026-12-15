"""Cut the concrete block of ``brick_compression.py`` and draw the stresses.

A model of solid elements prints no section forces, and its stresses live
inside the solid where no plot of the surface reaches them. This script runs
the block, then cuts it twice with :mod:`bearskin.slices` and draws each cut
with the in-plane principal stresses as crosses -- red tension, blue
compression -- over a colour field of one component:

* **A horizontal cut through the middle of the load patch**, ``z = -0.125``.
  It shows the patch pressure spreading into the block, and the tension
  across the load path that splits a block under a concentrated load.
* **A vertical cut through the centre of the patch**, ``y = 0.5``. It shows
  the load turning down into the fixed base.

For the two horizontal cuts it also prints the section forces, which is
what makes a cut checkable. The horizontal cut at mid-depth of the bottom layer,
``z = -0.025``, carries the whole patch load as shear, 12 x 330 kN; the
cut through the patch carries the six nodes above it.

**The drawing and the forces come from different stresses, on purpose.**
The drawing uses the nodal stresses, which are continuous. The forces use
each element's own stress, because the patch loads sit on layers of nodes
and the nodal mean blends the shear of the two layers either side: from
the nodes, the base cut carries 3712.5 kN rather than 3960.
:mod:`bearskin.slices` says more.

Run it::

    pip install -e ".[results]"
    python examples/brick_slices.py out.dat

It writes ``out.dat``, runs SOFiSTiK beside it, and writes one PNG per cut
next to it. Without a path it prints the deck, as every other example does.
"""

from __future__ import annotations

from brick_compression import NODE_LOAD, build

from bearskin.cli import main
from bearskin.run import Result

#: The load case brick_compression.py analyses.
CASE = 2

#: The patch: twelve nodes of NODE_LOAD each.
PATCH_LOAD = 12 * NODE_LOAD


def report(result: Result) -> None:
    """Cut the block, print the section forces, and draw each cut."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from bearskin.slices import Plane, plot, read

    # Z points down in this model, so a vertical cut is drawn with -z up.
    cuts = {
        "plan": (Plane.at(z=-0.125), "s_2"),
        "elevation": (Plane.at(y=0.5, up=(0, 0, -1)), "s_uu"),
        "base": (Plane.at(z=-0.025), "t_nu"),
    }
    with result.database() as db:
        for name, (plane, field) in cuts.items():
            slice_ = read(db, CASE, plane)
            print(f"{name:10} {len(slice_):4} polygons")
            # The elevation lies on a layer of nodes, so its element values
            # come from one side only, and its shear is not the symmetric
            # zero. The two horizontal cuts lie inside a layer.
            if name != "elevation":
                r = read(db, CASE, plane, at="elements").resultant()
                print(f"{'':10} N {r.n:9.1f} kN, Vu {r.vu:9.1f} kN, Vv {r.vv:9.1f} kN")
            ax = plot(slice_, field)
            png = result.dat.with_name(f"{result.dat.stem}_{name}.png")
            ax.figure.savefig(png, dpi=150, bbox_inches="tight")
            plt.close(ax.figure)
            print(f"{'':10} drawn to {png}")
    print(f"the patch carries {PATCH_LOAD:.1f} kN along x")


if __name__ == "__main__":
    raise SystemExit(main(build, after=report))
