"""Layer 3, continued: readable names for the CADINP keywords.

``CTRL SMOO YES`` says nothing without the manual open. This module gives the
options an engineer actually sets a name, a type and a doc comment, so the
editor answers the question instead::

    model.beam.control(moment_smoothing=True, forces="uniaxial")
    model.sofimshc.control(element_size=0.5)
    model.beam.report(all="yes", deflection="full")

emits::

    CTRL SMOO YES
    CTRL AXIA UNIA
    CTRL HMIN 0.5
    ECHO FULL YES
    ECHO DEFL FULL

Two kinds of thing live here. The :class:`ModuleSettings` classes cover whole
``CTRL`` and ``ECHO`` records. The encoders at the end -- :func:`system_type`,
:func:`gravity_direction`, :func:`group_selection` -- cover a single keyword
value inside some other record, and :mod:`bearskin.model` calls them from the
method that owns that record.

**This is hand-written, and it has to be.** The ``.err`` files give the layer-2
generator every command, parameter and enum value, which is why layer 2 is
complete. What they do not give is meaning: nothing in ``beam.err`` says that
``SMOO`` is the support-moment reduction of EN 1992-1-1 5.3.2.2. That lives in
the PDF manuals, in prose. So this layer grows one option at a time, and covers
only what has been needed so far.

Everything absent is still one line away. ``model.control("BEAM", Kw("SHRD"),
Kw("NO"))`` reaches any control record, and ``model.add(...)`` reaches the raw
binding.

Records are emitted in the order the parameters are *declared* below, not the
order they are passed, so two models that set the same options produce the same
deck. Declaration order follows the module manual.

Descriptions are condensed from the SOFiSTiK 2027 module manuals
(``beam.pdf`` 3.3, ``sofimshc_1.pdf`` 3.5, ``bemess_1.pdf`` 3.4 and 3.25).
Defaults are SOFiSTiK's own.
"""

from __future__ import annotations

import difflib
import re
from typing import TYPE_CHECKING, Any, Literal, Mapping, Sequence, TypeAlias, TypeVar

from .values import Keyword, Kw, Number

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .model import Model

#: How much of one report section is printed. ``"off"`` is ``"no"`` for the
#: modules that distinguish them; ``"full"`` and ``"extra"`` add successively
#: more detail.
PrintLevel = Literal["off", "no", "yes", "full", "extra"]

_PRINT_LEVEL = {
    "off": "OFF",
    "no": "NO",
    "yes": "YES",
    "full": "FULL",
    "extra": "EXTR",
}


_T = TypeVar("_T")


def _choice(value: str, table: Mapping[str, _T], what: str) -> _T:
    try:
        return table[value]
    except KeyError:
        valid = sorted(table)
        close = difflib.get_close_matches(str(value), valid, n=3, cutoff=0.6)
        hint = (
            f" (did you mean {', '.join(repr(m) for m in close)}?)"
            if close
            else ""
        )
        raise ValueError(
            f"unknown {what} {value!r}{hint}; use one of {', '.join(valid)}"
        ) from None


def _yes_no(value: bool | None) -> Any:
    """``True`` -> ``YES``. ``None`` means the option was not set."""
    return None if value is None else Kw("YES" if value else "NO")


def _flag(value: bool | None) -> Any:
    """A control that takes 1/0 rather than YES/NO."""
    return None if value is None else int(value)


def _level(value: str | None) -> Any:
    return None if value is None else Kw(_choice(value, _PRINT_LEVEL, "print level"))


def _number(value: float | None) -> Any:
    return value


def _word(value: str | None, table: dict[str, str], what: str) -> Any:
    return None if value is None else Kw(_choice(value, table, what))


class ModuleSettings:
    """The curated control and report settings of one SOFiSTiK module.

    A subclass names the options; this base only writes them out. An option
    left at ``None`` was not set and produces no record.
    """

    module = ""

    def __init__(self, model: Model) -> None:
        self._model = model

    def _controls(self, pairs: Sequence[tuple[str, Any]]) -> None:
        for option, value in pairs:
            if value is not None:
                self._model.control(self.module, Kw(option), value)

    def _reports(self, pairs: Sequence[tuple[str, Any]]) -> None:
        for option, value in pairs:
            if value is not None:
                self._model.echo(self.module, Kw(option), value)


# --------------------------------------------------------------------------
# BEAM
# --------------------------------------------------------------------------

_FORCES = {"uniaxial": "UNIA", "biaxial": "BIAX"}
_CURVATURE = {"analytical": "ANA", "numerical": "NUM"}


class BeamSettings(ModuleSettings):
    """What BEAM calculates, and how much of it is printed."""

    module = "BEAM"

    def control(
        self,
        *,
        moment_smoothing: bool | None = None,
        shear_reduction: bool | None = None,
        forces: Literal["uniaxial", "biaxial"] | None = None,
        net_area: bool | None = None,
        creep_and_shrinkage: bool | None = None,
        minimum_reinforcement: bool | None = None,
        switch_layers_for_hogging: bool | None = None,
        curvature: Literal["analytical", "numerical"] | None = None,
    ) -> None:
        """Set the BEAM design controls. Each option written is one ``CTRL``.

        moment_smoothing (``CTRL SMOO``)
            Reduce or smooth the bending moment over a support. Implements
            EN 1992-1-1 clause 5.3.2.2 for continuous beams, applied to every
            ULS combination before design. A fully restrained support gets the
            reduction to its support-face moment of 5.3.2.2(3); a hinge or
            joint gets the linear smoothing of 5.3.2.2(4). It needs design
            sections of the inner-support-face type on both sides of each
            inner support. Default: on.
        shear_reduction (``CTRL SHRD``)
            Reduce the shear force at supports. Default: on.
        forces (``CTRL AXIA``)
            Which internal forces the design considers. ``"uniaxial"`` uses
            only the main bending direction -- My, Vz and N -- and holds Mz and
            Vy at zero throughout. ``"biaxial"`` also considers Mz and Vy.
            Default: uniaxial.
        net_area (``CTRL NETT``)
            Use the net cross-section area rather than the gross area. Applies
            to the ULS shear and bending reinforcement, and to the first area
            moment used in the uncracked deflection. Default: off, gross.
        creep_and_shrinkage (``CTRL EPCS``)
            Consider creep and shrinkage in the deflection. Default: off.
        minimum_reinforcement (``CTRL AMIN``)
            Use the section's basic reinforcement as a minimum. Off sets every
            longitudinal layer that is not fixed to zero. Default: off.
        switch_layers_for_hogging (``CTRL LSWC``)
            Swap layers 1 and 2 of the section under hogging moment.
            Default: off.
        curvature (``CTRL CURV``)
            How the curvature for the deflection is found. Default: analytical.
        """
        self._controls([
            ("SMOO", _yes_no(moment_smoothing)),
            ("SHRD", _yes_no(shear_reduction)),
            ("AXIA", _word(forces, _FORCES, "force set")),
            ("NETT", _yes_no(net_area)),
            ("EPCS", _yes_no(creep_and_shrinkage)),
            ("AMIN", _yes_no(minimum_reinforcement)),
            ("LSWC", _yes_no(switch_layers_for_hogging)),
            ("CURV", _word(curvature, _CURVATURE, "curvature method")),
        ])

    def report(
        self,
        *,
        all: PrintLevel | None = None,
        materials: PrintLevel | None = None,
        sections: PrintLevel | None = None,
        system: PrintLevel | None = None,
        ultimate: PrintLevel | None = None,
        serviceability: PrintLevel | None = None,
        factors: PrintLevel | None = None,
        combinations: PrintLevel | None = None,
        forces: PrintLevel | None = None,
        reinforcement: PrintLevel | None = None,
        cracks: PrintLevel | None = None,
        deflection: PrintLevel | None = None,
        design_forces: PrintLevel | None = None,
        supports: PrintLevel | None = None,
        summary: PrintLevel | None = None,
    ) -> None:
        """Set how much of the BEAM report is printed. One ``ECHO`` per option.

        all (``ECHO FULL``)
            Every section of the report at once.
        materials (``ECHO MAT``), sections (``ECHO NCS``),
        system (``ECHO SYST``)
            The input the design starts from.
        ultimate (``ECHO ULS``), serviceability (``ECHO SLS``)
            The two design states.
        factors (``ECHO FACT``), combinations (``ECHO COMB``)
            Combination factors, and the combinations themselves.
        forces (``ECHO FORC``), design_forces (``ECHO FORP``)
            Internal forces, and the design forces per position.
        reinforcement (``ECHO RFC``), cracks (``ECHO CRCK``),
        deflection (``ECHO DEFL``)
            The design results.
        supports (``ECHO SUP``), summary (``ECHO SUM``)
            Support reactions, and the summary.
        """
        self._reports([
            ("FULL", _level(all)),
            ("MAT", _level(materials)),
            ("NCS", _level(sections)),
            ("SYST", _level(system)),
            ("ULS", _level(ultimate)),
            ("SLS", _level(serviceability)),
            ("FACT", _level(factors)),
            ("COMB", _level(combinations)),
            ("FORC", _level(forces)),
            ("RFC", _level(reinforcement)),
            ("CRCK", _level(cracks)),
            ("DEFL", _level(deflection)),
            ("FORP", _level(design_forces)),
            ("SUP", _level(supports)),
            ("SUM", _level(summary)),
        ])


# --------------------------------------------------------------------------
# SOFIMSHC
# --------------------------------------------------------------------------

_MESHING = {
    "off": "0",
    "beams": "1",
    "beams_and_shells": "2",
    "beams_shells_and_volumes": "3",
}

Meshing = Literal["off", "beams", "beams_and_shells", "beams_shells_and_volumes"]

# Added to the basic MESH value; sofimshc_1.pdf, CTRL MESH.
_ELEMENT_SHAPE = {"triangular": 32, "quadrilateral": 64}

ElementShape = Literal["triangular", "quadrilateral"]


def _mesh(meshing: str | None, shape: str | None) -> Any:
    if meshing is None or shape is None:
        return _word(meshing, _MESHING, "meshing mode")
    base = int(_choice(meshing, _MESHING, "meshing mode"))
    return Kw(str(base + _choice(shape, _ELEMENT_SHAPE, "element shape")))


class MeshSettings(ModuleSettings):
    """How the finite element mesh is generated, and what SOFiMSHC prints."""

    module = "SOFIMSHC"

    def control(
        self,
        *,
        meshing: Meshing | None = None,
        element_shape: ElementShape | None = None,
        element_size: float | None = None,
        corner_size: float | None = None,
        short_edge_factor: float | None = None,
        progression: float | None = None,
        design_sections: bool | None = None,
        intersection_tolerance: float | None = None,
        first_generated_number: int | None = None,
        delete_unused_lines: bool | None = None,
    ) -> None:
        """Set the SOFiMSHC meshing controls. Each option is one ``CTRL``.

        meshing (``CTRL MESH``)
            What to mesh. Leave it out: ``Model`` derives it from the
            geometry, volumes before areas before lines and points. Give it
            to mesh less than is declared, ``"off"`` included, or after
            ``system("keep")``, where nothing is derived. Meshing also
            switches on the topological analysis and the intersection of
            structural elements.
        element_shape (added to ``CTRL MESH``)
            ``"triangular"`` (+32) or ``"quadrilateral"`` (+64) meshes the
            shells with that element alone: with areas in the model,
            ``element_shape="quadrilateral"`` writes ``CTRL MESH 66``. It is
            added to the meshing value, so where ``meshing`` is stated the
            two go in one call. Default: mixed.
        element_size (``CTRL HMIN``)
            Global element size in metres: the longest a beam element, or the
            edge of a shell or volume element, may be. It is an upper bound
            only. Local geometry may force something smaller, and a single
            structural line can override it through ``sdiv``. Default: 1.0.
        corner_size (``CTRL FINE``)
            Element size at the corners of a structural area. A positive value
            is a mesh size in metres; a negative value is a factor on
            ``element_size``. Default: the same as ``element_size``.
        short_edge_factor (``CTRL EFAC``)
            Mesh density near short edges, as local size over edge length.
            Raise it on a model with many small edges to avoid a large number
            of local refinements; set it to 0 to switch the refinement off.
            Default: 1.4.
        progression (``CTRL PROG``)
            The largest allowed edge-size ratio between two adjacent elements.
            It sets how fast the mesh may coarsen from a local refinement back
            to the global size. Default: 1.5.
        design_sections (``CTRL BSEC``)
            Generate design sections automatically. On, SOFiMSHC adds sections
            at the support faces of beam girders, which is what a
            support-moment rounding needs. Leave it off when the design
            sections are placed by hand, as :meth:`Model.design_line` does.
            Default: off.
        intersection_tolerance (``CTRL TOLG``)
            Intersection tolerance in metres. Default: -0.01.
        first_generated_number (``CTRL NODE``)
            First automatically assigned object number. Default: 1000.
        delete_unused_lines (``CTRL DELN``)
            Delete structural lines no element uses. Default: on.
        """
        if element_shape is not None:
            _choice(element_shape, _ELEMENT_SHAPE, "element shape")
            self._model._element_shape = element_shape if meshing is None else None
        self._controls([
            ("MESH", _mesh(meshing, element_shape)),
            ("HMIN", _number(element_size)),
            ("FINE", _number(corner_size)),
            ("EFAC", _number(short_edge_factor)),
            ("PROG", _number(progression)),
            ("BSEC", _flag(design_sections)),
            ("TOLG", _number(intersection_tolerance)),
            ("NODE", _number(first_generated_number)),
            ("DELN", _flag(delete_unused_lines)),
        ])

    def report(
        self,
        *,
        materials: PrintLevel | None = None,
        sections: PrintLevel | None = None,
        geometry: PrintLevel | None = None,
        nodes: PrintLevel | None = None,
        beams: PrintLevel | None = None,
        shells: PrintLevel | None = None,
        volumes: PrintLevel | None = None,
        supports: PrintLevel | None = None,
        system: PrintLevel | None = None,
        statistics: PrintLevel | None = None,
        warnings: PrintLevel | None = None,
    ) -> None:
        """Set how much of the SOFiMSHC report is printed.

        materials (``ECHO MAT``), sections (``ECHO SECT``),
        geometry (``ECHO GEOM``)
            The input the mesh is built from.
        nodes (``ECHO NODE``), beams (``ECHO BEAM``), shells (``ECHO QUAD``),
        volumes (``ECHO BRIC``)
            The generated elements.
        supports (``ECHO BOUN``), system (``ECHO SYST``),
        statistics (``ECHO STAT``), warnings (``ECHO WARN``)
            Boundary conditions, the system summary, statistics and warnings.
        """
        self._reports([
            ("MAT", _level(materials)),
            ("SECT", _level(sections)),
            ("GEOM", _level(geometry)),
            ("NODE", _level(nodes)),
            ("BEAM", _level(beams)),
            ("QUAD", _level(shells)),
            ("BRIC", _level(volumes)),
            ("BOUN", _level(supports)),
            ("SYST", _level(system)),
            ("STAT", _level(statistics)),
            ("WARN", _level(warnings)),
        ])


# --------------------------------------------------------------------------
# AQUA
# --------------------------------------------------------------------------


#: How AQUA works out the shear properties of a solid section, ``CTRL STYP``
#: (``aqua_1.pdf`` 2.8): a finite element mesh of the section, the default
#: since 2016, or the force method over the shear cuts.
ShearMethod = Literal["finite_elements", "force"]

_SHEAR_METHOD = {"finite_elements": "FEM", "force": "FORC"}


class AquaSettings(ModuleSettings):
    """How AQUA analyses its sections, and what it prints."""

    module = "AQUA"

    def control(self, *, shear_method: ShearMethod | None = None) -> None:
        """Set the AQUA controls. Each option is one ``CTRL``.

        shear_method (``CTRL STYP``)
            How the shear properties of a solid section -- torsional
            constant, shear areas, shear centre -- are worked out:
            ``"finite_elements"`` (``FEM``), a mesh of the section, the
            default; or ``"force"`` (``FORC``), the force method over the
            shear cuts, which is what a 2014 deck's ``CTRL STYP 0`` became.
            The two give different shear areas and a different shear centre,
            and so different beam forces on a curved axis.

        A control applies to the sections declared after it, so call this
        first.

        Manual: ``aqua_1.pdf`` 2.8.
        """
        self._controls([
            ("STYP", _word(shear_method, _SHEAR_METHOD, "shear method")),
        ])

    def report(
        self,
        *,
        all: PrintLevel | None = None,
        materials: PrintLevel | None = None,
        sections: PrintLevel | None = None,
        reference_points: PrintLevel | None = None,
        wind: PrintLevel | None = None,
        system: PrintLevel | None = None,
        springs: PrintLevel | None = None,
        pictures: PrintLevel | None = None,
        definition: PrintLevel | None = None,
    ) -> None:
        """Set how much of the AQUA report is printed.

        all (``ECHO FULL``)
            Every section at once.
        materials (``ECHO MAT``), sections (``ECHO SECT``),
        reference_points (``ECHO REFP``)
            Material properties, cross sections and reference points.
        wind (``ECHO WIND``), system (``ECHO SYST``), springs (``ECHO SPRI``)
            Wind coefficients, the system and springs.
        pictures (``ECHO PICT``), definition (``ECHO SDEF``)
            Section pictures, and the section definition echo.
        """
        self._reports([
            ("FULL", _level(all)),
            ("MAT", _level(materials)),
            ("SECT", _level(sections)),
            ("REFP", _level(reference_points)),
            ("WIND", _level(wind)),
            ("SYST", _level(system)),
            ("SPRI", _level(springs)),
            ("PICT", _level(pictures)),
            ("SDEF", _level(definition)),
        ])


# --------------------------------------------------------------------------
# DECREATOR
# --------------------------------------------------------------------------


class DesignElementSettings(ModuleSettings):
    """How DECREATOR integrates its forces, and what it prints."""

    module = "DECREATOR"

    def control(self, *, gauss_points: bool | None = None) -> None:
        """Set the DECREATOR controls. Each option written is one ``CTRL``.

        gauss_points (``CTRL GAUS``)
            Integrate the forces of quad and solid elements from their Gauss
            points rather than from their nodes. The Gauss point values are
            the element's own; the nodal ones are averaged over the elements
            meeting at a node. Default: nodal forces.

        DECREATOR applies a control only to the design elements defined after
        it, so it is written ahead of them in the block, whatever order the
        model script declares the two in.

        Manual: ``decreator.pdf`` 2.11.
        """
        from .model._bindings import _binding

        value = _yes_no(gauss_points)
        if value is not None:
            self._model.add(
                self.module,
                _binding(self.module, "ctrl")(Kw("GAUS"), value),
                group="system",
                rank=-1,
            )

    def report(
        self,
        *,
        all: PrintLevel | None = None,
        design_lines: PrintLevel | None = None,
        forces: PrintLevel | None = None,
        displacements: PrintLevel | None = None,
        loads: PrintLevel | None = None,
        detail: PrintLevel | None = None,
    ) -> None:
        """Set how much of the DECREATOR report is printed.

        all (``ECHO FULL``)
            Every section at once.
        design_lines (``ECHO DSLN``)
            Design lines and their design sections.
        forces (``ECHO FORC``), displacements (``ECHO DISP``)
            Internal forces at the design sections, and displacements.
        loads (``ECHO LOAD``), detail (``ECHO DETL``)
            The load cases read, and detailed output.
        """
        self._reports([
            ("FULL", _level(all)),
            ("DSLN", _level(design_lines)),
            ("FORC", _level(forces)),
            ("DISP", _level(displacements)),
            ("LOAD", _level(loads)),
            ("DETL", _level(detail)),
        ])


# --------------------------------------------------------------------------
# AQB
# --------------------------------------------------------------------------

#: ``DESI STAT`` of AQB: which load situation the sections are designed for.
#: Condensed from ``aqb_1.pdf`` 3.16; ``Kw(...)`` reaches the rest.
_DESIGN_SITUATION = {"ultimate": "ULTI"}

DesignSituation = Literal["ultimate"]


def design_situation(value: DesignSituation | Any) -> Any:
    """Encode what AQB designs the sections for: ``DESI STAT``.

    ``"ultimate"`` (``ULTI``) designs the reinforcement for the ultimate
    loads. The serviceability, accidental and non-linear situations are not
    named until a model needs one.

    Manual: ``aqb_1.pdf`` 3.16.
    """
    return _keyword(value, _DESIGN_SITUATION, "design situation")


# --------------------------------------------------------------------------
# BEMESS
# --------------------------------------------------------------------------

#: What BEMESS is asked to do in one run. It is the ``TYPE`` parameter of
#: ``CTRL``, so it writes ``CTRL ULTI`` rather than ``CTRL TYPE ULTI``.
DesignTask = Literal[
    "ultimate", "accidental", "earthquake", "serviceability", "stress"
]

_DESIGN_TASK = {
    "ultimate": "ULTI",
    "accidental": "ACCI",
    "earthquake": "EARQ",
    "serviceability": "SLS",
    "stress": "STRE",
}


#: ``CTRL RMOD`` of BEMESS: what a run does with the stored reinforcement.
_DESIGN_STORAGE = {
    "single": "SING",
    "save": "SAVE",
    "maximum": "SUPE",
    "delete": "DELE",
}

DesignStorage = Literal["single", "save", "maximum", "delete"]

#: ``CTRL LAY`` of BEMESS: the design procedure.
_DESIGN_METHOD = {"baumann": 0, "layer": 1, "sandwich": 2}

DesignMethod = Literal["baumann", "layer", "sandwich"]


class ShellDesignSettings(ModuleSettings):
    """What BEMESS designs, and how much of it is printed."""

    module = "BEMESS"

    def control(
        self,
        *,
        task: DesignTask | None = None,
        storage: DesignStorage | None = None,
        method: DesignMethod | None = None,
        distribution: int | None = None,
        maximum_of: Any = None,
        shear_avoidance_ratio: float | None = None,
        minimum_shear_factor: float | None = None,
    ) -> None:
        """Set the BEMESS design controls. Each option written is one ``CTRL``.

        task (``CTRL ULTI``, ``CTRL SLS``, ...)
            Which design BEMESS performs. ``"ultimate"`` designs the
            reinforcement for load cases on ULS level, which is what a
            punching or bending design run asks for; ``"accidental"`` and
            ``"earthquake"`` are the same design in those two situations.
            ``"serviceability"`` runs the SLS checks of ``MREI``, ``CRAC``
            and ``NSTR`` instead, and ``"stress"`` runs the linear stress
            determination. Default: it follows from the system.

            This is the ``TYPE`` parameter, and ``TYPE`` is positional, so the
            record reads ``CTRL ULTI`` and carries no value.
        storage (``CTRL RMOD``)
            What this run does with the reinforcement already stored under
            its distribution. ``"save"`` (``SAVE``) overwrites it, and is the
            default at ULS; ``"maximum"`` (``SUPE``) keeps the larger of the
            stored and the required, and is the default at SLS, which is how
            a serviceability check adds to an ultimate design. ``"single"``
            (``SING``) stores nothing and ``"delete"`` (``DELE``) deletes the
            distribution.
        method (``CTRL LAY``)
            ``"baumann"`` (0) designs each face for its own forces, the
            default at ULS. ``"layer"`` (1) iterates the strains through the
            whole section, so the membrane and bending forces are designed
            together, the default for the stress checks. ``"sandwich"`` (2)
            is the sandwich model of EN 1992-1-1:2025 annex G.
        distribution (``CTRL LCR``)
            The number of the reinforcement distribution this run stores.
            One model can hold several, so a second design run writes a
            second distribution rather than overwriting the first.
            Default: 1.
        maximum_of (``CTRL LCRI``)
            Take the reinforcement as the maximum over the distributions
            named here, which is how the results of several design runs are
            gathered into one. It sets ``storage="maximum"`` itself.
        shear_avoidance_ratio (``CTRL RO_V``)
            The longitudinal reinforcement ratio, in percent, up to which
            BEMESS may raise the bending steel so that no links are needed.
            Default: 0.2.
        minimum_shear_factor (``CTRL MINS``)
            Factor on the minimum shear reinforcement of EN 1992-1-1 9.2.2
            for beams, which a slab takes where it needs links at all.
            Default: 0.6 in Germany and Austria, otherwise 1.0.

        A run that designs on top of another one is a block of its own
        with :meth:`~bearskin.model.Model.analysis`, ``module="BEMESS"``.

        Manual: ``bemess_1.pdf`` 3.4.
        """
        if task is not None:
            self._model.control(
                self.module, Kw(_choice(task, _DESIGN_TASK, "design task"))
            )
        # LCR, LCRI and the rest are parameters of the one CTRL record in
        # BEMESS, not options of it as in BEAM. The text is the same, but given
        # as an option the keyword would fill TYPE, which is where the task
        # goes.
        from .model._bindings import _binding

        for name, value in (
            ("rmod", _word(storage, _DESIGN_STORAGE, "design storage")),
            ("lay", None if method is None
             else _choice(method, _DESIGN_METHOD, "design method")),
            ("lcr", _number(distribution)),
            ("lcri", maximum_of),
            ("ro_v", _number(shear_avoidance_ratio)),
            ("mins", _number(minimum_shear_factor)),
        ):
            if value is not None:
                self._model.add(
                    self.module,
                    _binding(self.module, "ctrl")(**{name: value}),
                    group="system",
                )

    def report(
        self,
        *,
        all: PrintLevel | None = None,
        parameters: PrintLevel | None = None,
        materials: PrintLevel | None = None,
        reinforcement: PrintLevel | None = None,
        serviceability: PrintLevel | None = None,
        punching: PrintLevel | None = None,
        reinforcement_table: PrintLevel | None = None,
        design_forces: PrintLevel | None = None,
        stresses: PrintLevel | None = None,
    ) -> None:
        """Set how much of the BEMESS report is printed.

        all (``ECHO FULL``)
            Every section at once. It is written first, so a named section
            after it still wins.
        parameters (``ECHO PARA``), materials (``ECHO MAT``)
            The design parameters of :meth:`~bearskin.model.Model.reinforcement_zone`,
            and the material properties. Default: full.
        reinforcement (``ECHO REIN``)
            The reinforcement the design found. Default: only the elements
            that carry the maximum.
        serviceability (``ECHO NSTR``)
            Strains, stress ranges and concrete stresses of the SLS checks.
        punching (``ECHO PUNC``)
            The punching checks. Default: the maximum loaded point in full
            and the rest in brief. ``"extra"`` prints every load case and the
            detail of each perimeter.
        reinforcement_table (``ECHO RTAB``)
            The reinforcement compilation. Default: off.
        design_forces (``ECHO DMOM``)
            The internal forces the design was made for. Default: off.
        stresses (``ECHO STRE``)
            The linear stress determination. Default: on.

        Manual: ``bemess_1.pdf`` 3.25.
        """
        self._reports([
            ("FULL", _level(all)),
            ("PARA", _level(parameters)),
            ("MAT", _level(materials)),
            ("REIN", _level(reinforcement)),
            ("NSTR", _level(serviceability)),
            ("PUNC", _level(punching)),
            ("RTAB", _level(reinforcement_table)),
            ("DMOM", _level(design_forces)),
            ("STRE", _level(stresses)),
        ])


# --------------------------------------------------------------------------
# MAXIMA
# --------------------------------------------------------------------------


class SuperpositionSettings(ModuleSettings):
    """What MAXIMA prints. It has no curated control options yet."""

    module = "MAXIMA"

    def report(
        self,
        *,
        all: PrintLevel | None = None,
        tables: PrintLevel | None = None,
        load_cases: PrintLevel | None = None,
    ) -> None:
        """Set how much of the MAXIMA report is printed.

        all (``ECHO FULL``)
            Every section at once. It is written first, so a named section
            after it still wins: ``all="no", tables="yes"`` prints the tables
            alone.
        tables (``ECHO TABS``)
            The general tables of the combinations.
        load_cases (``ECHO LC``)
            The table of the result load cases the superposition stores,
            with their numbers, which is how a later module or a plot finds
            them.

        The manual lists one option per element type as well (``ECHO QUAD``,
        ``ECHO NODE`` ...), and ``CHCK`` for the decisive point. They are not
        named until a model needs one; ``model.echo("MAXIMA", Kw("CHCK"))``
        reaches them.

        Manual: ``maxima_1.pdf`` 3.12.
        """
        self._reports([
            ("FULL", _level(all)),
            ("TABS", _level(tables)),
            ("LC", _level(load_cases)),
        ])


# --------------------------------------------------------------------------
# SOFILOAD
# --------------------------------------------------------------------------


class LoadSettings(ModuleSettings):
    """What SOFiLOAD prints. It has no curated control options yet."""

    module = "SOFILOAD"

    def report(
        self,
        *,
        all: PrintLevel | None = None,
        actions: PrintLevel | None = None,
        loads: PrintLevel | None = None,
    ) -> None:
        """Set how much of the SOFiLOAD report is printed.

        all (``ECHO FULL``)
            Every section at once, written first so a named section after it
            still wins.
        actions (``ECHO ACT``)
            The table of actions: ``"yes"`` lists them, ``"full"`` adds their
            load cases.
        loads (``ECHO LOAD``)
            The loads. ``"yes"`` prints each load case with its general
            information, ``"full"`` adds the loads as defined and ``"extra"``
            the loads as generated. A model that writes thousands of nodal
            loads wants ``"no"``.

        Manual: ``sofiload_1.pdf`` 3.25.
        """
        self._reports([
            ("FULL", _level(all)),
            ("ACT", _level(actions)),
            ("LOAD", _level(loads)),
        ])


# --------------------------------------------------------------------------
# ASE
# --------------------------------------------------------------------------

#: ``CTRL ITER`` of ASE: how the residual forces of a non-linear step are
#: removed. The value adds 2 for a tangent stiffness update, which
#: :meth:`AnalysisSettings.control` takes as its own flag.
_ITERATION = {"crisfield": 0, "line_search": 1}

Iteration = Literal["crisfield", "line_search"]

#: ``CTRL SOLV`` of ASE: which equation solver. ``ase_1.pdf`` 3.3.1.
_SOLVER = {"skyline": 1, "iterative": 2, "sparse": 3, "parallel_sparse": 4}

Solver = Literal["skyline", "iterative", "sparse", "parallel_sparse"]

#: ``CTRL CONC V5`` of ASE: the tension stiffening of cracked quads, after
#: which booklet of the DAfStb. ``ase_1.pdf`` 3.3.11.
_TENSION_STIFFENING = {"heft_525": 525, "heft_400": 400}

TensionStiffening = Literal["heft_525", "heft_400"]


class AnalysisSettings(ModuleSettings):
    """How ASE iterates a non-linear analysis, and which warnings it keeps.

    ASE reads ``SYST`` and ``CTRL`` before any ``GRP``, so these are written
    at the head of their block whatever order the script declares them in,
    as :meth:`~bearskin.model.Model.analysis_system` is.
    """

    module = "ASE"

    def control(
        self,
        *,
        iteration: Iteration | None = None,
        tangent_update: bool | None = None,
        stiffness_update_every: int | None = None,
        silence_warnings: Sequence[int] = (),
        solver: Solver | None = None,
        tension_softening_length: float | None = None,
        uniaxial_compression_limit: bool | None = None,
        tension_stiffening_strength: float | None = None,
        plain_concrete_tensile_strength: float | None = None,
        tension_stiffening: TensionStiffening | None = None,
        layers: int | None = None,
        layer_refinement: int | None = None,
    ) -> None:
        """Set the ASE controls. Each option written is one ``CTRL``.

        iteration (``CTRL ITER``)
            ``"crisfield"`` (0) accelerates the residual force iteration by
            Crisfield's method, which is ASE's default for ``PROB NONL``.
            ``"line_search"`` (1) searches along each step instead.
        tangent_update (``CTRL ITER``, +2)
            Rebuild the tangent stiffness during the iteration where it is
            needed. For bedding that lifts off, or springs that fail, that is
            what keeps the contact state current. ASE's default with
            non-linear springs is ``iteration="line_search"`` with it on.
        stiffness_update_every (``CTRL ITER ... V2``)
            Rebuild the stiffness every that many steps; 1 is every step.
            Default: chosen from the size of the system.
        silence_warnings (``CTRL WARN``)
            Warning numbers to switch off, one record each. A bedded slab
            whose contact edge keeps switching reaches *energy convergence*
            (193) with a residual still above the tolerance; a real failure
            to converge is 191, which should stay on.

        solver (``CTRL SOLV``)
            The equation solver: ``"skyline"`` (1), ``"iterative"`` (2),
            ``"sparse"`` (3, the default) or ``"parallel_sparse"`` (4,
            PARDISO). The last two are direct solvers and need no special
            node numbering. Parallel runs need a licence of their own.

        The concrete of a cracked quad or solid, all in one ``CTRL CONC``:

        tension_softening_length (``CTRL CONC VAL``)
            The length of the descending branch of the tensile curve, in per
            mille of strain. 0 takes it from the fracture energy of the
            concrete without the limit ASE otherwise puts on it. A LADE law
            gives this length in AQUA (``P6``) and refuses it here.
        uniaxial_compression_limit (``CTRL CONC V2``)
            ``True`` (1) holds the compressive stress of a quad to the
            uniaxial curve; ``False`` (0) lets it rise under biaxial
            compression, after Kupfer. The default is ``False`` for the
            serviceability curves and ``True`` for the others.
        tension_stiffening_strength (``CTRL CONC V3``)
            The concrete tensile strength, in N/mm2, that the tension
            stiffening of cracked quads and solids works with, in place of
            the material's own for this analysis.
        plain_concrete_tensile_strength (``CTRL CONC V4``)
            The tensile strength, in N/mm2, of the layers that hold no
            reinforcement, in place of the material's f_ctk. The manual
            advises a lower value for an ultimate analysis, and 0 is a
            concrete that carries no tension at all.
        tension_stiffening (``CTRL CONC V5``)
            How a cracked quad stiffens: ``"heft_525"`` exactly after DAfStb
            Heft 525 (the Eurocode), ``"heft_400"`` after Heft 400. Default:
            Heft 525 for the ultimate curves, a Heft 400 modified for
            realistic deflections for the serviceability ones.

        layers (``CTRL NLAY``)
            The number of layers a non-linear quad is integrated in through
            its thickness. At least 6; default 10.
        layer_refinement (``CTRL NLAY V2``)
            Finer layers towards one face: +1 to +3 on the positive local z
            side, -1 to -3 on the negative one, 0 (the default) for layers of
            equal thickness. It needs layers.

        ``CTRL ITER`` is one record, so iteration, tangent_update and
        stiffness_update_every together write ``CTRL ITER 3 V2 1``. The last
        two need the first. ``CTRL CONC`` is one record as well, and a value
        not given is left out of it, so tension_stiffening_strength alone
        writes ``CTRL CONC V3 ...`` with no softening length, which is what
        a LADE law needs.

        Manual: ``ase_1.pdf`` 3.3, 3.3.1, 3.3.3, 3.3.11 and 3.3.12.
        """
        from .model._bindings import _binding

        ctrl = _binding(self.module, "ctrl")
        records: list[Any] = []
        if iteration is None:
            if tangent_update is not None or stiffness_update_every is not None:
                raise TypeError(
                    "tangent_update and stiffness_update_every are part of "
                    "CTRL ITER; give the iteration method too"
                )
        else:
            value = _choice(iteration, _ITERATION, "iteration method")
            value += 2 if tangent_update else 0
            records.append(ctrl(Kw("ITER"), value, v2=stiffness_update_every))
        records.extend(ctrl(Kw("WARN"), number) for number in silence_warnings)
        if solver is not None:
            records.append(ctrl(Kw("SOLV"), _choice(solver, _SOLVER, "solver")))
        concrete = {
            "val": tension_softening_length,
            "v2": _flag(uniaxial_compression_limit),
            "v3": tension_stiffening_strength,
            "v4": plain_concrete_tensile_strength,
            "v5": None if tension_stiffening is None else _choice(
                tension_stiffening, _TENSION_STIFFENING, "tension stiffening"
            ),
        }
        if any(value is not None for value in concrete.values()):
            records.append(ctrl(Kw("CONC"), **concrete))
        if layers is None:
            if layer_refinement is not None:
                raise TypeError("layer_refinement is part of CTRL NLAY; give layers too")
        else:
            if layers < 6:
                raise ValueError(f"a quad has at least 6 layers, not {layers}")
            if layer_refinement is not None and not -3 <= layer_refinement <= 3:
                raise ValueError(
                    f"a layer refinement runs from -3 to +3, not {layer_refinement}"
                )
            records.append(ctrl(Kw("NLAY"), layers, v2=layer_refinement))
        for record in records:
            self._model.add(self.module, record, group="system", rank=-1)

    def report(self, *, residuals: PrintLevel | None = None) -> None:
        """Set how much of the ASE report is printed.

        residuals (``ECHO RESI``)
            The residual forces of a non-linear iteration. ``"no"`` prints
            none. A run that does not converge stores its iterations as load
            cases from 90001 whatever this says.

        Manual: ``ase_1.pdf`` 3.43.
        """
        self._reports([("RESI", _level(residuals))])


# --------------------------------------------------------------------------
# Single keyword values, for records that are not CTRL or ECHO
# --------------------------------------------------------------------------


def _keyword(value: Any, table: dict[str, str], what: str) -> Any:
    """Translate a layer-3 name into its CADINP keyword.

    ``None`` stays ``None``, so an option left unset writes no parameter. A
    value that renders itself -- ``Kw``, ``Raw``, ``Var`` -- passes through
    untouched, which keeps the escape hatch open for a keyword no table below
    happens to name.
    """
    if value is None or hasattr(value, "render"):
        return value
    return Kw(_choice(value, table, what))


#: ``SYST TYPE`` of SOFiMSHC: how many degrees of freedom the system has.
#: SOFiSTiK's older spellings (``SPAC``, ``FRAM``, ``GIRD`` ...) still work
#: through ``Kw``. Condensed from ``sofimshc_1.pdf`` 3.4.
_SYSTEM_TYPE = {
    "spatial": "3D",
    "plane_frame": "2D",
    "plane_stress": "2DSS",
    "plane_strain": "2DSN",
    "axisymmetric": "2DAX",
    "girder_grid": "2DSL",
    "prestressed_plate": "2DPS",
    "section": "SECT",
    "keep": "REST",
    "reset": "INIT",
}

SystemType = Literal[
    "spatial",
    "plane_frame",
    "plane_stress",
    "plane_strain",
    "axisymmetric",
    "girder_grid",
    "prestressed_plate",
    "section",
    "keep",
    "reset",
]

#: ``SYST GDIR`` of SOFiMSHC: the global axis gravity points along. Spelled as
#: a sign and an axis, because that is what it is.
_GRAVITY_DIRECTION = {
    "+x": "POSX", "+y": "POSY", "+z": "POSZ",
    "-x": "NEGX", "-y": "NEGY", "-z": "NEGZ",
    "none": "NONE",
}

GravityDirection = Literal["+x", "+y", "+z", "-x", "-y", "-z", "none"]

#: ``GRP VAL`` of ASE: whether a group carries stiffness in this analysis, and
#: whether its results are printed. Condensed from ``ase_1.pdf`` 3.11.
_GROUP_SELECTION = {
    "off": "OFF",
    "quiet": "YES",
    "on": "FULL",
    "linear_quiet": "LIN",
    "linear": "LINE",
}

GroupSelection = Literal["off", "quiet", "on", "linear_quiet", "linear"]

#: ``SYST PROB`` of ASE: which non-linearities the analysis takes into account.
#: Condensed from ``ase_1.pdf`` 3.4.
_ANALYSIS_PROBLEM = {
    "linear": "LINE",
    "nonlinear": "NONL",
    "nonlinear_sagging": "NONB",
    "second_order": "TH2",
    "third_order": "TH3",
    "third_order_beams_second": "TH3B",
    "lifting": "LIFT",
}

AnalysisProblem = Literal[
    "linear",
    "nonlinear",
    "nonlinear_sagging",
    "second_order",
    "third_order",
    "third_order_beams_second",
    "lifting",
]


#: ``ACT SUP`` of SOFiLOAD: how the load cases of one action combine with one
#: another. Condensed from ``sofiload_1.pdf`` 3.4.
_SUPERPOSITION_RULE = {
    "perm": "PERM",
    "perm_individual": "PERC",
    "conditional": "COND",
    "exclusive": "EXCL",
    "exclusive_in_action": "EXEX",
    "conditional_signed": "UNSI",
    "exclusive_signed": "USEX",
    "perm_exclusive": "ALEX",
}

SuperpositionRule = Literal[
    "perm",
    "perm_individual",
    "conditional",
    "exclusive",
    "exclusive_in_action",
    "conditional_signed",
    "exclusive_signed",
    "perm_exclusive",
]


def superposition_rule(value: SuperpositionRule | Any) -> Any:
    """Encode how the load cases of one action combine: ``SOFILOAD ACT SUP``.

    An action may hold many load cases, and this says what a superposition
    does with them. The design code sets it, so it is normally left unset.

    ``"perm"`` (``PERM``) always acts, and one partial safety factor covers
    every load case of the action: their sum decides whether the unfavourable
    or the favourable factor applies. ``"perm_individual"`` (``PERC``) also
    always acts, but decides that load case by load case, so one case may take
    the unfavourable factor and another the favourable one.

    ``"conditional"`` (``COND``) takes a load case only where it is
    unfavourable. ``"exclusive"`` (``EXCL``) takes at most one load case of a
    category, the worst; ``"exclusive_in_action"`` (``EXEX``) widens that to
    the whole action, so the categories exclude one another too.

    ``"conditional_signed"`` (``UNSI``) and ``"exclusive_signed"`` (``USEX``)
    are the two above with the sign of the load case free, which is what a
    seismic action needs. ``"perm_exclusive"`` (``ALEX``) always takes exactly
    one load case of the action, favourable or not.

    Manual: ``sofiload_1.pdf`` 3.4.
    """
    return _keyword(value, _SUPERPOSITION_RULE, "superposition rule")


#: ``SUPP ETYP`` of MAXIMA: which kind of element a superposition envelopes.
#: Condensed from ``maxima_1.pdf`` 3.10.
_ELEMENT_TYPE = {
    "any": "AUTO",
    "node": "NODE",
    "boundary": "BOUN",
    "boundary_sum": "BOUS",
    "beam": "BEAM",
    "design_line": "DSLN",
    "truss": "TRUS",
    "cable": "CABL",
    "spring": "SPRI",
    "quad": "QUAD",
    "quad_node": "QNOD",
    "bedding": "QBED",
    "bric": "BRIC",
    "bric_node": "BNOD",
    "result_set": "RSET",
}

ElementType = Literal[
    "any",
    "node",
    "boundary",
    "boundary_sum",
    "beam",
    "design_line",
    "truss",
    "cable",
    "spring",
    "quad",
    "quad_node",
    "bedding",
    "bric",
    "bric_node",
    "result_set",
]


def element_type(value: ElementType | Any) -> Any:
    """Encode the element type of ``MAXIMA SUPP ETYP``.

    A superposition works over one kind of result at a time, and this says
    which. ``"beam"`` (``BEAM``) takes the beam forces, ``"design_line"``
    (``DSLN``) the forces integrated onto a design element, ``"quad"``
    (``QUAD``) the plate and membrane forces of the shell elements, and
    ``"node"`` (``NODE``) the support reactions and displacements.
    ``"quad_node"`` (``QNOD``) and ``"bric_node"`` (``BNOD``) are the nodal
    forms of the element results. ``"bedding"`` (``QBED``) takes the
    bedding stresses under the shell elements: the contact pressure ``P``
    and the two shear stresses ``PTX`` and ``PTY``. ``"result_set"``
    (``RSET``) envelopes a named set declared in SOFiMSHA, which is how
    concurrent values stay together.

    ``"any"`` (``AUTO``) is SOFiSTiK's own default: every element type the
    system holds. Name the type instead where the deck should say what it
    envelopes.

    The manual lists five more -- ``SPAC``, ``CFM``, ``BSCT``, ``SLVL``
    and ``LINK`` -- which are reachable as ``Kw("LINK")``.

    Manual: ``maxima_1.pdf`` 3.10.
    """
    return _keyword(value, _ELEMENT_TYPE, "element type")


#: ``SUPP EXTR`` and ``COMB EXTR`` of MAXIMA: which extreme is kept.
#: Condensed from ``maxima_1.pdf`` 3.10.
_EXTREME_VALUE = {
    "max": "MAX",
    "min": "MIN",
    "both": "MAMI",
    "srss": "SRSS",
    "srss_signed": "SRSE",
}

ExtremeValue = Literal["max", "min", "both", "srss", "srss_signed"]


def extreme_value(value: ExtremeValue | Any) -> Any:
    """Encode which extreme a superposition keeps: ``MAXIMA SUPP EXTR``.

    ``"both"`` (``MAMI``) keeps the largest and the smallest value of each
    result, which is what a design envelope needs; ``"max"`` and ``"min"``
    keep one of the two. ``"srss"`` (``SRSS``) takes the square root of the
    sum of the squares, for a modal response; ``"srss_signed"`` (``SRSE``)
    does the same but keeps the sign of the leading term.

    ``COMB EXTR`` takes the same values plus the design rules, such as
    ``Kw("DESI")``, which are not named here.

    Manual: ``maxima_1.pdf`` 3.10.
    """
    return _keyword(value, _EXTREME_VALUE, "extreme value")


#: ``COMB EXTR`` and ``COMB TYPE`` of MAXIMA: the EN 1990 combination rules.
#: Condensed from ``maxima_1.pdf`` 3.5.1.
_COMBINATION_RULE = {
    "fundamental": "DESI",
    "accidental": "ACCI",
    "seismic": "EARQ",
    "characteristic": "RARE",
    "frequent": "FREQ",
    "quasi_permanent": "PERM",
    "infrequent": "NONF",
}

CombinationRule = Literal[
    "fundamental",
    "accidental",
    "seismic",
    "characteristic",
    "frequent",
    "quasi_permanent",
    "infrequent",
]


def combination_rule(value: CombinationRule | Any) -> Any:
    """Encode an EN 1990 combination rule: ``MAXIMA COMB EXTR``.

    The three ultimate rules are ``"fundamental"`` (``DESI``, EN 1990
    6.10), ``"accidental"`` (``ACCI``, 6.11) and ``"seismic"`` (``EARQ``,
    6.12). The serviceability rules are ``"characteristic"`` (``RARE``,
    6.14), ``"frequent"`` (``FREQ``, 6.15) and ``"quasi_permanent"``
    (``PERM``, 6.16); ``"infrequent"`` (``NONF``) is the bridge codes'
    fourth. The partial factors and combination coefficients come from the
    actions, so the rule says only which equation applies.

    The same names encode ``COMB TYPE``, which says how the result load cases
    are used by a later design, and which defaults to the rule.

    ``EXPL``, ``STAN``, ``NONL`` and the simplified DIN rules (``DESI-V``
    and its kin) are not named here; ``Kw("STAN")`` reaches them.

    Manual: ``maxima_1.pdf`` 3.5 and 3.5.1.
    """
    return _keyword(value, _COMBINATION_RULE, "combination rule")


#: ``COMB TYPE`` of BEAM: the kind of a design combination. The same names
#: as :data:`CombinationRule`, for the six BEAM knows. Condensed from
#: ``beam.pdf`` 3.8 and the ``.err`` file, which adds ``(E)``.
_DESIGN_COMBINATION = {
    "fundamental": "(D)",
    "accidental": "(A)",
    "seismic": "(E)",
    "characteristic": "(R)",
    "frequent": "(F)",
    "quasi_permanent": "(P)",
}

DesignCombination = Literal[
    "fundamental",
    "accidental",
    "seismic",
    "characteristic",
    "frequent",
    "quasi_permanent",
]


def design_combination(value: DesignCombination | Any) -> Any:
    """Encode the kind of a BEAM design combination: ``BEAM COMB TYPE``.

    The names are those of :func:`combination_rule`, so a MAXIMA
    superposition and a BEAM combination of one limit state read the same.
    ``"fundamental"`` (``(D)``), ``"accidental"`` (``(A)``) and
    ``"seismic"`` (``(E)``) are designed at the ultimate limit state;
    ``"characteristic"`` (``(R)``), ``"frequent"`` (``(F)``) and
    ``"quasi_permanent"`` (``(P)``) at serviceability. BEAM takes
    ``"fundamental"`` where none is given.

    ``(-)`` is not named here; ``Kw("(-)")`` reaches it.

    Manual: ``beam.pdf`` 3.8.
    """
    return _keyword(value, _DESIGN_COMBINATION, "design combination")


#: ``DSLC TYPM`` of DECREATOR, for a design section at the face of a
#: support. Condensed from ``decreator.pdf`` 2.6.
_SUPPORT_FACE = {
    "clamped": "CFAC",
    "hinged": "HFAC",
    "indirect": "IFAC",
}

SupportFace = Literal["clamped", "hinged", "indirect"]


def support_face(value: SupportFace | Any) -> Any:
    """Encode how a beam meets a support, at a face section: ``DSLC TYPM``.

    ``"clamped"`` (``CFAC``) is a beam cast with its support, as a
    continuous beam over walls or columns is. ``"hinged"`` (``HFAC``) sits on
    a bearing, and ``"indirect"`` (``IFAC``) is carried by another beam. The
    kind decides which moment and shear BEAM designs the face for.

    Manual: ``decreator.pdf`` 2.6.
    """
    return _keyword(value, _SUPPORT_FACE, "support face")


#: ``PROF REF`` of AQUA: the point of a rolled shape at the section's origin.
#: Condensed from ``aqua_1.pdf`` 3.46.
_PROFILE_ORIGIN = {
    "centroid": "C",
    "shear_center": "SC",
    "top": "Z-",
    "bottom": "Z+",
}

ProfileOrigin = Literal["centroid", "shear_center", "top", "bottom"]


def profile_origin(value: ProfileOrigin | Any) -> Any:
    """Encode where a rolled shape sits on the section's origin: ``PROF REF``.

    ``"centroid"`` (``C``) and ``"shear_center"`` (``SC``) are points of the
    shape. ``"top"`` (``Z-``) and ``"bottom"`` (``Z+``) are the middle of the
    upper and the lower edge: on an angle, the end of the standing leg and
    the whole of the lying one. The corners and the sides
    are not named here; write them as ``Kw("Y-Z-")``.

    Manual: ``aqua_1.pdf`` 3.46.
    """
    return _keyword(value, _PROFILE_ORIGIN, "profile origin")


#: ``SREC RTYP`` of AQUA: where the bars of a rectangular section go.
#: Condensed from ``aqua_1.pdf`` 3.31.
_REINFORCEMENT_LAYOUT = {
    "corners": "CORN",
    "perimeter": "CU",
    "symmetric": "SYM",
    "asymmetric": "ASYM",
}

ReinforcementLayout = Literal["corners", "perimeter", "symmetric", "asymmetric"]


def reinforcement_layout(
    value: ReinforcementLayout | Any, *, design_side_bars: bool | None = None
) -> Any:
    """Encode the reinforcement layout of a section: ``SREC RTYP``.

    ``"corners"`` (``CORN``) concentrates the bars in the corners, and
    ``"perimeter"`` (``CU``) spaces them round all four sides; both are
    column layouts. ``"symmetric"`` (``SYM``) puts equal layers at the top
    and the bottom. ``"asymmetric"`` (``ASYM``) is the beam layout: a bottom
    and a top layer designed apart, and side bars where the web is deep.

    The side bars of ``"asymmetric"`` stay as placed unless
    ``design_side_bars`` is true, which writes ``'ASYM:F'`` and lets a
    biaxial bending design increase them.

    ``SZM``, ``ASZM`` and the ``CORN:n`` variants are not named here;
    ``Kw(...)`` reaches them.

    Manual: ``aqua_1.pdf`` 3.31.
    """
    if not design_side_bars:
        return _keyword(value, _REINFORCEMENT_LAYOUT, "reinforcement layout")
    if value != "asymmetric":
        raise ValueError(
            f"design_side_bars applies to the 'asymmetric' layout, not {value!r}"
        )
    return Kw("'ASYM:F'")


#: ``SSLA EPS`` of AQUA, in a header record: which limit state the curve that
#: follows describes. Condensed from ``aqua_1.pdf`` 3.18.
_LIMIT_STATE = {
    "serviceability": "SERV",
    "ultimate": "ULTI",
    "calculation": "CALC",
}

LimitState = Literal["serviceability", "ultimate", "calculation"]


def limit_state(value: LimitState | Any) -> Any:
    """Encode the limit state of an ``AQUA SSLA`` header record.

    ``"serviceability"`` (``SERV``) builds the curve from mean material values
    and ``"ultimate"`` (``ULTI``) from design values -- the two the design
    modules use. ``"calculation"`` (``CALC``) is the curve for a non-linear
    analysis.

    Manual: ``aqua_1.pdf`` 3.18.
    """
    return _keyword(value, _LIMIT_STATE, "limit state")


#: ``NSTR KSV`` and ``KSB`` of ASE: which AQUA stress-strain curve a
#: non-linear analysis works with. ``_design`` is the manual's ``D``: the
#: same curve divided by the material safety factors of AQUA.
#: ``ase_1.pdf`` 3.41.
_MATERIAL_CURVE = {
    "elastic": "EL",
    "elastic_design": "ELD",
    "serviceability": "SL",
    "serviceability_design": "SLD",
    "ultimate": "UL",
    "ultimate_design": "ULD",
    "calculation": "CAL",
    "calculation_design": "CALD",
    "plastic": "PL",
    "plastic_design": "PLD",
}

MaterialCurve = Literal[
    "elastic", "elastic_design",
    "serviceability", "serviceability_design",
    "ultimate", "ultimate_design",
    "calculation", "calculation_design",
    "plastic", "plastic_design",
]


def material_curve(value: MaterialCurve | Any) -> Any:
    """Encode the stress-strain curve of ``ASE NSTR KSV`` or ``KSB``.

    ``"serviceability"`` (``SL``) is the curve of mean values, for a
    serviceability analysis. ``"ultimate"`` (``UL``) is the design curve and
    ``"calculation"`` (``CAL``) the curve AQUA builds for a non-linear
    analysis. ``"elastic"`` (``EL``) is linear, with no tension in concrete,
    and ``"plastic"`` (``PL``) the full plastic one of a beam. Each name with
    ``_design`` (``SLD``, ``ULD`` ...) is the same curve with the material
    safety factors of AQUA applied, which changes the stiffness of the linear
    elements as well.

    Manual: ``ase_1.pdf`` 3.41 and 3.42, note 1.
    """
    return _keyword(value, _MATERIAL_CURVE, "stress-strain curve")


#: ``DEFL BETA`` of BEAM: the two loading durations the manual names. Unlike
#: the tables above these encode to numbers, and a number passes through, so an
#: intermediate value stays available.
_LOADING_DURATION = {"short_term": 1.0, "long_term": 0.5}

LoadingDuration = Literal["short_term", "long_term"]


def loading_duration(value: LoadingDuration | float | None) -> Any:
    """Encode the loading duration of ``BEAM DEFL BETA``.

    ``"long_term"`` writes 0.5 and ``"short_term"`` writes 1.0. The factor
    scales how much of the creep and shrinkage a deflection carries, so
    long-term loading -- the usual case for a building -- takes half.

    Manual: ``beam.pdf`` 3.14.
    """
    if value is None or isinstance(value, (int, float)) or hasattr(value, "render"):
        return value
    if value not in _LOADING_DURATION:
        raise ValueError(
            f"unknown loading duration {value!r}; use a number or one of "
            f"{', '.join(sorted(_LOADING_DURATION))}"
        )
    return _LOADING_DURATION[value]


#: A degree of freedom of a node: three displacements, three rotations, and
#: the warping of a thin-walled section.
Dof = Literal["ux", "uy", "uz", "rx", "ry", "rz", "warping"]

#: The two support conditions with a name every engineer agrees on.
SupportPreset = Literal["fixed", "pinned"]

#: What a ``fix`` parameter takes: a preset, the degrees of freedom held, or
#: a CADINP literal such as ``"PXPY"`` or ``Kw("LPZ")``.
#:
#: ``Sequence[str]`` sits beside ``Sequence[Dof]`` on purpose. A list held in
#: a variable is a ``list[str]`` to a type checker, and the editor would mark
#: a correct call as wrong; :func:`support` checks the names when it runs.
Support: TypeAlias = "SupportPreset | Sequence[Dof] | Sequence[str] | Keyword"

#: What a hinge parameter takes: the degrees of freedom released, a CADINP
#: literal such as ``"MY"``, or the number of a work law.
Release: TypeAlias = "Sequence[Dof] | Sequence[str] | Keyword | int"

#: The two kinematic coupling presets: rigid (all degrees of freedom, ``KF``)
#: and pinned (displacements only, ``KP``), both carrying the lever arm.
CouplingPreset = Literal["rigid", "pinned"]

#: What a ``point_coupling`` kind parameter takes: a preset, the degrees of
#: freedom coupled, or a CADINP literal such as ``"PXPYMZ"`` or ``Kw("LPYPZ")``.
Coupling: TypeAlias = "CouplingPreset | Sequence[Dof] | Sequence[str] | Keyword"

_SUPPORT_PRESET = {"fixed": "F", "pinned": "PP"}
_COUPLING_PRESET = {"rigid": "KF", "pinned": "KP"}

#: The support literal of each degree of freedom, in the manual's order.
_SUPPORT_DOF = {
    "ux": "PX", "uy": "PY", "uz": "PZ",
    "rx": "MX", "ry": "MY", "rz": "MZ", "warping": "MB",
}

#: The hinge literal of each degree of freedom: the *force* that is released,
#: in the local axes of the beam.
_RELEASE_DOF = {
    "ux": "N", "uy": "VY", "uz": "VZ",
    "rx": "MT", "ry": "MY", "rz": "MZ", "warping": "MB",
}

#: Every support literal ``sofimshc_1.pdf`` 2.6.1 lists and the coupling
#: literals ``KP`` and ``KF`` of 2.6.2, combined freely, with an optional ``L``
#: for the local system and an optional ``->n`` coupling.
_SUPPORT_LITERAL = re.compile(
    r"L?(?:PX|PY|PZ|MX|MY|MZ|MB|XP|YP|ZP|PP|XM|YM|ZM|MM|KP|KF|F)+(?:->.*)?",
    re.IGNORECASE,
)

#: Every coupling literal ``sofimshc_1.pdf`` 2.6.1, 2.6.2, 2.6.3 and 5.3 list,
#: combined freely, with an optional ``L`` for the local system.
_COUPLING_LITERAL = re.compile(
    r"L?(?:KPX0|KPY0|KPZ0|KPPX|KPPY|KPPZ|KPR|KPT|KMR|KMT|KL|KQ|SYM|ANTI|"
    r"PX|PY|PZ|MX|MY|MZ|MB|XP|YP|ZP|PP|XM|YM|ZM|MM|KP|KF|F)+",
    re.IGNORECASE,
)

#: Every hinge literal ``sofimshc_1.pdf`` 5.7.4 and ``sofimsha_1.pdf`` 3.16
#: list, combined freely.
_RELEASE_LITERAL = re.compile(r"(?:N|VY|VZ|MT|MY|MZ|MB|PP|MM)+", re.IGNORECASE)

_DOF_NAMES = ", ".join(_SUPPORT_DOF)


def _dofs(value: Sequence[str], what: str) -> list[str]:
    unknown = [dof for dof in value if dof not in _SUPPORT_DOF]
    if unknown:
        raise ValueError(
            f"unknown degree of freedom {unknown[0]!r} in a {what}; "
            f"use {_DOF_NAMES}"
        )
    if not value:
        raise ValueError(f"a {what} needs at least one degree of freedom")
    return [dof for dof in _SUPPORT_DOF if dof in value]


def support(value: Support | None) -> Any:
    """Encode a support condition: the ``FIX`` of ``SPT``, ``SLN``, ``NODE``.

    Three spellings, and the first two need no manual:

    * a preset: ``"fixed"`` holds every degree of freedom and writes ``F``;
      ``"pinned"`` holds the three displacements and writes ``PP``;
    * the degrees of freedom held, as a list: ``["ux", "uz"]`` writes
      ``PXPZ`` and ``["uy", "uz", "rx"]`` writes ``PYPZMX``. The three
      displacements together write ``PP``, and every degree of freedom
      together writes ``F``;
    * a CADINP literal, written as given: ``"PXPY"``, ``"XP"`` (which is
      *PY + PZ*), or ``"LPZ"`` for the local system of the point or line.

    The degrees of freedom are global: ``ux`` is the displacement along
    global X and ``ry`` the rotation about global Y. A literal that is not in
    the manual's table raises, so a typo fails here and not in SOFiSTiK.

    Manual: ``sofimshc_1.pdf`` 2.6.1.
    """
    if value is None or hasattr(value, "render"):
        return value
    if isinstance(value, str):
        if value in _SUPPORT_PRESET:
            return Kw(_SUPPORT_PRESET[value])
        if _SUPPORT_LITERAL.fullmatch(value):
            return Kw(value)
        raise ValueError(
            f"unknown support {value!r}; use 'fixed', 'pinned', a list of "
            f"{_DOF_NAMES}, or a CADINP literal such as 'PXPY'"
        )
    held = _dofs(value, "support")
    moved = [dof for dof in held if dof in ("ux", "uy", "uz")]
    turned = [dof for dof in held if dof not in moved]
    displacements = len(moved) == 3
    rotations = len(turned) == 4
    if displacements and rotations:
        return Kw("F")
    words = ["PP"] if displacements else [_SUPPORT_DOF[dof] for dof in moved]
    words += ["MM"] if rotations else [_SUPPORT_DOF[dof] for dof in turned]
    return Kw("".join(words))


def coupling(value: Coupling | None) -> Any:
    """Encode a kinematic point coupling: ``SOFIMSHC SPTP TYPE``.

    Three spellings, matching :func:`support`:

    * a preset: ``"rigid"`` couples every displacement and rotation with the
      lever arm and writes ``KF``; ``"pinned"`` couples the three
      displacements with the lever arm (a rotational hinge at the coupled
      node) and writes ``KP``;
    * the degrees of freedom coupled, as a list: ``["ux", "uy", "rz"]``
      writes ``PXPYMZ``. The three displacements alone write ``KP``, and all
      six standard degrees of freedom write ``KF``. Other subsets --
      including any list that includes ``"warping"`` -- write their
      individual DOF letters out so warping is never lost (in couplings,
      ``MM`` excludes ``MB`` and ``F`` is a distinct symmetric coupling);
    * a CADINP literal, written as given: ``"KF"``, ``"PXPYMZ"``,
      ``"LPYPZ"``, ``"KPX0"``, ``"SYM"``, etc.

    Manual: ``sofimshc_1.pdf`` 2.6.2, 2.6.3 and 5.3.
    """
    if value is None or hasattr(value, "render"):
        return value
    if isinstance(value, str):
        if value in _COUPLING_PRESET:
            return Kw(_COUPLING_PRESET[value])
        if _COUPLING_LITERAL.fullmatch(value):
            return Kw(value)
        raise ValueError(
            f"unknown coupling {value!r}; use 'rigid', 'pinned', a list of "
            f"{_DOF_NAMES}, or a CADINP literal such as 'PXPYMZ'"
        )
    held = _dofs(value, "coupling")
    if held == ["ux", "uy", "uz"]:
        return Kw("KP")
    if held == ["ux", "uy", "uz", "rx", "ry", "rz"]:
        return Kw("KF")
    return Kw("".join(_SUPPORT_DOF[dof] for dof in held))


def release(value: Release | None) -> Any:
    """Encode a beam end release: ``SLN FIXA``/``FIXE``, ``BEAM AHIN``/``EHIN``.

    Give the degrees of freedom the end is free in, as a list:
    ``["ry"]`` writes ``MY``, the bending hinge of a pinned beam end, and
    ``["ry", "rz"]`` writes ``MYMZ``. They are in the local axes of the beam,
    so ``ux`` is along it.

    CADINP names a release by the *force* that vanishes, not by the
    displacement that is free, so the letters differ from a support:
    ``ux`` is ``N``, ``uy`` and ``uz`` are ``VY`` and ``VZ``, and ``rx`` is
    the torsional moment ``MT``. A literal such as ``"MY"`` is written as
    given, and a number names a non-linear work law from AQUA ``SFLA``.

    Manual: ``sofimshc_1.pdf`` 5.7.4, ``sofimsha_1.pdf`` 3.16.
    """
    if value is None or isinstance(value, int) or hasattr(value, "render"):
        return value
    if isinstance(value, str):
        if _RELEASE_LITERAL.fullmatch(value):
            return Kw(value)
        raise ValueError(
            f"unknown release {value!r}; use a list of {_DOF_NAMES}, "
            "or a CADINP literal such as 'MY'"
        )
    return Kw("".join(_RELEASE_DOF[dof] for dof in _dofs(value, "release")))


#: Readable names for the common ``TYPE`` values of SOFiLOAD records.
_LOAD_KIND = {
    "gravity": "PG",
    "global_x": "PXX",
    "global_y": "PYY",
    "global_z": "PZZ",
    "projected_x": "PXP",
    "projected_y": "PYP",
    "projected_z": "PZP",
    "local_x": "PX",
    "local_y": "PY",
    "local_z": "PZ",
    "global_moment_x": "MXX",
    "global_moment_y": "MYY",
    "global_moment_z": "MZZ",
    "local_moment_x": "MX",
    "local_moment_y": "MY",
    "local_moment_z": "MZ",
    "temperature": "DTXY",
    "temperature_gradient": "DTZ",
}

#: The ``TYPE`` of a SOFiLOAD load: which way it acts, and per what.
#:
#: Prefer the readable names -- ``"gravity"``, ``"global_x"`` .. ``"global_z"``,
#: ``"projected_x"`` .. ``"projected_z"``, ``"local_x"`` .. ``"local_z"``,
#: ``"global_moment_x"`` .. ``"local_moment_z"``, ``"temperature"`` and
#: ``"temperature_gradient"`` -- over the CADINP abbreviations, which remain
#: accepted alongside them.
#:
#: ``"gravity"`` (``PG``) acts along gravity, whichever axis
#: ``Model.system(gravity=...)`` chose. It is the default of every load method,
#: and the safe choice for anything that weighs something: **``"global_z"``
#: (``PZZ``) is global +Z, which is down under SOFiSTiK's default and up under
#: ``gravity="-z"``.**
#:
#: ``"global_x"`` .. ``"global_z"`` (``PXX``, ``PYY``, ``PZZ``) act along a
#: global axis, per length or area of the element. ``"projected_x"`` ..
#: ``"projected_z"`` (``PXP``, ``PYP``, ``PZP``) do the same per length or area
#: *projected* on the plane across that axis, as snow does. ``"local_x"`` ..
#: ``"local_z"`` (``PX``, ``PY``, ``PZ``) act along a local axis of the
#: element; on a shell ``"local_z"`` is its normal. ``"global_moment_x"`` ..
#: ``"local_moment_z"`` (``MXX`` .. ``MZ``) are the moments in the same way.
#: ``"temperature"`` is a uniform temperature change (``DTXY`` on shells/areas,
#: ``DT`` on lines/bricks) and ``"temperature_gradient"`` (``DTZ``) is a
#: temperature difference through the depth or thickness.
#:
#: The manual lists some sixty more CADINP tokens (such as ``"WIND"`` or
#: ``"SNOW"``); any 1-to-4-letter ASCII CADINP token or
#: :class:`~bearskin.values.Kw` passes through.
#: Manual: ``sofiload_1.pdf`` tables 3.21 (``QUAD``), 3.34 (``LINE``) and
#: 3.37 (``AREA``).
LoadKind = Literal[
    "gravity",
    "global_x", "global_y", "global_z",
    "projected_x", "projected_y", "projected_z",
    "local_x", "local_y", "local_z",
    "global_moment_x", "global_moment_y", "global_moment_z",
    "local_moment_x", "local_moment_y", "local_moment_z",
    "temperature", "temperature_gradient",
    "PG",
    "PXX", "PYY", "PZZ",
    "PXP", "PYP", "PZP",
    "PX", "PY", "PZ",
    "MXX", "MYY", "MZZ",
    "MX", "MY", "MZ",
    "DT", "DTXY", "DTZ",
]


def load_kind(
    value: "LoadKind | NodeLoadVector | Keyword | None",
    *,
    temperature: str = "DTXY",
) -> Any:
    """Encode the ``TYPE`` of a SOFiLOAD load.

    Translates the readable names in :data:`LoadKind` case-insensitively
    (``"gravity"`` -> ``PG``, ``"global_x"`` -> ``PXX``, ``"projected_z"`` ->
    ``PZP``, ``"local_z"`` -> ``PZ``, ``"temperature"`` -> ``DTXY`` on shells
    or ``DT`` on lines/bricks, ...) into their CADINP keywords. CADINP 1-to-4
    letter tokens such as ``"PZZ"``, ``"pzz"``, ``"PP"`` or ``"WIND"``, as
    well as explicit :class:`~bearskin.values.Kw` values, pass through
    (uppercased for plain strings).

    Manual: ``sofiload_1.pdf`` tables 3.8, 3.21, 3.34 and 3.37.
    """
    if value is None or hasattr(value, "render"):
        return value
    if isinstance(value, str):
        lower = value.lower()
        if lower == "temperature":
            return Kw(temperature)
        if lower in _LOAD_KIND:
            return Kw(_LOAD_KIND[lower])
        if 1 <= len(value) <= 4 and value.isascii() and value.isalpha():
            return Kw(value.upper())
        raise ValueError(
            f"unknown load kind {value!r}; use one of "
            f"{', '.join(sorted(_LOAD_KIND))}, or a CADINP literal such as 'PZZ'"
        )
    raise TypeError(f"load kind must be a string or Kw, got {value!r}")


#: The load vectors of ``SOFILOAD NODE``: several components in one record,
#: given as a list of values. ``PP`` is the three global forces, ``MM`` the
#: three global moments, ``VV`` all six and the warping moment; ``P``, ``M``
#: and ``V`` are the same in the node's local axes. Manual:
#: ``sofiload_1.pdf`` table 3.8.
NodeLoadVector = Literal["PP", "MM", "VV", "P", "M", "V"]

#: ``GRP HING`` of ASE: whether beam end hinges in the group stay active or
#: are closed as fixed connections. Manual: ``ase_1.pdf`` 3.11.
_GROUP_HINGES = {"active": "ACTI", "fixed": "FIX"}

GroupHinges = Literal["active", "fixed"]


def group_hinges(value: GroupHinges | Any) -> Any:
    """Encode ``ASE GRP HING``: beam pin-joint state for one analysis.

    ``"active"`` (``ACTI``) keeps the hinges open, which is the default.
    ``"fixed"`` (``FIX``) closes every beam pin-joint in the group into a
    fixed connection, for comparing a staged bridge against one cast in one.

    Manual: ``ase_1.pdf`` 3.11.
    """
    return _keyword(value, _GROUP_HINGES, "group hinges")


#: ``CRAC WK`` / ``WKB`` of BEMESS: keyword modes beside a numeric limit in mm.
#: Manual: ``bemess_1.pdf`` 3.6.
_CRACK_WIDTH = {"from_zone": "PARA", "table": "TAB"}
_CRACK_WIDTH_LITERALS = frozenset({"PARA", "TAB", "WK0"})

CrackWidth = Literal["from_zone", "table"]


def crack_width(value: "CrackWidth | Number | Keyword | None") -> Any:
    """Encode ``BEMESS CRAC WK`` or ``WKB``.

    Accepts a numeric crack width limit in millimetres, a readable mode
    (``"from_zone"`` -> ``PARA`` to read the limit from
    :meth:`~bearskin.model.Model.reinforcement_zone`, ``"table"`` -> ``TAB`` to
    check bar diameters against code tables), or a raw CADINP literal
    (``"PARA"``, ``"TAB"``, ``"WK0"``, or ``Kw(...)``).

    Manual: ``bemess_1.pdf`` 3.6.
    """
    if value is None or hasattr(value, "render"):
        return value
    if isinstance(value, bool):
        raise TypeError(
            f"crack width must be a number in mm or a mode, got {value!r}"
        )
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        if value in _CRACK_WIDTH:
            return Kw(_CRACK_WIDTH[value])
        if value in _CRACK_WIDTH_LITERALS:
            return Kw(value)
        raise ValueError(
            f"unknown crack width mode {value!r}; use a number in mm, "
            f"{', '.join(sorted(_CRACK_WIDTH))}, or a CADINP literal such as 'PARA'"
        )
    raise TypeError(
        f"crack width must be a number in mm or a mode, got {value!r}"
    )

#: ``SAR MCTL`` of SOFiMSHC: how a structural area is meshed. Condensed from
#: ``sofimshc_1.pdf`` 5.13.
_AREA_MESHING = {
    "auto": "AUTO",
    "regular": "REGM",
    "single_quad": "SNGQ",
    "off": "OFF",
}

AreaMeshing = Literal["auto", "regular", "single_quad", "off"]


def area_meshing(value: AreaMeshing | Any) -> Any:
    """Encode how one structural area is meshed: ``SOFIMSHC SAR MCTL``.

    ``"auto"`` (``AUTO``) is the free mesh of quads and triangles that
    SOFiMSHC makes by default. ``"regular"`` (``REGM``) asks for a structured
    mesh, which it makes where the area has four edges and is close to a
    rectangle. ``"single_quad"`` (``SNGQ``) turns a three- or four-sided area
    into one element, which is how a load distribution area with no
    stiffness of its own is written. ``"off"`` (``OFF``) does not mesh it.

    Manual: ``sofimshc_1.pdf`` 5.13.
    """
    return _keyword(value, _AREA_MESHING, "area meshing")


#: ``SAR QREF`` of SOFiMSHC and ``QUAD POSI`` of SOFiMSHA: where a shell
#: element lies relative to its reference surface or its nodes. One word set
#: for the two records, which use the same three keywords.
_ELEMENT_POSITION = {"centre": "CENT", "above": "ABOV", "below": "BELO"}

ElementPosition = Literal["centre", "above", "below"]


def element_position(value: ElementPosition | Any) -> Any:
    """Encode where a shell lies: ``SAR QREF``, ``QUAD POSI``.

    ``"centre"`` (``CENT``) centres the elements on the structural area or on
    their nodes; it is the default. ``"above"`` (``ABOV``) puts them on the
    negative local z side and ``"below"`` (``BELO``) on the positive one, so
    the modelled surface is a face of the slab rather than its middle.

    With gravity along +z and local z down, as a bedded slab has it,
    ``"above"`` puts the underside at the nodes: the slab sits on its
    bedding. An eccentric element needs ``SYST SPAC`` in ASE, because the
    offset couples bending with membrane forces.

    Manual: ``sofimshc_1.pdf`` 5.13, ``sofimsha_1.pdf`` 3.18.
    """
    return _keyword(value, _ELEMENT_POSITION, "element position")


#: ``NRA`` of SOFiMSHA ``QUAD`` and SOFiMSHC ``SAR``: which actions an
#: element carries stiffness for, as a bitmask.
_ELEMENT_ACTION = {"plate": 1, "membrane": 2, "in_plane_bending": 4}

ElementAction = Literal["plate", "membrane", "in_plane_bending"]

#: What an element ``stiffness`` parameter takes: ``"full"``, ``"none"``, or
#: the actions it carries. ``Sequence[str]`` sits beside the ``Literal`` for
#: the reason :data:`Support` gives.
ElementStiffness: TypeAlias = (
    "Literal['full', 'none'] | Sequence[ElementAction] | Sequence[str]"
)


def element_stiffness(value: ElementStiffness | Any) -> Any:
    """Encode which actions a shell element is stiff for: ``NRA``.

    Give the actions it carries, as a list: ``["plate"]`` (1) is a slab in
    bending only, ``["membrane"]`` (2) a disk, ``["in_plane_bending"]`` (4)
    the drilling rotation about the element normal. They add up, so
    ``["plate", "membrane"]`` writes 3. ``"full"`` is all three, 7, the
    default of a quad. ``"none"`` (0) is geometry only: an element that
    carries no load, which is what a quad does that only beds a solid on
    the soil through the ``BMAT`` of its material.

    A number is not accepted, because the bitmask is what this replaces;
    ``Raw("3")`` still reaches one.

    Manual: ``sofimsha_1.pdf`` 3.18, ``sofimshc_1.pdf`` 5.13.
    """
    if value is None or hasattr(value, "render"):
        return value
    if value == "full":
        return sum(_ELEMENT_ACTION.values())
    if value == "none":
        return 0
    if isinstance(value, str):
        raise ValueError(
            f"unknown element stiffness {value!r}; use 'full', 'none' or a list "
            f"of {', '.join(_ELEMENT_ACTION)}"
        )
    if not value:
        raise ValueError(
            "an empty list of actions is geometry only; say stiffness='none'"
        )
    return sum({_choice(action, _ELEMENT_ACTION, "element action")
                for action in value})


#: ``PUNC TYPE`` of BEMESS: what a punching point is, or that it is none.
_PUNCHING_TYPE = {
    "column": "COL",
    "wall": "WALL",
    "foundation": "FOUN",
    "check_only": "CHEK",
    "off": "NO",
}

PunchingType = Literal["column", "wall", "foundation", "check_only", "off"]


def punching_type(value: PunchingType | Any) -> Any:
    """Encode what BEMESS checks for punching: ``PUNC TYPE``.

    ``"column"`` (``COL``) is a column node, the default. ``"wall"``
    (``WALL``) a wall end or corner, and ``"foundation"`` (``FOUN``) a
    foundation slab, where the soil pressure inside the critical perimeter
    reduces the load. ``"check_only"`` (``CHEK``) checks without raising
    the reinforcement beyond the minimum. ``"off"`` (``NO``) does no punching
    design at all, which a slab wants where BEMESS would otherwise take the
    end nodes of a wall for columns.

    Manual: ``bemess_1.pdf`` 3.17.
    """
    return _keyword(value, _PUNCHING_TYPE, "punching type")


#: The result components of ``MAXIMA SUPP TYPE``, for the element types a
#: model here has enveloped. The names are the manual's, and they depend on
#: the element type:
#:
#: * ``"node"``: support reactions ``PX`` .. ``P`` and moments ``MX`` ..
#:   ``MB``; displacements ``UX`` .. ``UZ`` and rotations ``URX`` .. ``URB``.
#: * ``"beam"`` and ``"design_line"``: ``N``, ``VY``, ``VZ``, ``MT``, ``MY``,
#:   ``MZ``, ``MB``, ``MT2``, and the displacements as for a node.
#: * ``"quad"``: plate moments ``MXX``, ``MYY``, ``MXY`` (all three ``M``),
#:   shear forces ``VX``, ``VY``, membrane forces ``NXX``, ``NYY``, ``NXY``
#:   (all three ``N``).
#: * ``"bedding"``: the contact pressure ``P`` and the tangential stresses
#:   ``PTX``, ``PTY``, ``PTZ``.
#: * ``"bric"``: stresses ``SX``, ``SY``, ``SZ``, ``SXY``, ``SYZ``,
#:   ``SXZ`` (all six ``S``).
#:
#: ``Sequence[str]`` is accepted beside it, so another component of the
#: manual's tables, or a name in other case (``"Vz"``), is written as given.
#: Manual: ``maxima_1.pdf`` 3.10.1.
ResultComponent = Literal[
    "PX", "PY", "PZ", "P", "MX", "MY", "MZ", "MB",
    "UX", "UY", "UZ", "URX", "URY", "URZ", "URB",
    "N", "VY", "VZ", "MT", "MT2",
    "MXX", "MYY", "MXY", "M", "VX", "NXX", "NYY", "NXY",
    "PTX", "PTY", "PTZ",
    "SX", "SY", "SZ", "SXY", "SYZ", "SXZ", "S",
]


def system_type(value: SystemType | Any) -> Any:
    """Encode the system type: ``SYST TYPE`` of either mesher.

    ``"spatial"`` is the full three-dimensional system and writes ``3D``. The
    plane types halve the unknowns, suppressing either the out-of-plane or the
    in-plane deformations: ``"plane_frame"`` (``2D``), ``"plane_stress"``
    (``2DSS``), ``"plane_strain"`` (``2DSN``), ``"axisymmetric"`` (``2DAX``),
    ``"girder_grid"`` (``2DSL``, a plane girder grid or a slab in bending) and
    ``"prestressed_plate"`` (``2DPS``). ``"section"`` (``SECT``) analyses a
    cross section as its own planar system.

    Two are not systems but instructions. ``"keep"`` (``REST``) modifies or
    extends the system already in the database; every other value deletes it
    first, results included. ``"reset"`` (``INIT``) deletes the system but
    keeps the system information.

    Manual: ``sofimshc_1.pdf`` 3.4.
    """
    return _keyword(value, _SYSTEM_TYPE, "system type")


def gravity_direction(value: GravityDirection | Any) -> Any:
    """Encode the gravity direction: ``SYST GDIR`` of either mesher.

    ``"-z"`` writes ``NEGZ``: gravity points along the negative global Z axis,
    the international convention with Z upwards. ``"+z"`` writes ``POSZ``, the
    DIN 1080 convention with Z downwards. ``"none"`` leaves the model without
    a gravity direction.

    It does more than aim the dead load. Supports, loads and the local axes of
    points and lines all default to it where nothing else is given.

    Manual: ``sofimshc_1.pdf`` 2.1 and 3.4.
    """
    return _keyword(value, _GRAVITY_DIRECTION, "gravity direction")


def analysis_problem(value: AnalysisProblem | Any) -> Any:
    """Encode the kind of analysis of ``ASE SYST PROB``.

    ``"linear"`` (``LINE``) is the default. ``"nonlinear"`` (``NONL``) takes
    the material non-linearities of springs, cables, piles and bedding into
    account -- a bedding that cannot carry tension, a friction limit -- and
    the cracked concrete of quads only with ``SYST NMAT YES`` as well.
    ``"nonlinear_sagging"`` (``NONB``) adds the inner sagging of cables.

    ``"second_order"`` (``TH2``) is P-delta, ``"third_order"`` (``TH3``)
    the full geometric non-linearity, ``"third_order_beams_second"``
    (``TH3B``) TH3 with the beams at second order. All three include
    ``NONL``. ``"lifting"`` (``LIFT``) lets a plate lift off its supports.

    Manual: ``ase_1.pdf`` 3.4.
    """
    return _keyword(value, _ANALYSIS_PROBLEM, "analysis problem")


def group_selection(value: GroupSelection | Any) -> Any:
    """Encode the group selection of ``ASE GRP VAL``.

    ``"on"`` (``FULL``) includes the group and prints its results; ``"quiet"``
    (``YES``) includes it and prints nothing; ``"off"`` (``OFF``) leaves the
    group out of the analysis. ``"linear"`` (``LINE``) and ``"linear_quiet"``
    (``LIN``) are the same two included cases, but hold the material linear.

    Manual: ``ase_1.pdf`` 3.11.
    """
    return _keyword(value, _GROUP_SELECTION, "group selection")
