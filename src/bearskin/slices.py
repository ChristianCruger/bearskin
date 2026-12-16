"""Cut a mesh of solid elements with a plane, and show the stresses on the cut.

A solid model has no section forces to print and no surface to draw a result
on, so the stresses inside it are hard to show. A slice is the drawing an
engineer would make by hand: a plane through the solid, the polygon each
element leaves on it, and the stress state on that polygon.

Three halves, data before pictures:

* :func:`cut` is pure geometry. It takes nodes, elements and stresses and
  returns a :class:`Slice`. It knows nothing of SOFiSTiK, and is tested
  without it.
* :func:`read` takes the three from a :class:`~bearskin.cdb.Database`.
* :func:`plot` draws a slice with matplotlib: a colour field of one stress
  component, and a cross of the in-plane principal stresses on each polygon,
  red for tension and blue for compression.

Two families of stress live on a cut, and the slice reports both, in the
plane's axes ``u``, ``v`` and the normal ``n``:

* **In the plane**: ``s_uu``, ``s_vv`` and ``t_uv``, and from them the
  principal stresses ``s_1 >= s_2`` and the angle of ``s_1`` from ``u``.
  These are the 2D plane-stress picture: how a load spreads through the
  solid, where it splits, where it arches.
* **On the plane**: the traction, ``s_nn`` normal to the cut and ``t_nu``,
  ``t_nv`` along it. Integrated over the cut, these are the section forces,
  :meth:`Slice.resultant`, which is what the cut would be cut *for* in a
  hand calculation, and what checks it.

Stresses are linear along each edge between the values at its two nodes, so
a polygon's field is linear between its vertices and the integrals are
exact for it. Two sources of stress, and neither is right everywhere:

* **Nodal stresses** (key ``311/LC``, the default) are smoothed across the
  elements at each node. The field is continuous and linear inside each
  element, so it draws well and catches a bending moment: the hexahedral
  beam of ``volume_beam.py`` gives qL2/8 to 0.1 %. But a node is the mean
  of the elements round it, so where the stress jumps between two layers of
  elements -- under a nodal load -- a cut inside the layer reads a blend of
  the two, and equilibrium is lost. Under the patch of
  ``brick_compression.py``, a cut inside the bottom layer carries 3712.5 kN
  of the 3960 kN, which is the mean of the two layers' shear.
* **Element stresses** (key ``310/LC``) are each element's value at its
  centre, constant on its polygon. That cut carries 3960.0 kN. But a
  constant per element is the midpoint rule across the section, and loses
  a factor 1 - 1/n2 of a bending moment over n elements: 2.8 % for the six
  layers of the beam.

So draw from the nodes, and take section forces near a concentrated load
from the elements.

**Strains too**, from :func:`read_strains`: the same cut and the same
drawing, ``e_uu`` for ``s_uu`` and so on. The database stores strains only
per element (key ``313/LC``), so a strain slice is constant on each polygon.
Its shear strains are engineering strains, ``g_uv = 2 e_uv``, as SOFiSTiK
stores them: tau / gamma is the shear modulus in every element of
``brick_compression.py``. A strain slice has no section forces, so
:meth:`Slice.resultant` refuses one.

Everything is in the units the database stores: m, kN/m2, and strain as a
plain number. :func:`plot` alone draws N/mm2 and per mille. Needs numpy, and matplotlib for :func:`plot`: ``pip
install bearskin[results]``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Iterable, Literal, Mapping, Sequence

try:
    import numpy as np
except ImportError:  # pragma: no cover - the message is the point
    raise ImportError(
        "bearskin.slices needs numpy; install it with: pip install bearskin[results]"
    ) from None

if TYPE_CHECKING:
    import pandas

    from .cdb import Database

__all__ = [
    "FIELDS", "STRAIN", "STRAIN_FIELDS", "STRESS", "Plane", "Polygon", "Quantity",
    "Resultant", "Slice", "cut", "plot", "read", "read_strains",
]

Vector = tuple[float, float, float]

#: The stress components a slice holds for each vertex, in this order.
FIELDS = ("s_uu", "s_vv", "t_uv", "s_nn", "t_nu", "t_nv", "s_1", "s_2", "angle")

#: The same for strains. ``g_*`` are engineering shear strains, twice the
#: tensor component.
STRAIN_FIELDS = ("e_uu", "e_vv", "g_uv", "e_nn", "g_nu", "g_nv", "e_1", "e_2", "angle")


@dataclass(frozen=True)
class Quantity:
    """What a slice holds: the names, the units, and how shear is counted.

    shear is the factor between the shear values given and the tensor
    component: 1 for a stress, 2 for an engineering shear strain. drawn
    is the unit :func:`plot` uses, ``scale`` times the stored value.
    """

    name: str
    fields: tuple[str, ...]
    unit: str
    drawn: str
    scale: float
    shear: float
    labels: tuple[str, ...]


STRESS = Quantity(
    "stress", FIELDS, "kN/m2", "N/mm²", 1e-3, 1.0,
    ("σ_uu", "σ_vv", "τ_uv", "σ_nn", "τ_nu", "τ_nv", "σ_1", "σ_2"),
)
STRAIN = Quantity(
    "strain", STRAIN_FIELDS, "-", "‰", 1e3, 2.0,
    ("ε_uu", "ε_vv", "γ_uv", "ε_nn", "γ_nu", "γ_nv", "ε_1", "ε_2"),
)
_QUANTITIES = {"stress": STRESS, "strain": STRAIN}

#: A distance below which a node lies on the plane, in m.
_ON_PLANE = 1e-9

_AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def _unit(vector: Sequence[float]) -> Any:
    array = np.asarray(vector, dtype=float)
    length = float(np.linalg.norm(array))
    if length == 0:
        raise ValueError(f"a direction cannot be zero: {tuple(vector)}")
    return array / length


@dataclass(frozen=True)
class Plane:
    """A cutting plane, and how it is drawn.

    origin is a point on the plane and normal the direction it faces, both
    global. up is the global direction drawn upwards on the page; it is
    projected into the plane, so it need only not be the normal. The
    drawing is seen from the side the normal points to, with ``u`` to the
    right and ``v`` up, so ``u``, ``v``, ``n`` are right-handed.

    A model whose gravity is +z (``GDIR POSZ``, SOFiSTiK's default) wants
    ``up=(0, 0, -1)``, or the drawing is upside down.
    """

    origin: Vector
    normal: Vector
    up: Vector = (0.0, 0.0, 1.0)

    @classmethod
    def at(
        cls,
        *,
        x: float | None = None,
        y: float | None = None,
        z: float | None = None,
        up: Vector | None = None,
    ) -> "Plane":
        """The plane normal to one global axis: ``Plane.at(x=4.0)``.

        up defaults to +z for a cut at an x or y, and to +y for a cut at a
        z.
        """
        given = {axis: at for axis, at in (("x", x), ("y", y), ("z", z)) if at is not None}
        if len(given) != 1:
            raise TypeError("give exactly one of x=, y= and z=")
        (axis, at), = given.items()
        normal = _AXES[axis]
        origin = tuple(at * c for c in normal)
        default = _AXES["y"] if axis == "z" else _AXES["z"]
        return cls(origin, normal, up or default)  # type: ignore[arg-type]

    def basis(self) -> Any:
        """The rows ``u``, ``v``, ``n`` as a 3 x 3 array of unit vectors."""
        n = _unit(self.normal)
        up = np.asarray(self.up, dtype=float)
        v = up - np.dot(up, n) * n
        if np.linalg.norm(v) < 1e-12:
            raise ValueError(f"up {self.up} is normal to the plane; it cannot be drawn upwards")
        v = _unit(v)
        u = np.cross(v, n)
        return np.vstack([u, v, n])


@dataclass(frozen=True)
class Polygon:
    """What one element leaves on the cut.

    ``uv`` is the outline, counter-clockwise, in the plane's axes (m), and
    ``values`` the stresses or strains at its vertices, one row each,
    columns as :data:`FIELDS` or :data:`STRAIN_FIELDS`. shear is the
    quantity's factor between a shear value and its tensor component.
    """

    element: int
    uv: Any
    values: Any
    shear: float = 1.0

    @property
    def area(self) -> float:
        return float(sum(a for a, *_ in self._triangles()))

    def _triangles(self) -> Iterable[tuple[float, Any, Any]]:
        """A fan of triangles: area, corners (3 x 2), values (3 x n).

        The fan meets at the mean of the vertices, which carries the mean of
        their values, and not at the first vertex. A fan from a vertex picks
        one diagonal of a quadrilateral, and which vertex is first depends
        on how the plane is drawn: under a bilinear field the two diagonals
        integrate differently, and the section forces of one cut changed
        with ``up``. The mean is the same however the outline is numbered.
        The field is still exact where it is linear, because a linear
        field's value at the mean point is the mean of its values; and it
        integrates a bilinear one exactly over a parallelogram.
        """
        apex = self.uv.mean(axis=0)
        middle = self.values.mean(axis=0)
        count = len(self.uv)
        for i in range(count):
            j = (i + 1) % count
            corners = np.vstack([apex, self.uv[i], self.uv[j]])
            (x0, y0), (x1, y1), (x2, y2) = corners
            area = 0.5 * ((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
            yield area, corners, np.vstack([middle, self.values[i], self.values[j]])

    def integral(self, weight: Literal["1", "u", "v"] = "1") -> Any:
        """The integral of each value over the polygon, times 1, u or v.

        Exact for a field linear on each fan triangle: the integral of the
        product of two linear functions is A/12 (sum f_i g_i + sum f sum g).
        Only the six components integrate to anything meaningful; the
        principal values and the angle are not linear in them.
        """
        total = np.zeros(self.values.shape[1])
        for area, corners, values in self._triangles():
            if weight == "1":
                total += area * values.sum(axis=0) / 3
            else:
                g = corners[:, 0 if weight == "u" else 1]
                total += area / 12 * (g @ values + g.sum() * values.sum(axis=0))
        return total

    def mean(self) -> Any:
        """The values averaged over the polygon, principal ones recomputed."""
        area = self.area
        plane = self.integral()[:6] / area if area else self.values[:, :6].mean(axis=0)
        principal = _principal(plane[0], plane[1], plane[2] / self.shear)
        return np.concatenate([plane, principal])

    def centroid(self) -> Any:
        area = self.area
        ones = Polygon(self.element, self.uv, np.ones((len(self.uv), 1)))
        return np.array([ones.integral("u")[0], ones.integral("v")[0]]) / area


@dataclass(frozen=True)
class Resultant:
    """The section forces on a cut: the traction integrated over it.

    In the plane's axes, acting on the part the normal points **away** from,
    as a section force is: ``n`` (kN) normal to the cut, positive in
    tension; ``vu`` and ``vv`` (kN) along it; ``mu`` and ``mv`` (kNm), the
    moments about the ``u`` and ``v`` axes through ``about``; ``mt`` (kNm),
    the torsion about the normal. ``about`` is in the plane's axes (m), and
    ``area`` the area cut (m2). :meth:`force` and :meth:`moment` give the
    same vectors in global axes.
    """

    n: float
    vu: float
    vv: float
    mu: float
    mv: float
    mt: float
    about: tuple[float, float]
    area: float
    basis: Any = field(repr=False)

    def force(self) -> Any:
        """The force as a global vector (kN)."""
        return np.array([self.vu, self.vv, self.n]) @ self.basis

    def moment(self) -> Any:
        """The moment about ``about`` as a global vector (kNm)."""
        return np.array([self.mu, self.mv, self.mt]) @ self.basis


@dataclass(frozen=True)
class Slice:
    """The polygons a plane cuts from a mesh, and the stresses or strains on them."""

    plane: Plane
    polygons: tuple[Polygon, ...]
    case: int | None = None
    quantity: Quantity = STRESS

    def __len__(self) -> int:
        return len(self.polygons)

    @property
    def area(self) -> float:
        return sum(p.area for p in self.polygons)

    def within(
        self,
        u: tuple[float, float] = (-math.inf, math.inf),
        v: tuple[float, float] = (-math.inf, math.inf),
    ) -> "Slice":
        """The polygons whose centroid lies in a window of the plane (m).

        How one part of a cut is taken alone -- one of two beams a plane
        crosses, the web of a section without its flange.
        """
        kept = tuple(
            p for p in self.polygons
            if u[0] <= (c := p.centroid())[0] <= u[1] and v[0] <= c[1] <= v[1]
        )
        return Slice(self.plane, kept, self.case, self.quantity)

    def resultant(self, about: tuple[float, float] | None = None) -> Resultant:
        """The section forces on the cut. See :class:`Resultant`.

        about is the point the moments are taken about, in the plane's axes;
        the centroid of the cut if not given, so that ``n`` adds nothing to
        ``mu`` and ``mv``.
        """
        if self.quantity is not STRESS:
            raise TypeError(f"a slice of {self.quantity.name} has no section forces")
        if not self.polygons:
            raise ValueError("the plane cuts no element")
        area = self.area
        if about is None:
            first: Any = sum(p.centroid() * p.area for p in self.polygons) / area
            about = (float(first[0]), float(first[1]))
        u0, v0 = about
        i_nn, i_nu, i_nv = (FIELDS.index(k) for k in ("s_nn", "t_nu", "t_nv"))
        total: Any = sum(p.integral("1") for p in self.polygons)
        by_u: Any = sum(p.integral("u") for p in self.polygons)
        by_v: Any = sum(p.integral("v") for p in self.polygons)
        # r x t, with r = (u - u0, v - v0, 0) and t = (t_nu, t_nv, s_nn).
        mu = by_v[i_nn] - v0 * total[i_nn]
        mv = -(by_u[i_nn] - u0 * total[i_nn])
        mt = (by_u[i_nv] - u0 * total[i_nv]) - (by_v[i_nu] - v0 * total[i_nu])
        return Resultant(
            n=float(total[i_nn]), vu=float(total[i_nu]), vv=float(total[i_nv]),
            mu=float(mu), mv=float(mv), mt=float(mt),
            about=(float(u0), float(v0)), area=area, basis=self.plane.basis(),
        )

    def frame(self) -> "pandas.DataFrame":
        """One row per polygon: ``element``, ``u``, ``v`` (its centroid,
        m), ``area`` (m2) and the mean of each of the quantity's fields over
        it (:data:`FIELDS` in kN/m2, or :data:`STRAIN_FIELDS`; ``angle`` in
        degrees from ``u`` to the first principal value)."""
        from .cdb import _pandas

        fields = self.quantity.fields
        rows = []
        for p in self.polygons:
            u, v = p.centroid()
            rows.append({
                "element": p.element, "u": float(u), "v": float(v), "area": p.area,
                **dict(zip(fields, (float(x) for x in p.mean()))),
            })
        frame = _pandas().DataFrame(rows, columns=["element", "u", "v", "area", *fields])
        frame.attrs["units"] = {
            "u": "m", "v": "m", "area": "m2", "angle": "deg",
            **{k: self.quantity.unit for k in fields if k != "angle"},
        }
        return frame


# -- the geometry ---------------------------------------------------------------


def _tensor(s: Sequence[float]) -> Any:
    sx, sy, sz, txy, txz, tyz = s
    return np.array([[sx, txy, txz], [txy, sy, tyz], [txz, tyz, sz]], dtype=float)


def _principal(s_uu: float, s_vv: float, t_uv: float) -> Any:
    centre = 0.5 * (s_uu + s_vv)
    radius = math.hypot(0.5 * (s_uu - s_vv), t_uv)
    angle = 0.5 * math.degrees(math.atan2(2 * t_uv, s_uu - s_vv))
    return np.array([centre + radius, centre - radius, angle])


def _on_plane(given: Any, basis: Any, shear: float = 1.0) -> Any:
    """The six global components as the nine of :data:`FIELDS`.

    shear divides the three shear components into tensor components before
    the rotation and multiplies them back after it, so an engineering shear
    strain goes in and comes out as one.
    """
    x, y, z, xy, xz, yz = given
    local = basis @ _tensor((x, y, z, xy / shear, xz / shear, yz / shear)) @ basis.T
    s_uu, s_vv, s_nn = local[0, 0], local[1, 1], local[2, 2]
    t_uv, t_nu, t_nv = local[0, 1], local[2, 0], local[2, 1]
    return np.concatenate([
        [s_uu, s_vv, shear * t_uv, s_nn, shear * t_nu, shear * t_nv],
        _principal(s_uu, s_vv, t_uv),
    ])


def _hull(points: Any) -> list[int]:
    """The indices of a convex outline, counter-clockwise, collinear points dropped."""
    order = sorted(range(len(points)), key=lambda i: (points[i][0], points[i][1]))
    # A point on a face diagonal lies on an edge of the outline, give or take
    # rounding: drop it as collinear, at a tolerance scaled to the element.
    extent = float(np.ptp(points, axis=0).max()) if len(points) else 0.0
    tolerance = 1e-9 * extent * extent

    def turn(o: int, a: int, b: int) -> float:
        (ox, oy), (ax, ay), (bx, by) = points[o], points[a], points[b]
        return float((ax - ox) * (by - oy) - (ay - oy) * (bx - ox))

    lower: list[int] = []
    upper: list[int] = []
    for i in order:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], i) <= tolerance:
            lower.pop()
        lower.append(i)
    for i in reversed(order):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], i) <= tolerance:
            upper.pop()
        upper.append(i)
    return lower[:-1] + upper[:-1]


def _cut_one(
    element: int, xyz: Any, stress: Any, plane_origin: Any, basis: Any, shear: float = 1.0
) -> Polygon | None:
    """The polygon one convex element leaves on the plane, or None.

    Every pair of corners whose distances to the plane change sign is cut
    where the line between them meets it, and the outline is the convex
    hull of those points. For a convex element that is its section exactly:
    a pair that is not an edge -- a face or body diagonal -- gives a point
    inside the outline, which the hull drops. So one rule serves a
    hexahedron, a tetrahedron, and anything else convex.
    """
    distance = (xyz - plane_origin) @ basis[2]
    if distance.min() >= -_ON_PLANE or distance.max() < -_ON_PLANE:
        return None
    points: list[Any] = []
    values: list[Any] = []
    for i, d in enumerate(distance):
        if abs(d) <= _ON_PLANE:
            points.append(xyz[i])
            values.append(stress[i])
    for i in range(len(xyz)):
        for j in range(i + 1, len(xyz)):
            di, dj = distance[i], distance[j]
            if (di > _ON_PLANE and dj < -_ON_PLANE) or (di < -_ON_PLANE and dj > _ON_PLANE):
                t = di / (di - dj)
                points.append(xyz[i] + t * (xyz[j] - xyz[i]))
                values.append(stress[i] + t * (stress[j] - stress[i]))
    if len(points) < 3:
        return None
    uv = (np.asarray(points) - plane_origin) @ basis[:2].T
    outline = _hull(uv)
    if len(outline) < 3:
        return None
    on_plane = np.array([_on_plane(values[i], basis, shear) for i in outline])
    polygon = Polygon(element, uv[outline], on_plane, shear)
    return polygon if polygon.area > 0 else None


def cut(
    plane: Plane,
    nodes: Mapping[int, Sequence[float]],
    elements: Mapping[int, Sequence[int]],
    stresses: Mapping[int, Sequence[float]],
    *,
    at: Literal["nodes", "elements"] = "nodes",
    case: int | None = None,
    quantity: Literal["stress", "strain"] = "stress",
) -> Slice:
    """Cut a mesh of convex solid elements with a plane.

    nodes maps a node number to its global ``(x, y, z)``, elements an
    element number to its node numbers, and stresses gives the global
    ``(sigx, sigy, sigz, tvxy, tvxz, tvyz)`` either per node or per
    element, as at says. With quantity ``"strain"`` they are the strains
    ``(epsx, epsy, epsz, gxy, gxz, gyz)`` instead, the shear ones
    engineering strains. An element whose values are missing is skipped,
    which is how a slice is taken through one group of a larger mesh.

    A plane through a layer of nodes cuts each face there once, from the
    element **behind** it (on the side the normal points away from). A
    plane on the front face of the mesh, with nothing behind it, therefore
    cuts nothing: turn the normal round.
    """
    kind = _QUANTITIES[quantity]
    basis = plane.basis()
    origin = np.asarray(plane.origin, dtype=float)
    normal = basis[2]
    polygons: list[Polygon] = []
    for element, corners in elements.items():
        if at == "elements":
            if element not in stresses:
                continue
            stress = np.tile(np.asarray(stresses[element], dtype=float), (len(corners), 1))
        else:
            if any(n not in stresses for n in corners):
                continue
            stress = np.array([stresses[n] for n in corners], dtype=float)
        xyz = np.array([nodes[n] for n in corners], dtype=float)
        # Cheap rejection before the pairs: most elements are nowhere near.
        # An element that only touches the plane from in front is left out,
        # so a plane through a layer of nodes takes each face once, from the
        # element behind it, and not twice.
        distance = (xyz - origin) @ normal
        if distance.min() >= -_ON_PLANE or distance.max() < -_ON_PLANE:
            continue
        polygon = _cut_one(element, xyz, stress, origin, basis, kind.shear)
        if polygon is not None:
            polygons.append(polygon)
    return Slice(plane, tuple(polygons), case, kind)


def read(
    database: "Database",
    case: Any,
    plane: Plane,
    *,
    at: Literal["nodes", "elements"] = "nodes",
    groups: Iterable[int] | None = None,
) -> Slice:
    """Cut the solid elements of a results database.

    at chooses the stresses: ``"nodes"`` (key ``311/LC``, smoothed, the
    field continuous across elements) or ``"elements"`` (key ``310/LC``,
    the value at each element's centre, constant on its polygon). The
    module docstring says what each costs a section force. groups
    limits a nodal slice to the stresses of those groups. A node shared by
    two groups is otherwise given the mean of their values, which smooths
    the jump at a joint between two materials; take the groups one at a
    time to keep it.
    """
    from .cdb import _numbered

    number = _numbered(case, "load_case")
    nodes, elements = _mesh(database)
    keys = ("sigx", "sigy", "sigz", "tvxy", "tvxz", "tvyz")
    stresses: dict[int, Any] = {}
    if at == "elements":
        for r in database.records("CBRIC_STR", number):
            stresses[r["nr"]] = [r[k] for k in keys]
    else:
        wanted = None if groups is None else set(groups)
        sums: dict[int, list[Any]] = {}
        for r in database.records("CBRIC_NST", number):
            if r["nr"] == 0 or (wanted is not None and r["ng"] not in wanted):
                continue
            sums.setdefault(r["nr"], []).append([r[k] for k in keys])
        stresses = {n: np.mean(v, axis=0) for n, v in sums.items()}
    if not stresses:
        raise LookupError(f"load case {number} stores no stresses of solid elements")
    return cut(plane, nodes, elements, stresses, at=at, case=number)


def read_strains(database: "Database", case: Any, plane: Plane) -> Slice:
    """Cut the solid elements of a results database, for their strains.

    Each element's strain at its centre (key ``313/LC``), constant on its
    polygon: the database stores no nodal strains, so there is no ``at=``.
    The fields are :data:`STRAIN_FIELDS`; the shear strains are engineering
    strains.
    """
    from .cdb import _numbered

    number = _numbered(case, "load_case")
    nodes, elements = _mesh(database)
    keys = ("epsx", "epsy", "epsz", "epsxy", "epsxz", "epsyz")
    strains = {r["nr"]: [r[k] for k in keys] for r in database.records("CBRIC_EPS", number)}
    if not strains:
        raise LookupError(f"load case {number} stores no strains of solid elements")
    return cut(plane, nodes, elements, strains, at="elements", case=number, quantity="strain")


def _mesh(database: "Database") -> tuple[dict[int, Any], dict[int, tuple[int, ...]]]:
    nodes = {r["nr"]: tuple(r["xyz"]) for r in database.records("CNODE", 0)}
    elements = {b["nr"]: _corners(b["node"]) for b in database.records("CBRIC", 0)}
    return nodes, elements


def _corners(stored: Sequence[int]) -> tuple[int, ...]:
    return tuple(dict.fromkeys(n for n in stored if n))


# -- the drawing ----------------------------------------------------------------

#: Tension and compression, as SOFiSTiK's own principal stress plots draw them.
TENSION = "#c0392b"
COMPRESSION = "#1f5fa8"


def plot(
    slice_: Slice,
    field: str = "s_nn",
    *,
    ax: Any = None,
    principal: bool = True,
    scale: float | None = None,
    cmap: str = "RdBu_r",
    title: str | None = None,
) -> Any:
    """Draw a slice: one stress component in colour, principal crosses on top.

    field is one of the slice's fields but ``angle``: :data:`FIELDS`, or
    :data:`STRAIN_FIELDS` for a slice of strains. A stress is drawn in
    N/mm2 and a strain in per mille. The colour scale is centred on zero,
    so white is nothing, red tension or extension and blue compression or
    shortening. principal draws the two in-plane
    principal stresses of each polygon as a cross at its centroid, each arm
    as long as its stress and coloured by its sign; scale is the arm length
    in m per drawn unit, chosen so the largest arm fits its polygon if not
    given. Returns the matplotlib ``Axes``.
    """
    kind = slice_.quantity
    if field not in kind.fields or field == "angle":
        names = ", ".join(kind.fields[:-1])
        raise ValueError(f"a slice of {kind.name} draws one of {names}, not {field!r}")
    try:
        import matplotlib.pyplot as plt
        from matplotlib.collections import LineCollection
        from matplotlib.colors import TwoSlopeNorm
        from matplotlib.tri import Triangulation
    except ImportError:
        raise ImportError(
            "plotting a slice needs matplotlib; install it with: pip install bearskin[results]"
        ) from None
    if not slice_.polygons:
        raise ValueError("the plane cuts no element; there is nothing to draw")
    if ax is None:
        _, ax = plt.subplots(figsize=(8, 6))

    column = kind.fields.index(field)
    xy, triangles, z = _drawn(slice_, column)
    z = z * kind.scale
    bound = max(float(np.abs(z).max()), 1e-12)
    mesh = ax.tripcolor(
        Triangulation(xy[:, 0], xy[:, 1], triangles), z, shading="gouraud",
        cmap=cmap, norm=TwoSlopeNorm(0.0, -bound, bound),
    )
    outlines = [np.vstack([p.uv, p.uv[:1]]) for p in slice_.polygons]
    ax.add_collection(LineCollection(outlines, colors="0.6", linewidths=0.3))
    ax.figure.colorbar(mesh, ax=ax, label=f"{kind.labels[column]} [{kind.drawn}]", shrink=0.8)

    if principal:
        means = [(p.centroid(), p.mean(), p.area) for p in slice_.polygons]
        largest = max(max(abs(m[6]), abs(m[7])) for _, m, _ in means) * kind.scale
        if scale is None:
            size = float(np.median([math.sqrt(a) for *_, a in means]))
            scale = 0.9 * size / largest if largest else 1.0
        segments, colours = [], []
        for centre, m, _ in means:
            angle = math.radians(m[8])
            for value, theta in ((m[6], angle), (m[7], angle + math.pi / 2)):
                half = 0.5 * scale * abs(value) * kind.scale
                d = np.array([math.cos(theta), math.sin(theta)]) * half
                segments.append([centre - d, centre + d])
                colours.append(TENSION if value > 0 else COMPRESSION)
        ax.add_collection(LineCollection(segments, colors=colours, linewidths=1.5))

    ax.set_aspect("equal")
    ax.autoscale_view()
    ax.set_xlabel(f"u = {_axis(slice_.plane.basis()[0])} [m]")
    ax.set_ylabel(f"v = {_axis(slice_.plane.basis()[1])} [m]")
    if title is None:
        n = slice_.plane.basis()[2]
        where = " ".join(f"{c + 0.0:g}" for c in slice_.plane.origin)
        case = f"load case {slice_.case}, " if slice_.case is not None else ""
        title = f"{case}cut through ({where}), normal {_axis(n)}"
    ax.set_title(title)
    return ax


#: How many times _drawn divides each side of a fan triangle.
_REFINE = 4


def _drawn(slice_: Slice, column: int, refine: int = _REFINE) -> tuple[Any, Any, Any]:
    """The points, triangles and values that draw one field of a slice.

    Each fan triangle of each polygon is divided ``refine`` times along
    each side. The six components are interpolated to every point, and
    the field is worked out there from them. A principal value is not
    linear in the components, so interpolating the principal values of the
    vertices would draw stress where there is none: a field that changes
    sign across a polygon has the same principal value at every vertex
    and none along its middle.
    """
    steps = [
        (i, j) for i in range(refine + 1) for j in range(refine + 1 - i)
    ]
    index = {step: n for n, step in enumerate(steps)}
    local = [
        triangle
        for i in range(refine) for j in range(refine - i)
        for triangle in (
            [index[i, j], index[i + 1, j], index[i, j + 1]],
            *([[index[i + 1, j], index[i + 1, j + 1], index[i, j + 1]]]
              if i + j + 1 < refine else []),
        )
    ]
    weights = np.array([[1 - (i + j) / refine, i / refine, j / refine] for i, j in steps])
    points: list[Any] = []
    values: list[Any] = []
    triangles: list[list[int]] = []
    for p in slice_.polygons:
        for _, corners, at_corners in p._triangles():
            first = len(points)
            points.extend(weights @ corners)
            tensor = weights @ at_corners[:, :6]
            if column < 6:
                values.extend(tensor[:, column])
            else:
                principal = [_principal(t[0], t[1], t[2] / p.shear) for t in tensor]
                values.extend(row[column - 6] for row in principal)
            triangles.extend([first + a, first + b, first + c] for a, b, c in local)
    return np.asarray(points), triangles, np.asarray(values, dtype=float)


def _axis(vector: Any) -> str:
    """A unit vector as a global axis name where it is one, else its components."""
    for name, axis in _AXES.items():
        for sign in (1, -1):
            if np.allclose(vector, sign * np.asarray(axis)):
                return ("+" if sign > 0 else "-") + name
    return "(" + ", ".join(f"{c:.2f}" for c in vector) + ")"
