"""Layer 3: the ergonomic layer.

Hand-written and grown on demand from real structural workflows: materials and
polygonal/varying sections (AQUA), structural geometry and alignments
(SOFiMSHC), direct FE elements (SOFiMSHA), actions and loads (SOFiLOAD),
prestressing (TENDON),
construction stages (CSM), linear/nonlinear/buckling analysis (ASE),
superposition and 1D design (DECREATOR, MAXIMA, BEAM, AQB), and 2D/3D shell
and punching design (BEMESS). Everything it does not cover is still reachable
through the layer-2 bindings in :mod:`bearskin.modules`, and anything neither
layer covers is reachable through :class:`bearskin.values.Raw`.

Three things justify this layer over layer 2:

* **The deck assembles itself.** Every declaration knows which SOFiSTiK module
  it belongs to, so block structure, module order, section grouping and blank
  lines are derived, not typed. Writing a model is writing Python.
* **Object numbers are allocated, not typed.** A :class:`Ref` is passed where
  CADINP wants an integer, so a renamed or reordered object cannot silently
  point at the wrong record. Each kind of object has its own ``Ref`` subclass
  -- :class:`PointRef`, :class:`MaterialRef` and the rest -- so a signature
  says which handle it wants, and passing a material where a point belongs is
  an error the editor reports.
* **Names differ from CADINP where the CADINP name is unhelpful.** That is only
  safe because this is a different abstraction; layer 2 keeps the manual's
  names.
"""

from __future__ import annotations

from ..settings import (
    AnalysisSettings,
    AquaSettings,
    BeamSettings,
    DesignElementSettings,
    LoadSettings,
    MeshSettings,
    ShellDesignSettings,
    SuperpositionSettings,
)

from .analysis import (
    Analysis,
    ThicknessFactors,
    thickness_factors,
)
from .design import (
    Combination,
    Design,
    StraightLine,
    Superposition,
    combination_title,
    design_positions,
    design_section,
    face_positions,
)
from .elements import (
    RESULT_SETS,
    BrickGrid,
    ElementGroup,
    Elements,
    GridCell,
    GridIndex,
    NodeGrid,
    QuadGrid,
    ResultSet,
    brick_box,
    brick_grid,
    graded_axis,
    quad_grid,
    selection_box,
)
from .handles import (
    SPACES,
    ActionRef,
    AreaRef,
    AtPoint,
    BeamRef,
    BoundingBox,
    BrickRef,
    CaseLike,
    DesignLineRef,
    DuctRef,
    GroupLike,
    GroupRef,
    Ids,
    IntegrationBox,
    LineRef,
    LoadCaseRef,
    MaterialRef,
    NamedRef,
    NodeRef,
    Point,
    PointRef,
    PrestressingSystemRef,
    QuadRef,
    Ref,
    SectionRef,
    SpringRef,
    StageLike,
    SuperpositionRef,
    TendonAxisRef,
    TendonRef,
    VolumeRef,
    at_point,
)
from .layout import (
    CANONICAL_ORDER,
    DEFAULT_TITLES,
    INTERPOLATION_RUN,
    PARAMETER_RUN,
    BlockPlan,
    Entry,
)
from .loads import (
    LoadCase,
    Loads,
)
from .materials import (
    Bar,
    Circle,
    CircleBars,
    LayerType,
    LineBars,
    NonEffective,
    SectionPosition,
    CurveKind,
    CurvePoint,
    Lade,
    MaterialLaw,
    Materials,
    Mohr,
    PerimeterBars,
    PlateGirder,
    PolygonSection,
    ProfileSection,
    RebarLayer,
    Section,
    SectionPart,
    SectionPoint,
    SectionVariable,
    ShearCut,
    StressPoint,
    Vertex,
    along,
    mirrored,
    scaled,
    towards,
    z_from,
)
from .shells import (
    ShellCover,
    ShellDesign,
    ShellLayer,
)
from .stages import (
    ConstructionStages,
    Stage,
    Stages,
)
from .structure import (
    Area,
    Axis,
    Placement,
    Sketch,
    Sloped,
    SpringDirection,
    Station,
    Structure,
)
from .tendons import (
    Duct,
    DuctCorner,
    DuctPoint,
    ForceFactors,
    JackSteps,
    ManualStressing,
    StressLimits,
    Stressing,
    TendonAxis,
    Tendons,
)

# Private, and not in __all__. `from bearskin.model import _station` worked
# before the module became a package, and still does.
from ._bindings import _binding as _binding
from .design import _span_positions as _span_positions
from .design import _station as _station

__all__ = [
    "CANONICAL_ORDER",
    "DEFAULT_TITLES",
    "INTERPOLATION_RUN",
    "PARAMETER_RUN",
    "RESULT_SETS",
    "SPACES",
    "ActionRef",
    "Area",
    "AreaRef",
    "AtPoint",
    "Axis",
    "Bar",
    "Circle",
    "CircleBars",
    "BeamRef",
    "BlockPlan",
    "BoundingBox",
    "BrickGrid",
    "BrickRef",
    "CaseLike",
    "Combination",
    "ConstructionStages",
    "DesignLineRef",
    "Duct",
    "DuctCorner",
    "DuctPoint",
    "DuctRef",
    "ElementGroup",
    "Entry",
    "ForceFactors",
    "GridCell",
    "GridIndex",
    "GroupLike",
    "GroupRef",
    "Ids",
    "IntegrationBox",
    "JackSteps",
    "Lade",
    "LayerType",
    "LineBars",
    "CurveKind",
    "CurvePoint",
    "MaterialLaw",
    "LineRef",
    "LoadCase",
    "LoadCaseRef",
    "Mohr",
    "ManualStressing",
    "MaterialRef",
    "Model",
    "NamedRef",
    "NodeRef",
    "NonEffective",
    "PerimeterBars",
    "Placement",
    "Point",
    "PointRef",
    "PlateGirder",
    "PolygonSection",
    "PrestressingSystemRef",
    "ProfileSection",
    "NodeGrid",
    "QuadGrid",
    "QuadRef",
    "RebarLayer",
    "Ref",
    "ResultSet",
    "Section",
    "SectionPart",
    "SectionPoint",
    "SectionPosition",
    "SectionRef",
    "SectionVariable",
    "ShearCut",
    "ShellCover",
    "ShellLayer",
    "Sketch",
    "Sloped",
    "SpringDirection",
    "SpringRef",
    "Stage",
    "StageLike",
    "Station",
    "StraightLine",
    "StressLimits",
    "Stressing",
    "Superposition",
    "SuperpositionRef",
    "TendonAxis",
    "TendonAxisRef",
    "TendonRef",
    "ThicknessFactors",
    "StressPoint",
    "Vertex",
    "VolumeRef",
    "along",
    "at_point",
    "mirrored",
    "scaled",
    "towards",
    "z_from",
    "brick_box",
    "brick_grid",
    "graded_axis",
    "quad_grid",
    "combination_title",
    "design_positions",
    "design_section",
    "face_positions",
    "selection_box",
    "thickness_factors",
]


class Model(
    Materials,
    Structure,
    Elements,
    Loads,
    Tendons,
    Stages,
    Analysis,
    Design,
    ShellDesign,
):
    """Collects declarations and builds the deck from them.

    Nothing about the ``.dat`` layout is written by hand. Each declaration
    records which module it belongs to and which section it groups with, and
    :meth:`deck` turns that into ``+PROG`` blocks in canonical module order,
    one blank line between sections, and a ``$`` caption where a section has
    one.
    """

    def __init__(self, *, header: str | None = None, trace: bool = True) -> None:
        super().__init__(header=header, trace=trace)
        #: Curated, documented control and report options per module. See
        #: :mod:`bearskin.settings`.
        self.aqua = AquaSettings(self)
        self.sofimshc = MeshSettings(self)
        self.sofiload = LoadSettings(self)
        self.decreator = DesignElementSettings(self)
        self.maxima = SuperpositionSettings(self)
        self.beam = BeamSettings(self)
        self.bemess = ShellDesignSettings(self)
        self.ase = AnalysisSettings(self)
