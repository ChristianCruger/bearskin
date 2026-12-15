"""bearskin.cdb: the results database, read through SOFiSTiK's own DLL.

The pure half -- the selector notation, the comments of ``sofistik_daten.py``,
a record shorter than its class -- is tested on inputs written here. The
reader itself is tested against the printout of the same run: ASE prints the
beam forces it stores, so two independent readers of one result must agree,
to the digit SOFiSTiK prints.
"""

from __future__ import annotations

import ctypes
import math
import re

import pytest

from bearskin.cdb import (
    STORED_UNITS,
    CdbError,
    Database,
    _finite,
    _specs,
    _unpack_sequence,
    characters,
    selects,
    text,
)
from bearskin.model.handles import (
    AreaRef,
    BeamRef,
    DesignLineRef,
    LineRef,
    LoadCaseRef,
    PointRef,
    QuadRef,
)
from bearskin.printout import NUMBER, _last_place, load_sums, node_table, number, read
from bearskin.run import SofistikNotFound, find_sofistik, run
from bearskin.values import Kw

try:
    find_sofistik()
    HAVE_SOFISTIK = True
except SofistikNotFound:
    HAVE_SOFISTIK = False

needs_sofistik = pytest.mark.skipif(not HAVE_SOFISTIK, reason="no SOFiSTiK installation")

# -- the selector notation of cdbase.chm --------------------------------------


@pytest.mark.parametrize(
    "selector, value, expected",
    [
        ("*", -3, True),
        ("+", 1, True), ("+", 0, False),
        ("-", -1, True), ("-", 0, False),
        ("Z+", 0, True), ("Z+", -1, False),
        ("Z-", 0, True), ("Z-", 1, False),
        ("Z!", 1001, True), ("Z!", -1001, True), ("Z!", 0, False),
        ("0", 0, True), ("0", 5, False),
        ("10?01", 10301, True), ("10?01", 10302, False), ("10?01", 1001, False),
        ("chr", 12345, True),
        ("-1", -1, True), ("-1", 0, False), ("-1", 1, False),
        ("-1??", -125, True), ("-1??", -25, False), ("-1??", 125, False),
        ("-??", -10, True), ("-??", -100, False),
    ],
)
def test_a_selector_matches_the_first_item(selector, value, expected):
    assert selects(selector, value) is expected


# -- what sofistik_daten.py says in its comments ------------------------------

DATEN = """\
class CBEAM_FOC(Structure):        # 102/LC:0  Maximum of beam forces
   _fields_ = [
         ('m_id', c_int),          #        identifier 0
         ('m_n', c_float),         # [1101] normal force
      ]
class CNODE(Structure):            # 20/00  Nodes
   _fields_ = [
         ('m_nr', c_int),          #        node-number
         ('m_xyz', c_float * 3)    # [1001] X-Y-Z-ordinates
      ]
"""


def test_the_key_selector_and_units_are_read_from_the_comments():
    specs = _specs(DATEN)
    assert specs["CBEAM_FOC"].kwh == 102
    assert specs["CBEAM_FOC"].kwl == "LC"
    assert specs["CBEAM_FOC"].selector == "0"
    assert specs["CBEAM_FOC"].units == {"n": "1101"}
    assert specs["CNODE"].selector == "*"
    assert specs["CNODE"].units == {"xyz": "1001"}


def test_stored_units_hold_cdb_base_units_separate_from_cadinp_defaults():
    from bearskin.errfile import UNITS as CADINP_DEFAULTS

    assert STORED_UNITS["1011"] == "m" and CADINP_DEFAULTS["1011"] == "mm"
    assert STORED_UNITS["1020"] == "m2" and CADINP_DEFAULTS["1020"] == "cm2"
    assert STORED_UNITS["1029"] == "m2 or m2/m" and CADINP_DEFAULTS["1029"] == "cm2 or cm2/m"
    assert STORED_UNITS["1081"] == "-" and CADINP_DEFAULTS["1081"] == "o/oo"
    assert STORED_UNITS["1090"] == "kN/m2" and CADINP_DEFAULTS["1090"] == "N/mm2"
    assert STORED_UNITS["1200"] == "rad" and CADINP_DEFAULTS["1200"] == "degree"
    assert set(CADINP_DEFAULTS) - {"0005"} <= set(STORED_UNITS)


# -- a record shorter than its class ------------------------------------------


class _Record(ctypes.Structure):
    _fields_ = [("m_nr", ctypes.c_int), ("m_n", ctypes.c_float), ("m_ux", ctypes.c_float)]


def test_a_field_past_the_stored_length_is_left_out_not_read_as_zero():
    raw = bytes(_Record(7, 2.5, 9.0))
    assert Database._unpack(_Record, raw, ctypes.sizeof(_Record)) == {
        "nr": 7, "n": 2.5, "ux": 9.0
    }
    assert Database._unpack(_Record, raw[:8], 8) == {"nr": 7, "n": 2.5}


# -- against a run -------------------------------------------------------------


@pytest.fixture(scope="module")
def beam(tmp_path_factory):
    import continuous_beam

    dat = tmp_path_factory.mktemp("cdb") / "beam.dat"
    continuous_beam.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


def _printed(erg, case: int) -> list[tuple[str, ...]]:
    """The beam forces ASE printed for one case: x, N, Vy, Vz, Mt, My, Mz.

    A long table goes on over a page break under its heading again, so every
    occurrence of the heading opens it, and a title line closes it.
    """
    heading = f"Beam Forces and Moments Loadcase {case:>6}"
    found, inside = [], False
    for line in read(erg).splitlines():
        if heading in line:
            inside = True
        elif re.match(r"^ {6}[A-Z]", line):
            inside = False
        elif inside and len(values := NUMBER.findall(line)) == 7:
            found.append(tuple(values))
    return found


@needs_sofistik
@pytest.mark.parametrize("case", [1, 2, 3])
def test_the_database_agrees_with_the_printout(beam, case):
    with beam.database() as db:
        frame = db.beam_forces(LoadCaseRef(case))
    printed = _printed(beam.echo, case)
    assert len(printed) == len(frame) == 40

    columns = ["x", "n", "vy", "vz", "mt", "my", "mz"]
    for row, line in zip(frame[columns].itertuples(index=False), printed):
        for stored, text in zip(row, line):
            # SOFiSTiK rounds what it stores to what it prints.
            assert abs(stored - number(text)) <= _half_place(text), (row, line)


@needs_sofistik
def test_the_frame_names_its_case_beam_and_units(beam):
    with beam.database() as db:
        frame = db.beam_forces(1)
    assert set(frame["case"]) == {1}
    assert list(frame["beam"].unique()) == list(range(1001, 1021))
    assert not frame["jump"].any()
    assert frame.attrs["units"]["my"] == "kNm"


@needs_sofistik
def test_a_case_with_no_results_reads_as_an_empty_frame(beam):
    with beam.database() as db:
        assert db.beam_forces(9999).empty


# -- packed lists and trailing arrays -----------------------------------------


@pytest.mark.parametrize(
    "packed, expected",
    [
        ([1001, -1004, 0, 0], [1001, 1002, 1003, 1004]),
        ([21, -23, 30, 0], [21, 22, 23, 30]),
        ([5], [5]),
        ([0, 7], []),
    ],
)
def test_a_packed_element_list_is_unpacked(packed, expected):
    assert _unpack_sequence(packed) == expected


class _Listing(ctypes.Structure):
    _fields_ = [("m_id", ctypes.c_int), ("m_nr", ctypes.c_int * 253)]


def test_a_trailing_array_keeps_the_items_that_were_stored():
    record = _Listing(121)
    record.m_nr[0], record.m_nr[1] = 1001, -1010
    raw = bytes(record)
    assert Database._unpack(_Listing, raw, 12) == {"id": 121, "nr": [1001, -1010]}


# -- what the mesh made of the model, against a run --------------------------


@needs_sofistik
def test_reading_a_key_twice_reads_it_twice(beam):
    # The read pointer stays at the end of a key; each read rewinds it.
    with beam.database() as db:
        assert len(db.beam_forces(1)) == len(db.beam_forces(1)) == 40


@needs_sofistik
def test_a_line_handle_names_the_beams_the_mesh_put_on_it(beam):
    # SOFiMSHC splits line 1 at the middle support into two parts.
    with beam.database() as db:
        assert db.beams_on_line(LineRef(1)) == list(range(1001, 1021))
        assert set(db.beam_forces(1, at=LineRef(1))["beam"]) == set(range(1001, 1021))
        assert set(db.beam_forces(1, at=[1001, 1020])["beam"]) == {1001, 1020}


@needs_sofistik
def test_a_point_handle_names_the_node_on_it(beam):
    with beam.database() as db:
        assert db.nodes_on_point(PointRef(2)) == [2]
        nodes = db.nodes().set_index("node")
        assert nodes.loc[2, "x"] == pytest.approx(5.0)
        assert list(db.displacements(1, at=PointRef(2))["node"]) == [2]


@needs_sofistik
def test_a_handle_of_the_wrong_kind_is_refused(beam):
    with beam.database() as db:
        with pytest.raises(TypeError, match="node result cannot be read at a line"):
            db.displacements(1, at=LineRef(1))
        with pytest.raises(TypeError, match="beam result cannot be read at a point"):
            db.beam_forces(1, at=PointRef(1))


@needs_sofistik
@pytest.mark.parametrize("case", [1, 2, 3])
def test_the_reactions_agree_with_the_printout(beam, case):
    printed = node_table(beam.echo, f"Nodal Reactions  Loadcase {case:>6}", 6)
    with beam.database() as db:
        frame = db.reactions(LoadCaseRef(case)).set_index("node")
    assert sorted(frame.index) == sorted(printed) == [1, 2, 3]
    for node, line in printed.items():
        stored = frame.loc[node, ["px", "py", "pz", "mx", "my", "mz"]]
        for value, text in zip(stored, line):
            assert abs(value - number(text)) <= _half_place(text), (node, line)


@needs_sofistik
@pytest.mark.parametrize("case", [1, 2, 3])
def test_the_displacements_agree_with_the_printout(beam, case):
    # Printed in mm and mrad; stored in m and rad.
    printed = node_table(beam.echo, f"Nodal Displacements  Loadcase {case:>6}", 6)
    with beam.database() as db:
        frame = db.displacements(case).set_index("node")
    assert sorted(frame.index) == sorted(printed)
    for node, line in printed.items():
        stored = frame.loc[node, ["ux", "uy", "uz", "urx", "ury", "urz"]] * 1000
        for value, text in zip(stored, line):
            assert abs(value - number(text)) <= _half_place(text), (node, line)


def _half_place(text: str) -> float:
    """Half a unit of the last printed place, which is how SOFiSTiK rounds."""
    return _last_place(text) / 2 + 1e-9


@needs_sofistik
def test_a_case_of_another_kind_is_refused(beam):
    # beam_forces(span), the case left out, would read load case span.no.
    with beam.database() as db, pytest.raises(TypeError, match="load case"):
        db.beam_forces(LineRef(1))


@needs_sofistik
def test_the_mesh_maps_refuse_a_handle_of_another_kind(beam):
    with beam.database() as db:
        with pytest.raises(TypeError, match="expected a point"):
            db.nodes_on_point(LineRef(1))
        with pytest.raises(TypeError, match="expected a line"):
            db.beams_on_line(PointRef(1))
        with pytest.raises(TypeError, match="expected an area"):
            db.quads_in_area(LineRef(1))


@needs_sofistik
def test_an_element_handle_is_refused_and_its_number_taken(beam):
    # A BeamRef holds the number before a group offsets it, so it could name
    # another element in the database; the plain number is what is stored.
    with beam.database() as db:
        with pytest.raises(TypeError, match="group offset"):
            db.beam_forces(1, at=BeamRef(1001))
        assert len(db.beam_forces(1, at=1001)) > 0


@needs_sofistik
def test_a_signed_selector_keeps_out_the_records_it_does_not_name(beam):
    with beam.database() as db:
        spec = db.spec("CMTOT")
        rows = db.records("CMTOT", 1)
    assert spec.selector == "-1"
    assert rows and {row["id"] for row in rows} == {-1}


@needs_sofistik
def test_a_path_with_a_non_ascii_folder_opens(beam, tmp_path):
    # sof_cdb_init takes the path as UTF-8 bytes; the ANSI code page fails.
    folder = tmp_path / "Crüger"
    folder.mkdir()
    copy = folder / "beam.cdb"
    copy.write_bytes(beam.cdb.read_bytes())
    with Database(copy) as db:
        assert len(db.nodes()) > 0


# -- quads: the T-beam of two structural areas ---------------------------------


@pytest.fixture(scope="module")
def tbeam(tmp_path_factory):
    """quad_tbeam.py, with ASE told to print the shell forces it stores."""
    import quad_tbeam

    lines = quad_tbeam.build().deck().lines()
    out: list[str] = []
    block = ""
    for line in lines:
        out.append(line)
        if line.startswith("+PROG"):
            block = line.split()[1]
        elif line.startswith("HEAD") and block == "ASE":
            out.append("ECHO FORC FULL")
            block = ""
    assert out.count("ECHO FORC FULL") > lines.count("ECHO FORC FULL")
    dat = tmp_path_factory.mktemp("cdb_tbeam") / "tbeam.dat"
    dat.write_text("\r\n".join(out) + "\r\n", encoding="ascii", newline="")
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


def _shell_forces(erg, case: int) -> dict[int, tuple[str, ...]]:
    """The shell forces ASE printed for one case, by element number.

    The column header ``      Grp el-no.`` starts where a title does, so a
    title cannot close this table; the next ``Loadcase`` heading does.
    """
    heading = f"Shell Forces and Moments Loadcase {case:>6}"
    found: dict[int, tuple[str, ...]] = {}
    inside = False
    for line in read(erg).splitlines():
        if "Loadcase" in line:
            inside = heading in line
        elif inside and len(values := NUMBER.findall(line)) == 8:
            group, element = line.split()[:2]
            if group.isdigit() and element.isdigit():
                found[int(element)] = tuple(values)
    return found


@needs_sofistik
def test_an_area_handle_names_the_quads_the_mesh_put_in_it(tbeam):
    with tbeam.database() as db:
        flange, web = db.quads_in_area(AreaRef(1)), db.quads_in_area(AreaRef(2))
        everything = set(db.quad_forces(1)["quad"])
        assert flange and web and not set(flange) & set(web)
        assert set(flange) | set(web) == everything
        assert set(db.quad_forces(1, at=AreaRef(2))["quad"]) == set(web)


@needs_sofistik
@pytest.mark.parametrize("case", [1, 2])
def test_the_quad_forces_agree_with_the_printout(tbeam, case):
    printed = _shell_forces(tbeam.echo, case)
    with tbeam.database() as db:
        frame = db.quad_forces(case).set_index("quad")
    assert len(printed) == len(frame) > 900
    columns = ["mxx", "myy", "mxy", "vx", "vy", "nx", "ny", "nxy"]
    for quad, line in printed.items():
        for value, text in zip(frame.loc[quad, columns], line):
            assert abs(value - number(text)) <= _half_place(text), (quad, line)


@needs_sofistik
def test_the_units_are_those_the_database_stores_not_those_it_prints(beam):
    # cdbase.chm, Implicit Units: displacements are stored in m and printed
    # in mm, rotations stored in rad and printed in mrad.
    with beam.database() as db:
        assert db.displacements(1).attrs["units"]["uz"] == "m"
        assert db.displacements(1).attrs["units"]["ury"] == "rad"
        assert db.reactions(1).attrs["units"]["pz"] == "kN"
        assert db.reactions(1).attrs["units"]["my"] == "kNm"
        assert db.beam_forces(1).attrs["units"]["vz"] == "kN"


# -- text, and the load cases ---------------------------------------------------


def test_a_str_field_holds_two_unicode_characters_to_an_integer():
    # cdbase.chm: icode = 65536 * character(2) + character(1), ended by zero.
    assert text([0x6F004C, 0x640061, 0x610063, 0x650073, 0x310020, 0, 0]) == "Loadcase 1"
    assert text([0x00FC0047]) == "Gü"


def test_a_chr_field_holds_four_ansi_characters_to_an_integer():
    # SOFiSTiK's decode_encode_py.py example: "ZC  " is 538985306.
    assert characters([538985306]) == "ZC"
    assert characters([538976327]) == "G"


@needs_sofistik
def test_the_load_cases_carry_the_deck_titles_and_actions(beam):
    with beam.database() as db:
        cases = db.load_cases().set_index("case")
    assert list(cases.index) == [1, 2, 3]
    assert list(cases["title"]) == ["Loadcase 1", "Loadcase 2", "Loadcase 3"]
    assert list(cases["action"]) == ["G", "Q", "Q"]
    assert set(cases["kind"]) == {"linear"}


@needs_sofistik
def test_the_reaction_sums_balance_the_printed_load_sums(beam):
    sums = load_sums(beam.echo)
    with beam.database() as db:
        cases = db.load_cases().set_index("case")
    for case, (x, y, z) in sums.items():
        assert cases.loc[case, "rz"] == pytest.approx(-z, abs=0.05)


@needs_sofistik
def test_a_superposition_lists_its_own_cases(tbeam):
    with tbeam.database() as db:
        cases = db.load_cases()
    combined = cases[cases["kind"] == "superposition"]
    assert len(combined) == 4
    assert combined["title"].str.contains("Combination 101").all()


# -- design elements: what DECREATOR integrates and MAXIMA superposes ---------


def _design_rows(erg, case: int) -> dict[str, tuple[str, ...]]:
    """The design element forces printed for one case, by station.

    A row that opens a station names the design element, x and the case:
    ``1 0.200   2125 MAXD-VZ  0.6 ...``. The eight forces are the last eight
    numbers on the line, because the designation may hold digits.
    """
    found: dict[str, tuple[str, ...]] = {}
    for line in read(erg).splitlines():
        match = re.match(r"^\s+1\s+(\d+\.\d{3})\s+(\d+)\s", line)
        if match and int(match[2]) == case:
            values = tuple(NUMBER.findall(line)[-8:])
            assert found.setdefault(match[1], values) == values, line
    return found


@needs_sofistik
@pytest.mark.parametrize("case", [1, 2125])
def test_the_design_forces_agree_with_the_printout(tbeam, case):
    # Case 1 is a load case DECREATOR integrated; 2125 is MAXIMA's maximum
    # Vz of combination 101, which no script declared.
    printed = _design_rows(tbeam.echo, case)
    with tbeam.database() as db:
        frame = db.design_forces(case, at=DesignLineRef(1))
    assert len(printed) > 10
    columns = ["n", "vy", "vz", "mt", "my", "mz", "mb", "mt2"]
    by_station = {f"{x:.3f}": row for x, row in zip(frame["x"], frame[columns].values)}
    for station, line in printed.items():
        for value, text_value in zip(by_station[station], line):
            assert abs(value - number(text_value)) <= _half_place(text_value), (station, line)


@needs_sofistik
def test_a_design_result_is_not_read_at_a_beam(tbeam):
    with tbeam.database() as db:
        with pytest.raises(TypeError, match="design result cannot be read at a line"):
            db.design_forces(1, at=LineRef(1))


# -- five lines: two spans and three columns ----------------------------------


@pytest.fixture(scope="module")
def frame_model(tmp_path_factory):
    import wommelsdorf_beam

    dat = tmp_path_factory.mktemp("cdb_wommelsdorf") / "frame.dat"
    wommelsdorf_beam.build().deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


@needs_sofistik
def test_each_line_gets_its_own_beams_whatever_their_numbers(frame_model):
    # The columns are lines 1011 to 1013 and their beams 1001 to 1018, so
    # beam 1011 lies on line 1012. A number typed by hand would get that
    # wrong; the handle cannot.
    import wommelsdorf_beam

    spans, columns = [LineRef(1), LineRef(2)], [LineRef(1011 + i) for i in range(3)]
    with frame_model.database() as db:
        on = {line.no: db.beams_on_line(line) for line in spans + columns}
        beams = {r["nr"]: r["node"] for r in db.records("CBEAM", 0)}
        where = db.nodes().set_index("node")

    found = [beam for line in on.values() for beam in line]
    assert sorted(found) == sorted(beams), "every beam on exactly one line"
    assert 1011 in on[1012]

    for column, x in zip(columns, wommelsdorf_beam.SUPPORTS):
        for beam in on[column.no]:
            for node in beams[beam]:
                assert where.loc[node, "x"] == pytest.approx(x)
    for span in spans:
        for beam in on[span.no]:
            for node in beams[beam]:
                assert where.loc[node, "z"] == pytest.approx(0.0)


# -- design reinforcement, against BEAM's summary ------------------------------


def _summary(erg) -> dict[str, tuple[str, ...]]:
    """BEAM's summary of design case 1: x, then As,z+, As,z-, as,w required."""
    found: dict[str, tuple[str, ...]] = {}
    inside = False
    for line in read(erg).splitlines():
        if "Summary of the reinforcement - Design Case No. 1" in line:
            inside = True
        elif inside and not line.strip():
            break
        elif inside and len(values := NUMBER.findall(line)) == 7:
            found[values[0]] = tuple(values[1:4])
    return found


@needs_sofistik
def test_the_design_reinforcement_agrees_with_the_beam_summary(beam):
    printed = _summary(beam.echo)
    with beam.database() as db:
        frame = db.design_reinforcement(1, at=DesignLineRef(1))
        cases = db.design_cases().set_index("design_case")
    assert cases.loc[1, "title"] == "ULS Design"
    assert len(printed) == 11
    by_station = {f"{x:.3f}": row for x, row in zip(frame["x"], frame.itertuples())}
    for station, (top, bottom, shear) in printed.items():
        row = by_station[station]
        cm2 = 1e4  # stored in m2, printed in cm2
        assert abs(row.asum * cm2 - (number(top) + number(bottom))) <= 0.006, station
        assert abs(row.asbmax * cm2 - number(shear)) <= _half_place(shear), station
    assert cases.loc[1, "aslmax"] == pytest.approx(frame["asum"].max())


@needs_sofistik
def test_each_layer_agrees_with_the_printed_required_reinforcement(beam):
    # Layer 1 holds the bars at z = +0.35 and layer 2 those at z = -0.35, so
    # they are BEAM's As,z+ and As,z-. The database stores a factor on each
    # layer's base area, which reinforcement_layers multiplies out.
    printed = _summary(beam.echo)
    with beam.database() as db:
        layers = db.reinforcement_layers(1, at=DesignLineRef(1))
        total = db.design_reinforcement(1, at=DesignLineRef(1))
        base = db.section_layers().set_index(["section", "layer"])["area"]
    cm2 = 1e4
    table = layers.pivot_table(index="x", columns="layer", values="area") * cm2
    by_station = {f"{x:.3f}": row for x, row in table.iterrows()}
    assert len(printed) == 11
    for station, (z_plus, z_minus, _) in printed.items():
        row = by_station[station]
        assert abs(row[1] - number(z_plus)) <= _half_place(z_plus), station
        assert abs(row[2] - number(z_minus)) <= _half_place(z_minus), station
    # Layer 3, the side bars, keeps its base area and is not in asum.
    assert table[3].to_numpy() == pytest.approx(base[(1, 3)] * cm2)
    assert (table[1] + table[2]).to_numpy() == pytest.approx(total["asum"].to_numpy() * cm2)
    assert layers.attrs["units"]["area"] == "m2"


@needs_sofistik
def test_a_layer_is_scaled_by_the_bars_of_its_own_section(frame_model):
    # The design element has section 2; section 1 has one corner layer of
    # its own. 2.065 cm2 at x = 0.175 is the area WinGRAF shows for layer 1.
    with frame_model.database() as db:
        base = db.section_layers()
        layers = db.reinforcement_layers(1)
    cm2 = 1e4
    two = base[base["section"] == 2].set_index("layer")
    assert list(two["bars"]) == [3, 3, 4]
    assert (two["area"] * cm2).round(2).tolist() == [9.42, 2.37, 3.16]
    assert set(layers["section"]) == {2}
    first = layers[(layers["layer"] == 1) & (abs(layers["x"] - 0.175) < 1e-3)]
    assert first["area"].iloc[0] * cm2 == pytest.approx(2.065, abs=0.001)


# -- examples/beam_results.py, against the closed form ------------------------


@pytest.fixture(scope="module")
def two_spans(tmp_path_factory):
    import beam_results

    beam = beam_results.assemble()
    dat = tmp_path_factory.mktemp("cdb_two_spans") / "beam.dat"
    beam.model.deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok and not result.warnings, result.summary()
    return beam, result


@needs_sofistik
def test_two_equal_spans_carry_their_weight_as_the_textbook_says(two_spans):
    # A uniform load w on two equal spans L: end reactions 3/8 wL, middle
    # 10/8 wL, middle moment -wL^2/8. ASE includes shear deformation, so
    # the moment is compared to 1 %, the reactions to 0.5 %.
    beam, result = two_spans
    span = beam_results_span()
    with result.database() as db:
        pz = [db.reactions(beam.dead, at=s)["pz"].iloc[0] for s in beam.supports]
        w = sum(pz) / (2 * span)
        moments = db.beam_forces(beam.dead, at=beam.spans[0])["my"]
    assert pz[0] == pytest.approx(3 / 8 * w * span, rel=0.005)
    assert pz[1] == pytest.approx(10 / 8 * w * span, rel=0.005)
    assert pz[2] == pytest.approx(pz[0], rel=1e-4)
    assert moments.min() == pytest.approx(-w * span**2 / 8, rel=0.01)


@needs_sofistik
def test_one_loaded_span_lifts_the_far_support(two_spans):
    # w on the first span only: 7/16, 10/16 and -1/16 of wL.
    beam, result = two_spans
    span, w = beam_results_span(), 20.0
    with result.database() as db:
        pz = [db.reactions(beam.traffic, at=s)["pz"].iloc[0] for s in beam.supports]
    expected = [7 / 16 * w * span, 10 / 16 * w * span, -1 / 16 * w * span]
    assert pz == pytest.approx(expected, abs=0.01 * w * span)


def beam_results_span() -> float:
    import beam_results

    return beam_results.SUPPORTS[1] - beam_results.SUPPORTS[0]


@needs_sofistik
def test_a_second_database_is_refused_while_one_is_open(beam, tbeam):
    # sof_cdb_kexist asks the database opened last, whatever the index.
    with beam.database():
        with pytest.raises(CdbError, match="still open"):
            tbeam.database()
    with tbeam.database() as db:
        assert len(db.quad_forces(1)) > 900


@needs_sofistik
def test_a_record_longer_than_the_class_read_into_is_read_again_whole(beam):
    # Key 126/1 holds one 136-byte CDSLN_RF0 and many 188-byte CDSLN_RFC.
    # Reading it with the smaller class meets TOO_LONG on every RFC record,
    # rereads it at its own length, and passes it over by its selector.
    with beam.database() as db:
        R = db._interface.records
        assert ctypes.sizeof(R.CDSLN_RF0) < ctypes.sizeof(R.CDSLN_RFC)
        heads = db.records("CDSLN_RF0", 1)
        sections = db.records("CDSLN_RFC", 1)
    assert len(heads) == 1 and heads[0]["nr"] == 0
    assert len(sections) == 45


# -- BEMESS sentinel and packed section-bar layer decoding --------------------


def test_unset_bemess_sentinel_is_returned_as_nan():
    assert math.isnan(_finite(-99999.0))
    assert _finite(0.0) == 0.0
    assert _finite(5.57e-4) == 5.57e-4


def test_section_layers_decodes_packed_ir_and_checks_unexpanded_records():
    class _FakeDb(Database):
        def __init__(self, by_record: dict[str, list[dict[str, float | int]]]):
            self._by_record = by_record

        def keys(self, kwh: int) -> list[int]:
            return [1] if kwh == 9 else []

        def records(self, name: str, kwl: int = 0) -> list[dict]:
            return self._by_record.get(name, [])

    # Expanded LineBars inside a non-effective zone store ir = 21 (2 * 10 + 1),
    # and AQUA writes a trailing terminator record (ir = -1) in CSECT_LRP.
    expanded = _FakeDb({
        "CSECT_PRF": [{"ir": 21, "as": 2e-4}, {"ir": 21, "as": 2e-4}],
        "CSECT_LRP": [{"ir": 21}, {"ir": -1}],
    })
    assert expanded._layer_areas(counts=True) == {1: {1: (2, pytest.approx(4e-4))}}

    # An active descriptor record whose layer has no bars in CSECT_PRF raises.
    unexpanded = _FakeDb({
        "CSECT_PRF": [{"ir": 1, "as": 2e-4}],
        "CSECT_LRF": [{"ir": 2}, {"ir": -1}],
    })
    with pytest.raises(CdbError, match=r"CSECT_LRF \(layer 2\)"):
        unexpanded._layer_areas()


# -- biaxial :F and layer 3 in BEAM -------------------------------------------


@pytest.fixture(scope="module")
def continuous_beam_biaxial(tmp_path_factory):
    """continuous_beam.py modified with RTYP 'ASYM:F', CTRL AXIA BIAX, and PY."""
    import continuous_beam

    out: list[str] = []
    srec = axia = lc2 = 0
    for line in continuous_beam.build().deck().lines():
        if line.strip().startswith("SREC "):
            line = line + " RTYP 'ASYM:F'"
            srec += 1
        elif line.strip().startswith("CTRL AXIA"):
            line = "CTRL AXIA BIAX"
            axia += 1
        out.append(line)
        if line.strip().startswith("LC 2 "):
            out.append("   LINE SLN NO 1 TYPE PY P1 10.000")
            lc2 += 1
    assert (srec, axia, lc2) == (1, 1, 1)
    dat = tmp_path_factory.mktemp("cdb_biax_f") / "beam.dat"
    dat.write_text("\r\n".join(out) + "\r\n", encoding="ascii", newline="")
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


@needs_sofistik
def test_biaxial_f_leaves_layer_3_out_of_asum(continuous_beam_biaxial):
    # Even under RTYP 'ASYM:F' with CTRL AXIA BIAX and a transverse PY load,
    # BEAM designs only layers 1 (As,z+) and 2 (As,z-): layer 3 drops to its
    # 0.0001 minimum factor under CTRL AMIN NO, and asum == layer 1 + layer 2.
    printed = _summary(continuous_beam_biaxial.echo)
    with continuous_beam_biaxial.database() as db:
        layers = db.reinforcement_layers(1, at=DesignLineRef(1))
        total = db.design_reinforcement(1, at=DesignLineRef(1))
        base = db.section_layers().set_index(["section", "layer"])["area"]
    cm2 = 1e4
    table = layers.pivot_table(index="x", columns="layer", values="area") * cm2
    by_station = {f"{x:.3f}": row for x, row in table.iterrows()}
    assert len(printed) == 11
    for station, (z_plus, z_minus, _) in printed.items():
        row = by_station[station]
        assert abs(row[1] - number(z_plus)) <= _half_place(z_plus), station
        assert abs(row[2] - number(z_minus)) <= _half_place(z_minus), station
    assert table[3].to_numpy() == pytest.approx(0.0001 * base[(1, 3)] * cm2)
    assert (table[1] + table[2]).to_numpy() == pytest.approx(total["asum"].to_numpy() * cm2)


# -- line, circular and peripheral section reinforcement ----------------------


@pytest.fixture(scope="module")
def section_bars(tmp_path_factory):
    """Sections with LineBars + NonEffective, CircleBars and PerimeterBars."""
    from bearskin.model import (
        CircleBars,
        LineBars,
        Model,
        NonEffective,
        PerimeterBars,
        SectionPosition,
        Vertex,
    )
    from bearskin.values import Q

    model = Model(header="Section bar expansion", trace=False)
    model.code("EN", "199x-200x")
    model.system("spatial", gravity="-z")
    model.sofimshc.control(meshing="beams", element_size=1.0)
    concrete = model.concrete(grade=30, kind="C", no=1)
    steel = model.steel(grade="500B", kind="B", no=2)

    s1 = model.polygon_section(
        title="LineBarsAndNonEffective",
        outline=[
            Vertex(-150, -250), Vertex(150, -250),
            Vertex(150, 250), Vertex(-150, 250),
        ],
        non_effective=[
            NonEffective(
                SectionPosition(-150, 150),
                SectionPosition(150, 150),
                width=150,
                ineffective_for=["moment_y"],
            )
        ],
        material=concrete,
        rebar=steel,
        line_bars=[
            LineBars(
                SectionPosition(-110, 210), SectionPosition(110, 210),
                area=Q(2.0, "cm2"), count=3, layer=1, diameter=12,
            ),
            LineBars(
                SectionPosition(-110, -210), SectionPosition(110, -210),
                area=Q(2.0, "cm2"), count=3, layer=2, diameter=12,
            ),
        ],
    )
    model.polygon_section(
        title="CircAndPerim",
        outline=[
            Vertex(-200, -200), Vertex(200, -200),
            Vertex(200, 200), Vertex(-200, 200),
        ],
        material=concrete,
        rebar=steel,
        circle_bars=[
            CircleBars(0, 0, radius=150, count=8, area=Q(1.0, "cm2"), layer=1, diameter=12)
        ],
        perimeter_bars=PerimeterBars(
            cover=40, area=Q(1.0, "cm2"), spacing=200, layer=2, diameter=12
        ),
    )

    p1 = model.point(0, 0, fix=["ux", "uy", "uz", "rx"])
    p2 = model.point(6, 0, fix=["uy", "uz"])
    line = model.line(p1, p2, section=s1)
    design = model.design_line(line, step=1.0)
    g = model.action("G")
    lc = model.load_case(g, "Load")
    lc.line_load(line, "PG", 20)
    model.analyse()
    model.design_load_cases()
    model.design(design)
    model.combination(1001, "fundamental", [(lc, 1.35)], title="ULS")

    dat = tmp_path_factory.mktemp("cdb_section_bars") / "section_bars.dat"
    model.deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


@needs_sofistik
def test_line_circular_and_peripheral_bars_sum_into_section_layers(section_bars):
    printed = _summary(section_bars.echo)
    with section_bars.database() as db:
        # NonEffective packs flag 2 into IR // 10, so layer 1 bars inside it
        # are stored with IR = 21 rather than 1.
        prf_irs = {r["ir"] for r in db.records("CSECT_PRF", 1)}
        assert 21 in prf_irs
        base = db.section_layers().set_index(["section", "layer"])
        lay_sums = {
            (section, r["inr"]): r["asum"]
            for section in (1, 2)
            for r in db.records("CSECT_LAY", section)
            if r["inr"] in (1, 2)
        }
        layers = db.reinforcement_layers(1, at=DesignLineRef(1))

    assert (1, 1) in base.index and (1, 2) in base.index
    assert (2, 1) in base.index and (2, 2) in base.index
    assert base.loc[(1, 1), "bars"] == 3
    assert base.loc[(2, 1), "bars"] == 8
    for key, asum in lay_sums.items():
        assert base.loc[key, "area"] == pytest.approx(asum)

    cm2 = 1e4
    table = layers.pivot_table(index="x", columns="layer", values="area") * cm2
    by_station = {f"{x:.3f}": row for x, row in table.iterrows()}
    assert len(printed) > 0
    for station, (z_plus, z_minus, _) in printed.items():
        row = by_station[station]
        assert abs(row[1] - number(z_plus)) <= _half_place(z_plus), station
        assert abs(row[2] - number(z_minus)) <= _half_place(z_minus), station


# -- BEMESS quad reinforcement (260/DC) ---------------------------------------


@pytest.fixture(scope="module")
def slab_bemess(tmp_path_factory):
    """Two-way fixed/free slab designed by BEMESS for ULS and SLS crack width."""
    from bearskin.model import Model, ShellCover, ShellLayer

    model = Model(header="2-way slab BEMESS", trace=False)
    model.code("EN", "199x-200x")
    model.system("girder_grid", group_divisor=1000, gravity="+z")
    model.sofimshc.control(meshing="beams_and_shells", element_size=2.0)
    concrete = model.concrete(grade=30, kind="C", no=1)
    model.steel(grade="500B", kind="B", no=2)
    pts = [model.point(0, 0), model.point(4, 0), model.point(4, 4), model.point(0, 4)]
    edges = [
        model.line(pts[0], pts[1], fix="fixed"),
        model.line(pts[1], pts[2], fix="fixed"),
        model.line(pts[2], pts[3]),
        model.line(pts[3], pts[0]),
    ]
    model.area(thickness=200, material=concrete, boundary=edges, group=0)
    action = model.action("G")
    lc1 = model.load_case(action, "Self", no=1)
    lc1.quad_load(group=0, kind="PZZ", value=120)
    model.analyse()

    model.shell_reinforcement(
        top=ShellCover(main=30, transverse=10),
        bottom=ShellCover(main=30, transverse=10),
        directions=(0, 0),
    )
    model.reinforcement_zone(
        top=[ShellLayer(diameter=12, crack_width=0.25)],
        bottom=[ShellLayer(diameter=14, crack_width=0.25)],
    )
    model.bemess.report(reinforcement="full")
    model.bemess.control(task="ultimate", shear_avoidance_ratio=0.0)
    model.shell_design_load_cases(1, fact=1.35)
    with model.analysis("SLS", module="BEMESS"):
        model.bemess.report(reinforcement="full", serviceability="full")
        model.bemess.control(task="serviceability", maximum_of=1, distribution=2)
        model.shell_crack_check(width="PARA")
        model.shell_design_load_cases(1, fact=1.0)

    dat = tmp_path_factory.mktemp("cdb_slab_bemess") / "slab_bemess.dat"
    model.deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


def _bemess_reinforcement(erg) -> dict[int, tuple[str, ...]]:
    """Parse BEMESS's element reinforcement table: quad -> (asu, asu2, asl, asl2, ass).

    BEMESS leaves zero columns blank, so each column is sliced by its header
    offset (right-aligned under ``asu``, ``asu2``, ``asl``, ``asl2``, ``ass``).
    """
    found: dict[int, tuple[str, ...]] = {}
    inside = False
    slices: list[tuple[int, int]] = []
    for line in read(erg).splitlines():
        if "Required Reinforcements acc. to EuroNorm" in line:
            inside = True
            slices = []
        elif inside and "Required Reinforcement  at nodes" in line:
            break
        elif inside and "Element" in line and "asu" in line:
            # Columns are 8 characters wide ending at the header token's right edge.
            ends = [line.index(tok) + len(tok) for tok in ("asu", "asu2", "asl", "asl2", "ass")]
            slices = [(end - 8, end) for end in ends]
        elif inside and slices:
            match = re.match(r"^(?:\s+\d+)?\s+(\d+)\s+\d+\s+\d+\.\d{3}", line)
            if match:
                elem = int(match[1])
                vals = [line[s:e].strip() or "0.00" for s, e in slices]
                found[elem] = tuple(vals)
    return found


@needs_sofistik
def test_quad_design_cases_lists_one_row_per_distribution(slab_bemess):
    with slab_bemess.database() as db:
        cases = db.quad_design_cases().set_index("design_case")
        uls = db.quad_reinforcement(1)
        sls = db.quad_reinforcement(2)
    assert list(cases.index) == [1, 2]
    assert cases.loc[1, "title"] == "ULS design"
    assert "crack width" in cases.loc[2, "title"]
    assert cases.loc[1, "asu"] == pytest.approx(uls["asu"].max())
    assert cases.loc[2, "asu"] == pytest.approx(sls["asu"].max())
    assert cases.loc[1, "ass"] == pytest.approx(uls["ass"].max())


@needs_sofistik
def test_quad_reinforcement_agrees_with_bemess_printout(slab_bemess):
    printed = _bemess_reinforcement(slab_bemess.echo)
    assert len(printed) == 4
    with slab_bemess.database() as db:
        frame = db.quad_reinforcement(1).set_index("quad")
    cm2 = 1e4  # stored in m2/m and m2/m2; printed in cm2/m and cm2/m2
    columns = ["aso", "asoq", "asu", "asuq", "ass"]
    for quad, line in printed.items():
        for stored, printed_val in zip(frame.loc[quad, columns] * cm2, line):
            assert abs(stored - number(printed_val)) <= _half_place(printed_val), (quad, line)


@needs_sofistik
def test_quad_reinforcement_units_nan_and_filtering(slab_bemess):
    with slab_bemess.database() as db:
        uls = db.quad_reinforcement(1)
        sls = db.quad_reinforcement(2)
        at_area = db.quad_reinforcement(1, at=AreaRef(1))
        empty = db.quad_reinforcement(99)
        with pytest.raises(TypeError, match="group offset"):
            db.quad_reinforcement(1, at=QuadRef(1))
        with pytest.raises(TypeError, match="quad result cannot be read at a line"):
            db.quad_reinforcement(1, at=LineRef(1))

    assert uls.attrs["units"]["aso"] == "m2/m"
    assert uls.attrs["units"]["ass"] == "m2/m2"
    assert uls.attrs["units"]["asse"] == "m2"
    assert uls.attrs["units"]["wku"] == "m"
    # Two-layer mesh: third layer slots are NaN, and ULS crack widths are NaN.
    assert uls["asoi"].isna().all()
    assert uls["asui"].isna().all()
    assert uls["wko"].isna().all()
    assert uls["wku"].isna().all()
    # SLS crack width check populates finite crack widths (in metres).
    assert sls.set_index("quad").loc[1, "wko"] == pytest.approx(0.00025, abs=1e-5)
    assert sls.set_index("quad").loc[1, "wku"] > 0.0
    assert len(at_area) == 4
    assert empty.empty


# -- MAXIMA superpositions of beams (102/LC) and quads (210/LC) ---------------


@pytest.fixture(scope="module")
def maxima_elements(tmp_path_factory):
    """Beam + quad model with MAXIMA ETYP BEAM and ETYP QUAD superpositions."""
    from bearskin.model import Model

    model = Model(header="MAXIMA beam and quad superpositions", trace=False)
    model.code("EN", "199x-200x")
    model.system("spatial", group_divisor=1000, gravity="-z")
    model.sofimshc.control(meshing="beams_and_shells", element_size=2.0)
    concrete = model.concrete(grade=30, kind="C", no=1)
    section = model.section(height=400, width=300, material=concrete)

    p1 = model.point(0, 0, fix=["ux", "uy", "uz", "rx"])
    p2 = model.point(4, 0, fix=["uy", "uz"])
    p3 = model.point(4, 4, fix=["uz"])
    p4 = model.point(0, 4, fix=["uz"])
    beam_line = model.line(p1, p2, section=section)
    e2 = model.line(p2, p3)
    e3 = model.line(p3, p4)
    e4 = model.line(p4, p1)
    model.area(thickness=200, material=concrete, boundary=[beam_line, e2, e3, e4])

    ag = model.action("G")
    aq = model.action("Q")
    lc1 = model.load_case(ag, "Self", no=1)
    lc1.line_load(beam_line, "PG", 10)
    lc2 = model.load_case(aq, "Live", no=2)
    lc2.line_load(beam_line, "PZZ", -8)
    model.analyse()

    model.echo("MAXIMA", Kw("BEAM"), Kw("FULL"))
    model.echo("MAXIMA", Kw("QUAD"), Kw("FULL"))
    env = model.superposition(101, rule="fundamental", base_case=2100, cases=[lc1, lc2])
    env.include(element="beam", forces=["My", "Vz"])
    env.include(element="quad", forces=["Mxx", "Vx"])

    dat = tmp_path_factory.mktemp("cdb_maxima_elements") / "maxima_elements.dat"
    model.deck().write(dat)
    result = run(dat, echo=False, timeout=600)
    assert result.ok, result.summary()
    return result


def _maxima_beam_rows(erg, case: int) -> list[tuple[int, tuple[str, ...]]]:
    """MAXIMA's ``Forces in Beam Elements`` table for one case: (beam, (x, N..Mz))."""
    found: list[tuple[int, tuple[str, ...]]] = []
    inside = False
    beam_no = 0
    for line in read(erg).splitlines():
        if "Forces in Beam Elements" in line:
            inside = True
        elif inside and "Forces in Quadrilateral Elements" in line:
            break
        elif inside:
            if m := re.match(r"^\s+\d+\s+(\d+)\s+\d+\.\d{3}\s+", line):
                beam_no = int(m[1])
            values = NUMBER.findall(line)
            # Only the first row at each (beam, x) prints x (7 numbers);
            # continuation rows at the same x omit it (6 numbers).
            lc_match = re.match(
                r"^\s*(?:\d+\s+\d+\s+)?(?:\d+\.\d{3}\s+)?(\d+)\s+[A-Z]", line
            )
            if len(values) == 7 and lc_match and int(lc_match[1]) == case:
                found.append((beam_no, tuple(values)))
    return found


def _maxima_quad_rows(erg, case: int) -> dict[int, tuple[str, ...]]:
    """MAXIMA's ``Forces in Quadrilateral Elements`` table for one case."""
    found: dict[int, tuple[str, ...]] = {}
    inside = False
    quad_no = 0
    for line in read(erg).splitlines():
        if "Forces in Quadrilateral Elements" in line:
            inside = True
        elif inside and line.strip().startswith("MAXIMA -"):
            inside = False
        elif inside:
            if m := re.match(r"^\s+\d+\s+(\d+)\s+\d+\s+", line):
                quad_no = int(m[1])
            values = NUMBER.findall(line)
            lc_match = re.match(r"^\s*(?:\d+\s+\d+)?\s+(\d+)\s+[A-Z]", line)
            if len(values) == 8 and lc_match and int(lc_match[1]) == case:
                found[quad_no] = tuple(values)
    return found


@needs_sofistik
def test_maxima_beam_superposition_agrees_with_printout(maxima_elements):
    with maxima_elements.database() as db:
        cases = db.load_cases()
        sup_cases = set(cases[cases["kind"] == "superposition"]["case"])
        assert {2125, 2126, 2129, 2130} <= sup_cases
        frame = db.beam_forces(2129, at=LineRef(1))
    assert len(frame) == 4
    # Every (beam, x) opens with 2129 and prints all 7 numbers (x, N..Mz).
    printed = _maxima_beam_rows(maxima_elements.echo, 2129)
    assert len(printed) == len(frame) == 4
    columns = ["x", "n", "vy", "vz", "mt", "my", "mz"]
    for beam_no, line in printed:
        sub = frame[(frame["beam"] == beam_no) & (abs(frame["x"] - number(line[0])) < 1e-4)]
        assert len(sub) == 1
        for stored, text_val in zip(sub[columns].iloc[0], line):
            assert abs(stored - number(text_val)) <= _half_place(text_val), (beam_no, line)


@needs_sofistik
def test_maxima_quad_superposition_agrees_with_printout(maxima_elements):
    with maxima_elements.database() as db:
        cases = db.load_cases()
        sup_cases = set(cases[cases["kind"] == "superposition"]["case"])
        assert {2101, 2102, 2107, 2108} <= sup_cases
        frame = db.quad_forces(2101, at=AreaRef(1)).set_index("quad")
    printed = _maxima_quad_rows(maxima_elements.echo, 2101)
    assert len(printed) == len(frame) == 4
    columns = ["mxx", "myy", "mxy", "vx", "vy", "nx", "ny", "nxy"]
    for quad, line in printed.items():
        for stored, text_val in zip(frame.loc[quad, columns], line):
            assert abs(stored - number(text_val)) <= _half_place(text_val), (quad, line)
