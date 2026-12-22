"""Read the SOFiSTiK results database (``.cdb``) through SOFiSTiK's own DLL.

Two halves, as layers 2 and 3 are:

* :meth:`Database.records` reads every record of one class under its key,
  as dicts. It is generic: the record and field names are SOFiSTiK's.
* The named readers -- :meth:`~Database.load_cases`, :meth:`~Database.nodes`,
  :meth:`~Database.displacements`, :meth:`~Database.reactions`,
  :meth:`~Database.beam_forces`, :meth:`~Database.quad_forces`,
  :meth:`~Database.bedding_pressures`, :meth:`~Database.quad_states`,
  :meth:`~Database.quad_gauss_states`, :meth:`~Database.design_forces`,
  :meth:`~Database.design_cases`, :meth:`~Database.design_reinforcement`,
  :meth:`~Database.reinforcement_layers`, :meth:`~Database.section_layers`,
  :meth:`~Database.quad_design_cases`, :meth:`~Database.quad_reinforcement`,
  :meth:`~Database.bricks`, :meth:`~Database.brick_stresses` and
  :meth:`~Database.nodal_stresses` -- return a long-format pandas frame
  and take bearskin's handles: ``at=span`` reads the beams the mesh put on a
  ``LineRef``. pandas is optional (``pip install bearskin[results]``) and is
  imported only when a named reader is called.

**Nothing of SOFiSTiK's is redistributed.** The DLL
(``interfaces/64bit/sof_cdb_w-<version>.dll``) and the record classes
(``interfaces/examples/python/sofistik_daten.py``, which SOFiSTiK generates
for each version) are loaded from the local installation at run time, as
layer 2 reads the ``.err`` files. Everything here was written from what that
installation ships: the C interface and the key catalogue in ``cdbase.chm``,
the comments in ``sofistik_daten.py``, and the Python examples beside it.

What ``cdbase.chm`` says that shapes the code:

* ``sof_cdb_init(name, 95)`` opens read-only. The DLL holds its state per
  process, so one database is open at a time.
* ``sof_cdb_get`` locks a key on the first read and releases it at the end of
  the key, so a read always runs to the end; and it leaves the read pointer
  there, so every read rewinds first.
* **A record is as long as what was stored, not as long as its class.** A
  field past the returned length was not stored and is left out of the
  ``dict``, never read as zero; a trailing array keeps the items stored.
* **One key holds records of several classes**, told apart by the value of
  their first item. ``sofistik_daten.py`` writes the rule beside each class --
  ``# 102/LC:0`` is the maximum record, ``# 102/LC:Z!`` a beam's sections --
  and :func:`selects` applies it.
* **The database stores base units** (m, rad, kN): :data:`STORED_UNITS`.

``docs/devlog.md``, "Reading the results database", has the rest.
"""

from __future__ import annotations

import ctypes
import importlib.util
import math
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    import pandas

__all__ = [
    "STORED_UNITS",
    "CdbError",
    "Database",
    "Interface",
    "RecordSpec",
    "characters",
    "interface",
    "selects",
    "text",
]

#: ``sof_cdb_init`` index that opens an existing database read-only.
READ_ONLY = 95

#: ``sof_cdb_get`` return values.
OK, TOO_LONG, END, NOT_FOUND = 0, 1, 2, 3

#: ``sof_cdb_kexist``: the key exists and holds data.
HAS_DATA = 2


class CdbError(RuntimeError):
    """The database could not be opened or read."""


# -- what the installation ships --------------------------------------------


@dataclass(frozen=True)
class RecordSpec:
    """What ``sofistik_daten.py`` says about one record class in its comments.

    ``kwh`` is the first key; ``kwl`` the second as written, such as ``"LC"``
    for any load case or ``"00"``; ``selector`` the rule on the value of the
    first item, or ``"*"`` when none is given; ``units`` the implicit unit
    code of each field that has one, keyed by field name without ``m_``.
    """

    name: str
    kwh: int
    kwl: str
    selector: str
    title: str
    units: dict[str, str]


_CLASS = re.compile(
    r"^class (?P<name>\w+)\(Structure\):\s*#\s*(?P<kwh>\d+)/(?P<kwl>[^\s:]+)"
    r"(?::(?P<selector>\S+))?\s*(?P<title>.*)$"
)
_FIELD = re.compile(r"\('m_(?P<field>\w+)',[^#]*#\s*(?:\[(?P<unit>\d+)\])?")


def _specs(source: str) -> dict[str, RecordSpec]:
    """Each record class's key, selector, title and field units, from comments."""
    headers: dict[str, dict[str, str]] = {}
    units: dict[str, dict[str, str]] = {}
    current: str | None = None
    for line in source.splitlines():
        header = _CLASS.match(line)
        if header:
            current = header["name"]
            headers[current] = header.groupdict()
            units[current] = {}
        elif current is not None and (field := _FIELD.search(line)) and field["unit"]:
            units[current][field["field"]] = field["unit"]
    return {
        name: RecordSpec(
            name=name,
            kwh=int(raw["kwh"]),
            kwl=raw["kwl"],
            selector=raw["selector"] or "*",
            title=raw["title"].strip(),
            units=units[name],
        )
        for name, raw in headers.items()
    }


@dataclass
class Interface:
    """The DLL and the record classes of one SOFiSTiK installation."""

    dll: ctypes.CDLL
    records: ModuleType
    specs: dict[str, RecordSpec]


_LOADED: dict[Path, Interface] = {}


def interface(install: Path | None = None) -> Interface:
    """Load the CDB interface of an installation, once per process.

    install is the installation directory; by default the one
    :func:`bearskin.run.find_sofistik` finds.
    """
    if install is None:
        from .run import find_sofistik

        install = find_sofistik().parent
    install = Path(install)
    if install in _LOADED:
        return _LOADED[install]

    bits = install / "interfaces" / "64bit"
    dlls = sorted(bits.glob("sof_cdb_w-*.dll"))
    daten = install / "interfaces" / "examples" / "python" / "sofistik_daten.py"
    if not dlls or not daten.is_file():
        raise CdbError(
            f"{install} has no CDB interface: expected sof_cdb_w-*.dll in {bits} "
            f"and {daten}"
        )
    if sys.platform == "win32":
        os.add_dll_directory(str(bits))
        os.add_dll_directory(str(install))
    dll = ctypes.CDLL(str(dlls[0]))
    dll.sof_cdb_init.argtypes = [ctypes.c_char_p, ctypes.c_int]
    dll.sof_cdb_init.restype = ctypes.c_int
    dll.sof_cdb_close.argtypes = [ctypes.c_int]
    dll.sof_cdb_close.restype = None
    dll.sof_cdb_kexist.argtypes = [ctypes.c_int, ctypes.c_int]
    dll.sof_cdb_kexist.restype = ctypes.c_int
    dll.sof_cdb_get.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.c_int,
    ]
    dll.sof_cdb_get.restype = ctypes.c_int
    dll.sof_cdb_kenq_ex.argtypes = [
        ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.c_int,
    ]
    dll.sof_cdb_kenq_ex.restype = None

    spec = importlib.util.spec_from_file_location("_bearskin_sofistik_daten", daten)
    assert spec is not None and spec.loader is not None
    records = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(records)

    loaded = Interface(dll, records, _specs(daten.read_text(encoding="latin-1")))
    _LOADED[install] = loaded
    return loaded


def selects(selector: str, value: int | float) -> bool:
    """Whether a record whose first item is value matches selector.

    The notation is ``cdbase.chm``'s: ``*`` any, ``+``/``-`` positive or
    negative, ``Z+``/``Z-`` the same or zero, ``Z!`` any but zero, digits with
    ``?`` as a wild digit, signed or not (``-1??`` is -100 to -199). Any
    other selector -- packed text -- matches all.
    """
    if selector == "*":
        return True
    if selector == "+":
        return value > 0
    if selector == "-":
        return value < 0
    if selector == "Z+":
        return value >= 0
    if selector == "Z-":
        return value <= 0
    if selector == "Z!":
        return value != 0
    if re.fullmatch(r"-?[\d?]+", selector):
        negative = selector.startswith("-")
        if value != int(value) or (value < 0) != negative:
            return False
        selector = selector.lstrip("-")
        digits = str(abs(int(value)))
        if "?" not in selector:
            return abs(int(value)) == int(selector)
        return len(digits) == len(selector) and all(
            s in ("?", d) for s, d in zip(selector, digits)
        )
    return True


# -- the database -------------------------------------------------------------


def _number(handle: Any) -> int:
    """The object number of a handle, or of a plain integer."""
    return int(getattr(handle, "no", handle))


def _element_number(target: Any) -> int:
    """An element number, given as a number and never as a handle.

    A ``BeamRef`` or ``QuadRef`` carries the number SOFiMSHA was given, and
    an element group offsets it -- ``BEAM 1`` in group 1 under
    ``group_divisor=1000`` is element 1001 in the database, and under a
    negative divisor the base is chosen after the mesh exists. Read at the
    handle, the result would be another element's or none, so the handle is
    refused; :meth:`ConstructionStages.output_beam` takes a number for the
    same reason.
    """
    if hasattr(target, "kind"):
        raise TypeError(
            f"an element handle carries its number before any group offset, "
            f"not the number in the database; pass that number: {target!r}"
        )
    return _number(target)


def _a(noun: str) -> str:
    return f"{'an' if noun[0] in 'aeiou' else 'a'} {noun}"


def _numbered(handle: Any, kind: str) -> int:
    """The number of a handle that must name a kind, or of a plain integer.

    ``beam_forces(span)``, with the case left out, would otherwise read load
    case ``span.no``.
    """
    found = _kind(handle, kind)
    if found != kind:
        want, got = (_a(k.replace("_", " ")) for k in (kind, found))
        raise TypeError(f"expected {want}, got {got}: {handle!r}")
    return _number(handle)


def _value(raw: Any) -> Any:
    if isinstance(raw, ctypes.Array):
        return [_value(v) for v in raw]
    # A field may itself be a record: CBRIC_STR.SG holds eight CBRIC_STR_SG,
    # the stresses at the Gauss points.
    if isinstance(raw, ctypes.Structure):
        return {name[2:]: _value(getattr(raw, name)) for name, *_ in raw._fields_}
    return raw


class Database:
    """One open results database. Use it as a context manager::

        with Database(result.cdb) as db:
            forces = db.beam_forces(case=dead)

    **One at a time.** ``sof_cdb_kexist`` takes no database index and asks
    whichever database the DLL opened last, so a second open database would
    answer for the first in silence. Opening one while another is open
    raises :class:`CdbError` instead.
    """

    _open: "Database | None" = None

    def __init__(self, path: Path | str, *, install: Path | None = None) -> None:
        self.path = Path(path)
        self._index = 0
        if not self.path.is_file():
            raise CdbError(f"no database at {self.path}")
        if Database._open is not None:
            raise CdbError(
                f"{Database._open.path} is still open; close it before opening "
                f"{self.path}, because the DLL answers key queries for one at a time"
            )
        self._interface = interface(install)
        self._dll = self._interface.dll
        self._index = self._dll.sof_cdb_init(str(self.path).encode("utf-8"), READ_ONLY)
        if self._index <= 0:
            raise CdbError(f"SOFiSTiK cannot open {self.path} (code {self._index})")
        Database._open = self

    def close(self) -> None:
        if self._index > 0:
            self._dll.sof_cdb_close(self._index)
            self._index = 0
        if Database._open is self:
            Database._open = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def spec(self, record: str) -> RecordSpec:
        """What ``sofistik_daten.py`` says about a record class, by name."""
        try:
            return self._interface.specs[record.upper()]
        except KeyError:
            raise KeyError(f"sofistik_daten.py defines no record {record!r}") from None

    def has(self, kwh: int, kwl: int) -> bool:
        """Whether the key exists and holds data."""
        return self._dll.sof_cdb_kexist(kwh, kwl) == HAS_DATA

    def keys(self, kwh: int) -> list[int]:
        """Every second key stored under a first key, lowest first.

        ``sof_cdb_kenq_ex`` with request -2 gives the lowest, and +1 the next
        higher key, until the first key changes or 0/0 comes back
        (``cdbase.chm``, CDKENQ). Keys left empty by a delete are skipped.
        """
        high, low = ctypes.c_int(kwh), ctypes.c_int(0)
        self._dll.sof_cdb_kenq_ex(self._index, ctypes.byref(high), ctypes.byref(low), -2)
        found: list[int] = []
        while high.value == kwh and (high.value, low.value) != (0, 0):
            if self.has(kwh, low.value):
                found.append(low.value)
            previous = low.value
            self._dll.sof_cdb_kenq_ex(self._index, ctypes.byref(high), ctypes.byref(low), 1)
            if high.value == kwh and low.value <= previous:
                break
        return found

    def records(self, record: str, kwl: int = 0) -> list[dict[str, Any]]:
        """Every record of one class stored under its key, as dicts.

        record is the class name in ``sofistik_daten.py``, such as
        ``"CBEAM_FOR"``; its first key comes from there, and kwl is the
        second, such as the load case number. A record of another class
        stored under the same key is passed over. A key that does not exist
        reads as no records.

        Field names lose SOFiSTiK's ``m_`` prefix. A field the record was too
        short to hold is not in its dict.
        """
        spec = self.spec(record)
        cls: type[ctypes.Structure] = getattr(self._interface.records, spec.name)
        first = cls._fields_[0][0]
        return [
            row
            for row in self._read(spec.kwh, kwl, cls)
            if first[2:] in row and selects(spec.selector, row[first[2:]])
        ]

    def _read(
        self, kwh: int, kwl: int, cls: type[ctypes.Structure]
    ) -> Iterator[dict[str, Any]]:
        if not self.has(kwh, kwl):
            return
        # The read pointer stays where the last read of this key left it,
        # which is the end. A length of 0 with Pos 0 moves it to the first
        # record and reads nothing (cdbase.chm, sof_cdb_get).
        size = max(ctypes.sizeof(cls), 4)
        buffer = ctypes.create_string_buffer(size)
        self._dll.sof_cdb_get(self._index, kwh, kwl, buffer, ctypes.c_int(0), 0)
        while True:
            length = ctypes.c_int(len(buffer))
            code = self._dll.sof_cdb_get(self._index, kwh, kwl, buffer, length, 1)
            if code == TOO_LONG:
                # The length now holds the record's own; read it again.
                buffer = ctypes.create_string_buffer(length.value)
                length = ctypes.c_int(len(buffer))
                code = self._dll.sof_cdb_get(self._index, kwh, kwl, buffer, length, -1)
            if code != OK:
                if code in (END, NOT_FOUND):
                    return
                raise CdbError(f"reading key {kwh}/{kwl} returned {code}")
            yield self._unpack(cls, buffer.raw, length.value)

    @staticmethod
    def _unpack(cls: type[ctypes.Structure], raw: bytes, length: int) -> dict[str, Any]:
        size = ctypes.sizeof(cls)
        record = cls.from_buffer_copy(raw[:size].ljust(size, b"\0"))
        row: dict[str, Any] = {}
        for name, kind, *_ in cls._fields_:
            field = getattr(cls, name)
            if field.offset + field.size <= length:
                row[name[2:]] = _value(getattr(record, name))
                continue
            # A trailing array is stored as long as it is filled: the 253
            # element numbers of 31/NR:121 are a buffer, not a count. Keep
            # the items that were stored, and stop there.
            if issubclass(kind, ctypes.Array) and field.offset < length:
                item = field.size // len(getattr(record, name))
                stored = (length - field.offset) // item
                row[name[2:]] = _value(getattr(record, name))[:stored]
            break
        return row

    # -- what the mesh made of the model -------------------------------------

    def nodes_on_point(self, point: Any) -> list[int]:
        """The nodes SOFiMSHC placed on a structural point.

        Read from each node's ``NCOD`` (key ``20/00``): bits 6 and 7 name the
        kind of structural object the node lies on, 0 for a point, and
        ``NCOD >> 8`` its number (``cdbase.chm``, record NODE). Usually one
        node; none for a point the mesh did not use.
        """
        number = _numbered(point, "point")
        return [
            node["nr"]
            for node in self.records("CNODE", 0)
            if (node["ncod"] >> 6) & 3 == _ON_POINT and node["ncod"] >> 8 == number
        ]

    def beams_on_line(self, line: Any) -> list[int]:
        """The beam elements SOFiMSHC generated on a structural line, in order.

        A line is split where a point lies on it, and the parts are stored
        as lines of their own; the heritage record ``31/0`` names them. Each
        part lists its elements in ``31/NR:121`` as a packed sequence --
        ``1001, -1010`` is 1001 to 1010 -- which is unpacked here. Only beam
        elements (type 100) are returned.
        """
        number = _numbered(line, "line")
        parts = [number]
        for heritage in self.records("CGLN_MATC", 0):
            if heritage["nr"] == number:
                parts = heritage["ids"]
                break
        beams: list[int] = []
        for part in parts:
            for generated in self.records("CGLN_ELNR", part):
                if generated["etyp"] == _BEAM:
                    beams.extend(_unpack_sequence(generated["nr"]))
        return beams

    def quads_in_area(self, area: Any) -> list[int]:
        """The quad elements SOFiMSHC generated in a structural area, in order.

        Listed in ``32/NR:121`` as a packed sequence, as a line's beams are.
        An area is not split the way a line is, so there is no heritage to
        follow. Only quad elements (type 200) are returned.
        """
        quads: list[int] = []
        for generated in self.records("CGAR_ELNR", _numbered(area, "area")):
            if generated["etyp"] == _QUAD:
                quads.extend(_unpack_sequence(generated["nr"]))
        return quads

    def _quad_numbers(self, at: Any) -> set[int] | None:
        if at is None:
            return None
        found: set[int] = set()
        for target in _many(at):
            kind = _kind(target, "quad")
            if kind == "area":
                quads = self.quads_in_area(target)
                if not quads:
                    raise LookupError(f"the mesh generated no quad in area {_number(target)}")
                found.update(quads)
            elif kind == "quad":
                found.add(_element_number(target))
            else:
                raise TypeError(f"a quad result cannot be read at a {kind}: {target!r}")
        return found

    def _node_numbers(self, at: Any) -> set[int] | None:
        if at is None:
            return None
        found: set[int] = set()
        for target in _many(at):
            kind = _kind(target, "node")
            if kind == "point":
                nodes = self.nodes_on_point(target)
                if not nodes:
                    raise LookupError(f"the mesh placed no node on point {_number(target)}")
                found.update(nodes)
            elif kind == "node":
                found.add(_number(target))
            else:
                raise TypeError(f"a node result cannot be read at a {kind}: {target!r}")
        return found

    def _beam_numbers(self, at: Any) -> set[int] | None:
        if at is None:
            return None
        found: set[int] = set()
        for target in _many(at):
            kind = _kind(target, "beam")
            if kind == "line":
                beams = self.beams_on_line(target)
                if not beams:
                    raise LookupError(f"the mesh generated no beam on line {_number(target)}")
                found.update(beams)
            elif kind == "beam":
                found.add(_element_number(target))
            else:
                raise TypeError(f"a beam result cannot be read at a {kind}: {target!r}")
        return found

    # -- named readers -------------------------------------------------------

    def load_cases(self) -> "pandas.DataFrame":
        """Every load case the database holds. Key ``12/LC``, ``CLC_CTRL``.

        That includes the cases no script declared: a superposition's
        results, the creep steps CSM stores, a buckling mode. One row per
        case: ``case``; ``kind``, the name of ``KIND`` (``linear``,
        ``nonlinear``, ``superposition``, ``influence``, ``eigenmode``,
        ``buckling``, ``design``, ``train``, ``transient``); ``action``, the
        action's letters where ``ITYP`` holds packed text, else empty;
        ``title``; ``factor``; and ``rx ry rz``, the sums of the support
        reactions (kN), which is what a hand check of the loads compares.
        """
        rows = []
        for case in self.keys(12):
            for r in self.records("CLC_CTRL", case):
                rows.append({
                    "case": case,
                    "kind": _CASE_KINDS.get(r["kind"], str(r["kind"])),
                    "action": characters([r["ityp"]]) if r["ityp"] > _PACKED else "",
                    "title": text(r.get("rtex", [])),
                    "factor": r.get("fact"),
                    "rx": r.get("rx"), "ry": r.get("ry"), "rz": r.get("rz"),
                })
                break
        return self._frame(rows, "CLC_CTRL")

    def summary(self, *, max_cases: int = 20) -> str:
        """Return a compact text overview of the database: mesh, cases, reactions and max deflections.

        Reads the CDB directly without requiring pandas, making it a fast
        equilibrium and sanity check right after a SOFiSTiK run. Limits the
        per-case listing to ``max_cases`` entries (pass ``0`` for all cases) so
        construction-stage models with hundreds of load cases stay compact.
        """
        lines: list[str] = [f"Database: {self.path.name}"]

        n_nodes = sum(1 for _ in self.records("CNODE", 0)) if self.has(20, 0) else 0
        counts = [f"{n_nodes} nodes"]
        if self.has(100, 0):
            counts.append(f"{sum(1 for _ in self.records('CBEAM', 0))} beams")
        if self.has(200, 0):
            counts.append(f"{sum(1 for _ in self.records('CQUAD', 0))} quads")
        if self.has(300, 0):
            counts.append(f"{sum(1 for _ in self.records('CBRIC', 0))} bricks")
        lines.append(f"Mesh: {', '.join(counts)}")

        result_families: list[str] = []
        for label, kwh in (
            ("displacements", 24),
            ("beam_forces", 102),
            ("design_forces", 122),
            ("beam_design", 126),
            ("quad_forces", 210),
            ("quad_design", 260),
            ("brick_stresses", 310),
        ):
            cases = self.keys(kwh)
            if cases:
                noun = "case" if len(cases) == 1 else "cases"
                result_families.append(f"{label} ({len(cases)} {noun})")
        lines.append(
            "Available results: "
            + (", ".join(result_families) if result_families else "none")
        )

        lc_keys = self.keys(12)
        if lc_keys:
            lines.append(f"Load cases ({len(lc_keys)}):")
            shown = lc_keys[:max_cases] if max_cases > 0 else lc_keys
            for case in shown:
                rec = next(iter(self.records("CLC_CTRL", case)), None)
                if rec is None:
                    continue
                kind = _CASE_KINDS.get(rec["kind"], str(rec["kind"]))
                action = (
                    f" [{characters([rec['ityp']])}]"
                    if rec["ityp"] > _PACKED
                    else ""
                )
                title = text(rec.get("rtex", []))
                title_part = f" {title!r}" if title else ""
                rx = rec.get("rx", 0.0) or 0.0
                ry = rec.get("ry", 0.0) or 0.0
                rz = rec.get("rz", 0.0) or 0.0
                disp_part = ""
                if self.has(24, case):
                    max_u = 0.0
                    for d in self.records("CN_DISP", case):
                        ux = d.get("ux", 0.0) or 0.0
                        uy = d.get("uy", 0.0) or 0.0
                        uz = d.get("uz", 0.0) or 0.0
                        mag = math.sqrt(ux * ux + uy * uy + uz * uz)
                        if mag > max_u:
                            max_u = mag
                    disp_part = f", max|u|={max_u * 1000:.2f} mm"
                lines.append(
                    f"  LC {case} ({kind}){action}{title_part}: "
                    f"R=({rx:.2f}, {ry:.2f}, {rz:.2f}) kN{disp_part}"
                )
            remaining = len(lc_keys) - len(shown)
            if remaining > 0:
                lines.append(f"  ... {remaining} more load cases (pass max_cases=0 for all)")
        else:
            lines.append("Load cases: none")
        return "\n".join(lines)

    def nodes(self) -> "pandas.DataFrame":
        """Every node: ``node``, ``x``, ``y``, ``z`` (m). Key ``20/00``."""
        rows = [
            {"node": n["nr"], "x": n["xyz"][0], "y": n["xyz"][1], "z": n["xyz"][2]}
            for n in self.records("CNODE", 0)
        ]
        return self._frame(rows, "CNODE", {"x": "xyz", "y": "xyz", "z": "xyz"})

    def displacements(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The displacements of the nodes in one load case. Key ``24/LC``.

        at limits the nodes: a point handle (the node on it), a node handle
        or number, or a list of them. One row per node: ``case``, ``node``,
        ``ux uy uz`` (m), ``urx ury urz`` (rad) and ``urb``, the warping.
        The database holds base units; the printout scales them to mm and
        mrad.
        """
        number = _numbered(case, "load_case")
        nodes = self._node_numbers(at)
        rows = [
            {"case": number, "node": r["nr"], **{k: r[k] for k in _DISPLACEMENTS if k in r}}
            for r in self.records("CN_DISP", number)
            if nodes is None or r["nr"] in nodes
        ]
        return self._frame(rows, "CN_DISP")

    def reactions(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The support forces of the supported nodes in one load case.

        Key ``24/LC``. A node is supported when its ``KFIX`` holds a fixed
        degree of freedom -- one of the seven low bits clear, since a set
        bit is a free one -- or its ``NCOD`` marks an elastic support
        (``cdbase.chm``, record NODE). A support that carries nothing is
        still a row. at limits the nodes, as in :meth:`displacements`.

        One row per node: ``case``, ``node``, ``px py pz`` (kN) and
        ``mx my mz`` (kNm), along the global axes, and ``mb``.
        """
        number = _numbered(case, "load_case")
        nodes = self._node_numbers(at)
        if nodes is None:
            nodes = {
                n["nr"]
                for n in self.records("CNODE", 0)
                if n["kfix"] & _ALL_FREE != _ALL_FREE or n["ncod"] & _ELASTIC
            }
        rows = [
            {"case": number, "node": r["nr"], **{k: r[k] for k in _REACTIONS if k in r}}
            for r in self.records("CN_DISP", number)
            if r["nr"] in nodes
        ]
        return self._frame(rows, "CN_DISP")

    def beam_forces(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The forces and deformations of every beam section in one load case.

        case is a :class:`~bearskin.model.LoadCase`, a load case handle or a
        number. Key ``102/LC``, record ``CBEAM_FOR``, which holds both ASE /
        STAR2 load cases and MAXIMA superpositions of beam elements
        (``ETYP BEAM``; :meth:`load_cases` lists them with kind
        ``"superposition"``). at limits the beams: a structural line handle
        (the beams the mesh generated on it), a beam number, or a list of
        them. A ``BeamRef`` is refused: it holds the number before an element
        group offsets it.

        One row per section, in the order stored: ``case``, ``beam``, ``x``
        (from the beam start, m), then the forces and, where the run stored
        them, the deformations, in the beam's local axes. ``cdbase.chm``
        says only ASE and STAR2 store deformations here; the ASE run of
        ``examples/continuous_beam.py`` stores none, so a column may be
        missing and a caller should not assume it. ``jump`` is True on
        the left side of a discontinuity, where SOFiSTiK stores the section
        twice and writes the first with a negative beam number.
        """
        number = _numbered(case, "load_case")
        beams = self._beam_numbers(at)
        return self._sections("CBEAM_FOR", "beam", number, beams)

    def design_forces(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The forces at the sections of every design element in one case.

        Key ``122/LC``, record ``CDSLN_FTR``: what DECREATOR integrates from
        the elements a design line names, and what MAXIMA writes for the
        cases of a superposition along design lines -- ``load_cases()``
        lists those. at limits the elements: a design line handle, its
        number, or a list.

        The layout is that of :meth:`beam_forces` (``cdbase.chm`` describes
        102, 112, 122, 142 and 219 together), with ``design_line`` for
        ``beam``: ``x`` from its start (m), the forces, and ``jump`` for the
        left side of a discontinuity.
        """
        number = _numbered(case, "load_case")
        lines = self._design_line_numbers(at)
        return self._sections("CDSLN_FTR", "design_line", number, lines)

    @staticmethod
    def _design_line_numbers(at: Any) -> set[int] | None:
        if at is None:
            return None
        lines: set[int] = set()
        for target in _many(at):
            kind = _kind(target, "design_line")
            if kind != "design_line":
                raise TypeError(f"a design result cannot be read at a {kind}: {target!r}")
            lines.add(_number(target))
        return lines

    def design_cases(self) -> "pandas.DataFrame":
        """The design cases that hold reinforcement of design elements.

        Key ``126/DC``, record ``CDSLN_RF0``: one row per design case, with
        its ``title`` -- BEAM writes ``"ULS Design"`` to case 1 -- and the
        largest longitudinal (``aslmax``) and transverse (``asbmax``)
        reinforcement and shift (``vmmax``) anywhere in it. The record gives
        both reinforcements unit code 1021, per metre, although ``aslmax``
        equals the largest ``asum`` of :meth:`design_reinforcement`, an area.
        """
        rows = [
            {
                "design_case": case, "title": text(head.get("text", [])),
                "aslmax": head.get("aslmax"), "asbmax": head.get("asbmax"),
                "vmmax": head.get("vmmax"),
            }
            for case in self.keys(126)
            for head in self.records("CDSLN_RF0", case)
        ]
        return self._frame(rows, "CDSLN_RF0")

    def design_reinforcement(self, design_case: int = 1, at: Any = None) -> "pandas.DataFrame":
        """The reinforcement BEAM designed at each section of the design elements.

        Key ``126/DC``, record ``CDSLN_RFC``, for one design case
        (:meth:`design_cases` lists them; BEAM's ULS design is 1). at limits
        the design elements, as in :meth:`design_forces`.

        One row per section: ``design_case``, ``design_line``, ``section``,
        ``x`` (m), ``asum``, the total longitudinal reinforcement (m2),
        ``ator``, the torsional (m2/m), ``vm``, the shift rule offset (m),
        and ``asbmax``, the largest transverse reinforcement (m2/m).
        ``asum`` is the printout's required ``As,z+`` plus ``As,z-``, and
        ``asbmax`` its ``as,w``.

        The area of each layer is :meth:`reinforcement_layers`. The
        transverse parts (``asb``) are left out; ``records("CDSLN_RFC",
        case)`` still returns them. Only records with a section number are
        read: the chm's second selector (``126/DC:+:+``) leaves ``NQ = 0``
        to an info record that is not yet active, and ``sofistik_daten.py``
        does not write that selector.
        """
        lines = self._design_line_numbers(at)
        rows = [
            {
                "design_case": design_case, "design_line": r["nr"], "section": r["nq"],
                **{k: r[k] for k in ("x", "asum", "ator", "vm", "asbmax") if k in r},
            }
            for r in self.records("CDSLN_RFC", design_case)
            if r["nq"] > 0 and (lines is None or r["nr"] in lines)
        ]
        return self._frame(rows, "CDSLN_RFC")

    def reinforcement_layers(
        self, design_case: int = 1, at: Any = None
    ) -> "pandas.DataFrame":
        """The reinforcement BEAM designed in each layer, at each section.

        One row per section and layer: ``design_case``, ``design_line``,
        ``section``, ``x`` (m), ``layer``, and ``area`` (m2). at limits the
        design elements, as in :meth:`design_forces`. Only the layers the
        cross-section has bars in are listed.

        ``cdbase.chm`` calls ``CDSLN_RFC.asl`` the area of each layer, and
        it is not: it is a factor on the layer's base area, the bars AQUA
        put in it (:meth:`section_layers`). So ``area`` is ``asl`` times
        that base area, for the cross-section the record names in ``NQ``.
        This was checked against the printout -- layer 1 is BEAM's
        ``As,z+`` and layer 2 its ``As,z-`` in a rectangular section -- and
        against WinGRAF's area of layer 1.

        A layer may hold more than BEAM designed into it. AQUA fixes the
        side bars of an ``SREC`` (layer 3) unless ``RTYP`` ends in ``:F``
        (``aqua_1.pdf``, SREC). A fixed layer keeps its basic area: the
        bars' area, factor 1.0, where the section gives ``ASU``/``ASO``, as
        the continuous beam does, and nothing (factor 0.0001) where it does
        not. ``asum`` of :meth:`design_reinforcement` leaves a fixed layer
        out, and BEAM counts it when it designs layers 1 and 2. Under
        ``:F`` -- even with biaxial bending (``CTRL AXIA BIAX``) and
        horizontal loads -- BEAM still designs only layers 1 (``As,z+``)
        and 2 (``As,z-``): layer 3 drops to its ``0.0001`` factor under
        ``CTRL AMIN NO``, and ``asum`` still equals layer 1 plus layer 2.
        """
        lines = self._design_line_numbers(at)
        base = self._layer_areas()
        rows = []
        for r in self.records("CDSLN_RFC", design_case):
            if r["nq"] <= 0 or (lines is not None and r["nr"] not in lines):
                continue
            areas = base.get(r["nq"])
            if areas is None:
                raise CdbError(
                    f"design element {r['nr']} names cross-section {r['nq']}, "
                    "which has no point reinforcement (9/NR:200)"
                )
            for layer, factor in enumerate(r.get("asl", [])):
                if layer in areas:
                    rows.append({
                        "design_case": design_case, "design_line": r["nr"],
                        "section": r["nq"], "x": r["x"], "layer": layer,
                        "area": factor * areas[layer],
                    })
        return self._frame(rows, "CDSLN_RFC", {"area": "asum"})

    def section_layers(self) -> "pandas.DataFrame":
        """The base area of each reinforcement layer of each cross-section.

        Key ``9/NR:200``, record ``CSECT_PRF``: one record per bar, with its
        layer (``IR % 10``) and area (``AS``). ``cdbtypesct.h`` defines
        ``PRF_IR_BITS = 10`` and packs non-effective and outside flags into
        ``IR // 10``, keeping the layer number 0 to 9 in ``IR % 10``.
        One row per section and layer: ``section``, ``layer``, ``bars``, the
        number of bars, and ``area``, their sum (m2). This is the area
        :meth:`reinforcement_layers` scales.

        AQUA expands :class:`~bearskin.model.LineBars` (``9/NR:211``),
        :class:`~bearskin.model.CircleBars` (``9/NR:212``) and
        :class:`~bearskin.model.PerimeterBars` (``9/NR:210``) into
        ``CSECT_PRF`` alongside their descriptor records, so they are
        summed here too. If an active line, circular or peripheral record
        (``9/NR:201``, ``202``, ``210``, ``211``, ``212``, ``IR >= 0``) names
        a layer that has no bars in ``CSECT_PRF``, :class:`CdbError` is
        raised rather than dropping that layer in silence; a mixed layer that
        already holds point bars alongside an unexpanded descriptor is not
        distinguished by layer presence alone.
        """
        rows = [
            {"section": section, "layer": layer, "bars": count, "area": area}
            for section, layers in sorted(self._layer_areas(counts=True).items())
            for layer, (count, area) in sorted(layers.items())
        ]
        return self._frame(rows, "CSECT_PRF", {"area": "as"})

    def _layer_areas(self, counts: bool = False) -> dict[int, dict[int, Any]]:
        """Section -> layer -> base area (m2), or (bars, area) with counts."""
        found: dict[int, dict[int, Any]] = {}
        for section in self.keys(9):
            layers: dict[int, list[Any]] = {}
            for bar in self.records("CSECT_PRF", section):
                entry = layers.setdefault(bar["ir"] % _PRF_IR_BITS, [0, 0.0])
                entry[0] += 1
                entry[1] += bar["as"]
            for other in (
                "CSECT_LRF", "CSECT_CRF", "CSECT_URF", "CSECT_LRP", "CSECT_CRP"
            ):
                for rec in self.records(other, section):
                    if rec["ir"] >= 0 and rec["ir"] % _PRF_IR_BITS not in layers:
                        raise CdbError(
                            f"cross-section {section} has reinforcement in "
                            f"{other} (layer {rec['ir'] % _PRF_IR_BITS}), "
                            "which was not expanded into CSECT_PRF"
                        )
            if layers:
                found[section] = {
                    layer: (tuple(entry) if counts else entry[1])
                    for layer, entry in layers.items()
                }
        return found

    def _sections(
        self, record: str, column: str, case: int, keep: set[int] | None
    ) -> "pandas.DataFrame":
        """The rows of a 102-style record: a signed element number, then x."""
        rows = []
        for found in self.records(record, case):
            nr = found.pop("nr")
            if keep is None or abs(nr) in keep:
                rows.append({"case": case, column: abs(nr), "jump": nr < 0, **found})
        return self._frame(rows, record)

    def quad_forces(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The forces of the quad elements in one load case. Key ``210/LC``.

        ``210/LC`` (``CQUAD_FOR``) holds both ASE load cases and MAXIMA
        superpositions of quad elements (``ETYP QUAD``; :meth:`load_cases`
        lists them with kind ``"superposition"``). at limits the elements:
        an :class:`~bearskin.model.Area` or area handle (the quads the mesh
        generated in it), a quad number, or a list of them. A ``QuadRef``
        is refused, as a ``BeamRef`` is by :meth:`beam_forces`.

        One row per element, at its centre: ``case``, ``quad``, the moments
        ``mxx myy mxy`` (kNm/m), the shear forces ``vx vy`` and the membrane
        forces ``nx ny nxy`` (kN/m), in the element's local axes.
        ``cdbase.chm`` advises the centre value for shear over the whole
        element. The values at the four Gauss points are in the record
        (``Database.records("CQUAD_FOR", case)``, field ``sg``) and are not
        repeated here.
        """
        number = _numbered(case, "load_case")
        quads = self._quad_numbers(at)
        rows = [
            {"case": number, "quad": r["nr"], **{k: r[k] for k in _QUAD_FORCES if k in r}}
            for r in self.records("CQUAD_FOR", number)
            if quads is None or r["nr"] in quads
        ]
        return self._frame(rows, "CQUAD_FOR")

    def bedding_pressures(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The bedding under each bedded quad in one load case. Key ``213/LC``.

        at limits the elements, as in :meth:`quad_forces`. One row per
        element, with the values at its centre: ``case``, ``quad``, ``pse``
        the bedding stress (kN/m2), ``pre`` the bedding force (kN) and
        ``pve`` the displacement of the bedding (m), all along the bedding's
        normal, and ``pte`` the tangential stress with its global components
        ``ptxe ptye ptze`` (kN/m2). A quad that lifted off a bedding that
        carries no tension has ``pse`` 0.

        The values at the four nodes (``ps``, ``pr``, ``pv`` ...) are in the
        record, ``Database.records("CQUAD_BED", case)``, and are not
        repeated here. The record under the same key with number 0 holds
        the maxima (``CQUAD_BEC``), and is left out.
        """
        number = _numbered(case, "load_case")
        quads = self._quad_numbers(at)
        rows = [
            {"case": number, "quad": r["nr"], **{k: r[k] for k in _BEDDING if k in r}}
            for r in self.records("CQUAD_BED", number)
            if r["nr"] > 0 and (quads is None or r["nr"] in quads)
        ]
        return self._frame(rows, "CQUAD_BED")

    def quad_states(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The non-linear state of each quad in one load case. Key ``215/LC``.

        A non-linear analysis with ``SYST NMAT YES`` stores it, at the centre
        of each element (``CQUAD_RNO``). at limits the elements, as in
        :meth:`quad_forces`. One row per element: ``case``, ``quad``,
        ``nmat``, and every field the record holds, under SOFiSTiK's names:

        * ``nmat``, the material model: 0 linear, 8 membrane, 999 layered,
          1000 concrete in state II, 2000 steel. It decides which of the
          fields below are stored, and a field not stored is not a column.
        * the strains ``esxo esyo exyo esmo`` on the upper face and
          ``esxu esyu exyu esmu`` on the lower one, and the stresses
          ``sxo syo sxyo smo`` and ``sxu syu sxyu sm_u``. ``o`` and ``u`` are
          SOFiSTiK's *oben* and *unten*. In the sagging strip of
          ``examples/steel_fibre_concrete.py``, with Z down, ``o`` is in
          compression and ``u`` cracks: ``o`` is the face up.
        * for concrete: the crack directions ``wr1o wr1u wr2o wr2u``, the
          crack widths ``w1o w1u w2o w2u``, the steel stresses in the crack
          ``sg1o sg1u sg2o sg2u``, and the extremes ``epsb`` (concrete
          compression), ``epsc`` and ``epst`` (averaged reinforcement),
          ``sigc``, ``sigt`` and ``epsr``.

        Strains are stored dimensionless and printed in per mille; crack
        widths are stored in metres and printed in millimetres. The units are
        in ``attrs["units"]``. The values at the Gauss points
        (``CQUAD_RNG``, numbers -1 to -4 after each element) and the maxima
        (``CQUAD_RNC``, number 0) are left out.
        """
        number = _numbered(case, "load_case")
        quads = self._quad_numbers(at)
        rows = []
        for r in self.records("CQUAD_RNO", number):
            if r["nr"] <= 0 or (quads is not None and r["nr"] not in quads):
                continue
            rows.append({
                "case": number, "quad": r["nr"],
                **{k: v for k, v in r.items() if k != "nr" and not isinstance(v, list)},
            })
        return self._frame(rows, "CQUAD_RNO")

    def quad_gauss_states(self, case: Any, at: Any = None) -> "pandas.DataFrame":
        """The non-linear state at each Gauss point of each quad. Key ``215/LC``.

        The same fields as :meth:`quad_states`, at the four Gauss points
        rather than at the centre: one row per point, ``case``, ``quad``,
        ``point`` (1 to 4), ``nmat`` and the rest. at limits the elements, as
        in :meth:`quad_forces`.

        The database stores each element's record (``CQUAD_RNO``, ``NR`` the
        element number) followed by its four Gauss point records
        (``CQUAD_RNG``, ``NR`` -1 to -4), so a point belongs to the element
        before it, and this reads the key in the order it was stored.
        **Where each point lies in the element is not documented** in
        ``cdbase.chm``; ``point`` is ``-NR`` and nothing more. A layered quad
        stores nothing under ``220/LC`` (``CQUAD_STR``), which holds the
        stresses of a membrane or a soil law, so the layers through the
        thickness are not readable here.
        """
        number = _numbered(case, "load_case")
        quads = self._quad_numbers(at)
        spec = self.spec("CQUAD_RNG")
        cls: type[ctypes.Structure] = getattr(self._interface.records, spec.name)
        rows = []
        element = 0
        for r in self._read(spec.kwh, number, cls):
            if "nr" not in r:
                continue
            if r["nr"] >= 0:
                element = r["nr"]
                continue
            if element == 0 or (quads is not None and element not in quads):
                continue
            rows.append({
                "case": number, "quad": element, "point": -r["nr"],
                **{k: v for k, v in r.items() if k != "nr" and not isinstance(v, list)},
            })
        return self._frame(rows, "CQUAD_RNG")

    def quad_design_cases(self) -> "pandas.DataFrame":
        """The design cases that hold BEMESS quad reinforcement.

        Key ``260/DC:0``, record ``CQUAD_RIC``: one row per distribution
        with its ``title`` (for example ``"ULS design"`` or ``"After the
        crack width design"``) and the largest reinforcement per metre in
        each layer (``aso``, ``asoq``, ``asoi`` upper; ``asu``, ``asuq``,
        ``asui`` lower, m2/m) and stirrup ratio (``ass``, m2/m2). Unused
        third-layer slots stored as ``-99999.0`` are returned as ``NaN``.
        The second ``NR = 0`` record (minima, without a title) is left out;
        this is a compact summary alongside :meth:`design_cases`, leaving
        element-total ``asse`` and crack widths ``wk6`` to
        :meth:`quad_reinforcement`.
        """
        rows: list[dict[str, Any]] = []
        for case in self.keys(260):
            heads = self.records("CQUAD_RIC", case)
            if not heads:
                continue
            head = heads[0]
            rows.append({
                "design_case": case,
                "title": text(head.get("text", [])),
                **{
                    k: _finite(head[k])
                    for k in ("aso", "asoq", "asoi", "asu", "asuq", "asui", "ass")
                    if k in head
                },
            })
        return self._frame(rows, "CQUAD_RIC")

    def quad_reinforcement(
        self, design_case: int = 1, at: Any = None
    ) -> "pandas.DataFrame":
        """The reinforcement BEMESS designed at the centre of each quad.

        Key ``260/DC:+``, record ``CQUAD_REI``, for one distribution
        (:meth:`quad_design_cases` lists them; ULS design defaults to 1).
        at limits the elements, as in :meth:`quad_forces`.

        One row per element: ``design_case``, ``quad``, the upper-face
        (``o``, SOFiSTiK *oben*; BEMESS's printed ``asu``/``asu2``/``asu3``)
        and lower-face (``u``, *unten*; BEMESS's printed
        ``asl``/``asl2``/``asl3``) longitudinal reinforcement per metre
        ``aso asoq asoi asu asuq asui`` (m2/m), shear reinforcement ``ass``
        (m2/m2) and ``asse`` (m2), shear and concrete stresses ``tau0``,
        ``sdv``, ``ssv``, ``sigbo``, ``sigbu`` (kN/m2), ``zmin`` and ``vm``
        (m), ``vedr``, ``cott``, ``ved``, ``shzmax``, ``shzx``, ``shzy``,
        ``utilc``, and the crack widths ``wko wkoq wku wkuq wkoi wkui`` from
        ``wk6`` (m).

        Uncomputed fields stored by BEMESS as ``-99999.0`` -- such as
        third-layer reinforcement in a two-layer mesh or crack widths in
        an uncracked or ULS run -- are returned as ``NaN``. The direction
        labels ``rio``..``riui`` (stored as 4-byte character codes in
        ``c_float``) and the per-layer stress/moment arrays remain readable
        via :meth:`records` on ``"CQUAD_REI"``.
        """
        quads = self._quad_numbers(at)
        rows = []
        for r in self.records("CQUAD_REI", design_case):
            if quads is not None and r["nr"] not in quads:
                continue
            row: dict[str, Any] = {
                "design_case": design_case,
                "quad": r["nr"],
                **{k: _finite(r[k]) for k in _QUAD_REINFORCEMENT if k in r},
            }
            for name, value in zip(_QUAD_CRACK_WIDTHS, r.get("wk6", ())):
                row[name] = _finite(value)
            rows.append(row)
        return self._frame(
            rows,
            "CQUAD_REI",
            {name: "wk6" for name in _QUAD_CRACK_WIDTHS},
        )

    # -- solids ---------------------------------------------------------------

    def bricks(self) -> "pandas.DataFrame":
        """Every solid element: ``brick``, ``material`` and ``nodes``. Key ``300/00``.

        ``nodes`` is a tuple of the element's distinct node numbers in the
        stored order. A hexahedron has eight. A tetrahedron is stored in the
        same eight slots with a zero and repeats -- ``2564 2738 2926 0 2739
        2739 2739 2739`` -- and so has four here.

        There is no ``at=``: an element number in SOFiMSHA is offset by its
        group's base, so no handle written before the run carries the number
        the database holds (``docs/devlog.md``, "The sixth and seventh reference
        models").
        """
        rows = [
            {"brick": r["nr"], "material": r["mat"], "nodes": _distinct(r["node"])}
            for r in self.records("CBRIC", 0)
        ]
        return self._frame(rows, "CBRIC")

    def brick_stresses(self, case: Any) -> "pandas.DataFrame":
        """The stresses at the centre of each solid element. Key ``310/LC``.

        One row per element: ``case``, ``brick`` and the six components of
        the stress tensor in **global** axes, ``sigx sigy sigz tvxy tvxz
        tvyz`` (kN/m2). These are the element's own values, not smoothed
        across its neighbours. The values at the eight Gauss points are in
        the record (``Database.records("CBRIC_STR", case)``, field ``sg``)
        and are not repeated here.
        """
        number = _numbered(case, "load_case")
        rows = [
            {"case": number, "brick": r["nr"], **{k: r[k] for k in _STRESSES if k in r}}
            for r in self.records("CBRIC_STR", number)
        ]
        return self._frame(rows, "CBRIC_STR")

    def nodal_stresses(self, case: Any) -> "pandas.DataFrame":
        """The stresses of the solid elements, smoothed to the nodes. Key ``311/LC``.

        One row per node and group: ``case``, ``group``, ``node`` and
        ``sigx sigy sigz tvxy tvxz tvyz`` (kN/m2), global axes. A node shared
        by two groups has one row in each, so a jump in stiffness between
        groups is kept. The two maximum records at the head of the key
        (``NR = 0``) are left out.
        """
        number = _numbered(case, "load_case")
        rows = [
            {
                "case": number, "group": r["ng"], "node": r["nr"],
                **{k: r[k] for k in _STRESSES if k in r},
            }
            for r in self.records("CBRIC_NST", number)
            if r["nr"] != 0
        ]
        return self._frame(rows, "CBRIC_NST")

    def _frame(
        self, rows: list[dict[str, Any]], record: str, fields: dict[str, str] | None = None
    ) -> "pandas.DataFrame":
        """A frame of rows, with the unit of each column in ``attrs["units"]``.

        The unit is the one the database stores the field's implicit unit
        code in (:data:`STORED_UNITS`), and ``[code]`` for a code that table
        does not name. fields maps a column to the field it came from,
        where the two names differ.
        """
        frame = _pandas().DataFrame(rows)
        units = self.spec(record).units
        fields = fields or {}
        frame.attrs["units"] = {
            column: STORED_UNITS.get(code, f"[{code}]")
            for column in frame.columns
            if (code := units.get(fields.get(column, column)))
        }
        return frame


#: Base units the results database stores for each implicit unit code
#: (``cdbase.chm``, "Implicit Units", CDBASE column).
#:
#: :data:`bearskin.errfile.UNITS` is a different table: the default units
#: CADINP input and printouts use, which differ for many codes (for example
#: 1003, 1004, 1011, 1020, 1081, 1090, 1200). Any unrecognised code is
#: written ``[code]``.
STORED_UNITS = {
    "1000": "m", "1001": "m", "1002": "m2", "1003": "m", "1004": "rad",
    "1005": "1/m", "1006": "m", "1007": "m2", "1008": "m3", "1009": "1/m",
    "1010": "m", "1011": "m", "1012": "m2", "1013": "m3", "1014": "m4",
    "1015": "m5", "1016": "m6", "1017": "1/m2", "1018": "1/m3",
    "1019": "m2/m", "1020": "m2", "1021": "m2/m", "1022": "m2/m2",
    "1023": "m", "1024": "m", "1025": "m", "1026": "m", "1027": "m2",
    "1028": "kN", "1029": "m2 or m2/m", "1030": "t", "1031": "m",
    "1032": "m", "1033": "rad", "1034": "1/m",
    "1080": "kPa", "1081": "-", "1082": "1/m", "1083": "1/K",
    "1086": "t/m", "1087": "t/m2", "1088": "kN/m2", "1089": "kN/m2",
    "1090": "kN/m2", "1091": "kN/m3", "1092": "kN/m2", "1093": "kN/m2",
    "1094": "kNm", "1095": "kN/m", "1096": "kN/m2", "1097": "kN/m3",
    "1098": "kNm/rad", "1099": "kNm/m/rad", "1100": "kNm/m2/rad",
    "1101": "kN", "1102": "kN", "1103": "kNm", "1104": "kNm",
    "1105": "kNm2", "1111": "kN/m", "1112": "kN/m", "1113": "kNm/m",
    "1114": "kNm/m", "1151": "kN", "1152": "kNm", "1153": "kN/m",
    "1154": "kNm/m", "1155": "kN/m2", "1156": "kNm/m2",
    "1157": "kN/rad", "1158": "kNm2/m", "1159": "kNm3",
    "1160": "kNsec/m3", "1161": "kNsec/m",
    "1180": "t", "1181": "t/m", "1182": "tm2", "1183": "tm2/m",
    "1184": "t/m2", "1188": "kN/m", "1189": "kN/m3",
    "1190": "kN", "1191": "kN/m", "1192": "kN/m2", "1193": "kN/m3",
    "1194": "kNm", "1195": "kNm/m", "1196": "kNm/m2",
    "1200": "rad", "1201": "m/sec", "1202": "m/sec2", "1203": "m/sec",
    "1204": "kNsec/m", "1205": "kNsecm", "1206": "rad/sec",
    "1207": "rad/sec2", "1208": "1/msec", "1209": "1/msec2",
    "1210": "m", "1211": "l/sec", "1212": "m/sec", "1213": "l/sec/m",
    "1214": "l/sec/m2", "1215": "C", "1216": "W", "1217": "W/m",
    "1218": "W/m2", "1219": "Wsec/kg", "1220": "kNsec/m2",
    "1221": "m2/sec", "1222": "m2/sec2", "1223": "m2/sec3",
    "1224": "kg/m3", "1225": "kg/sec", "1226": "kg/sec/m",
    "1227": "kg/sec/m2", "1228": "kg/sec/m3", "1229": "l/sec/m3",
    "1230": "W/m3", "1231": "W/K/m", "1232": "kJ/K/m3", "1233": "m3/m",
    "1234": "kg/Pa", "1235": "degree/m", "1236": "kg/m3", "1237": "C",
    "1238": "tCO2e", "1239": "kgCO2e/kg", "1240": "kgCO2e/m3",
    "1250": "Hz", "1280": "bar", "1281": "K", "1282": "W",
    "1283": "W/m2", "1284": "Km2/W", "1285": "Wsec",
    "1290": "sec", "1291": "sec or Hz", "1299": "-", "1300": "kNsec",
}

#: CNODE ``NCOD``: bits 6-7 name what the node lies on; 0 is a point.
_ON_POINT = 0
#: CNODE ``NCOD`` bit 4: the node has an elastic support.
_ELASTIC = 16
#: CNODE ``KFIX`` bits 0-6, set when that degree of freedom is free.
_ALL_FREE = 127
#: 31/NR:121 and 32/NR:121 ``ETYP`` of a beam and of a quad element.
_BEAM = 100
_QUAD = 200
#: ``cdbtypesct.h`` ``PRF_IR_BITS``: ``IR % 10`` is the layer, ``IR // 10`` flags.
_PRF_IR_BITS = 10
#: Sentinel BEMESS stores in ``CQUAD_RIC`` / ``CQUAD_REI`` for uncomputed fields.
_CDB_UNSET = -99999.0

_DISPLACEMENTS = ("ux", "uy", "uz", "urx", "ury", "urz", "urb")
_REACTIONS = ("px", "py", "pz", "mx", "my", "mz", "mb")
_QUAD_FORCES = ("mxx", "myy", "mxy", "vx", "vy", "nx", "ny", "nxy")
_BEDDING = ("pse", "pre", "pve", "pte", "ptxe", "ptye", "ptze")
_QUAD_REINFORCEMENT = (
    "aso", "asoq", "asoi", "asu", "asuq", "asui", "ass", "asse",
    "tau0", "sdv", "ssv", "sigbo", "sigbu", "zmin", "vm", "vedr", "cott",
    "ved", "shzmax", "shzx", "shzy", "utilc",
)
_QUAD_CRACK_WIDTHS = ("wko", "wkoq", "wku", "wkuq", "wkoi", "wkui")
_STRESSES = ("sigx", "sigy", "sigz", "tvxy", "tvxz", "tvyz")


def _finite(value: float) -> float:
    """Replace BEMESS's ``-99999.0`` unset sentinel with ``NaN``."""
    return math.nan if value == _CDB_UNSET else value


def _kind(target: Any, default: str) -> str:
    """What a handle names: its own kind, or that of the Ref it carries.

    ``Area`` and ``LoadCase`` hold their ``Ref`` in ``ref``; a plain number
    is taken to be the default kind.
    """
    kind = getattr(target, "kind", None) or getattr(getattr(target, "ref", None), "kind", None)
    return kind or default


#: CLC_CTRL ``KIND``, by its ``cdbase.chm`` definition.
_CASE_KINDS = {
    0: "linear", 1: "nonlinear", 2: "superposition", 3: "influence",
    4: "eigenmode", 5: "buckling", 6: "design", 7: "train", 8: "transient",
}
#: CLC_CTRL ``ITYP``: an action is packed text, and so always above this.
_PACKED = 1_000_000


def text(packed: list[int]) -> str:
    """A ``[str]`` field: two Unicode characters to each integer.

    ``icode = 65536 * character(2) + character(1)``, ended by a zero
    (``cdbase.chm``, Environment). Titles and designations are stored so.
    """
    out: list[str] = []
    for value in packed:
        for code in (value & 0xFFFF, (value >> 16) & 0xFFFF):
            if code == 0:
                return "".join(out).strip()
            out.append(chr(code))
    return "".join(out).strip()


def characters(packed: list[int]) -> str:
    """A ``[chr]`` field: four ANSI characters to each integer, low byte first.

    How an action's letters are stored in ``CLC_CTRL.ITYP`` (``cdbase.chm``,
    and SOFiSTiK's ``decode_encode_py.py`` example). Padding is stripped.
    """
    raw = b"".join(int(v).to_bytes(4, "little", signed=True) for v in packed)
    return raw.split(b"\0", 1)[0].decode("cp1252", errors="replace").strip()


def _many(at: Any) -> list[Any]:
    """One target or a list of them, as a list."""
    return list(at) if isinstance(at, (list, tuple, set, frozenset)) else [at]


def _distinct(nodes: list[int]) -> tuple[int, ...]:
    """The node numbers of an element, without the zeros and the repeats."""
    return tuple(dict.fromkeys(n for n in nodes if n))


def _unpack_sequence(packed: list[int]) -> list[int]:
    """``cdbase.chm``'s packed list: ``21, -23`` is 21, 22, 23.

    A positive number is a start or a single number, and a negative one the
    end of the sequence that started at the number before it. The buffer is
    padded with zeros after the last number.
    """
    out: list[int] = []
    for value in packed:
        if value > 0:
            out.append(value)
        elif value < 0 and out:
            out.extend(range(out[-1] + 1, -value + 1))
        else:
            break
    return out


def _pandas() -> ModuleType:
    try:
        import pandas
    except ImportError:
        raise ImportError(
            "the named CDB readers return pandas frames; "
            "install them with: pip install bearskin[results]"
        ) from None
    return pandas
