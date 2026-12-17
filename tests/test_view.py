"""The geometry viewer: what it reads out of a deck, and the page it writes."""

from __future__ import annotations

import http.client
import json
import math
import os
import py_compile
import re
import threading
import time
from pathlib import Path
from typing import Callable

import pytest

from bearskin.model import Model
from bearskin.run import SofistikNotFound
from bearskin import view
from bearskin.emit import Block, Deck
from bearskin.values import Q, Var
from bearskin.view import (
    MOST_ARROWS, Live, Worker, load, main, page, rebuild, scene, server, snapshot,
    watched,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


@pytest.fixture(scope="module")
def tbeam() -> dict:
    return scene(load(EXAMPLES / "quad_tbeam.py"))


def test_points_lines_and_areas_come_out_with_their_numbers(tbeam):
    assert [p["no"] for p in tbeam["points"]] == [1, 2, 3, 4, 11, 12, 13, 14]
    assert {(line["no"], line["a"], line["b"]) for line in tbeam["lines"]} >= {
        (1, 1, 2), (14, 14, 11)}
    assert [area["loops"] for area in tbeam["areas"]] == [[[1, 2, 3, 4]], [[11, 12, 13, 14]]]


def test_a_support_is_the_fix_literal_of_its_point(tbeam):
    fixed = {p["no"]: p["fix"] for p in tbeam["points"] if p["fix"]}
    assert fixed == {11: "PP", 12: "PYPZMX"}


def test_gravity_is_read_from_syst(tbeam):
    assert tbeam["gravity"] == [0, 0, 1]  # GDIR POSZ


def test_a_deck_with_no_gdir_has_gravity_along_plus_z():
    model = Model(trace=False)
    model.system("spatial")
    model.point(x=0)
    assert scene(model.deck())["gravity"] == [0, 0, 1]


def test_an_element_model_gives_nodes_beams_springs_and_the_group_mode():
    document = scene(load(EXAMPLES / "creep_two_span.py"))
    assert len(document["nodes"]) == 13
    assert len(document["beams"]) == 12
    assert {beam["group"] for beam in document["beams"]} == {1}
    assert document["groups"] == {"1": "Superstructure"}
    assert [spring["a"] for spring in document["springs"]] == [1, 7, 13]


def test_a_package_example_loads_through_its_main():
    document = scene(load(EXAMPLES / "integral_bridge"))
    assert len(document["areas"]) == 8
    assert sum(area["bedded"] for area in document["areas"]) == 4
    bedded = [area for area in document["areas"] if area["bedded"]]
    assert {area["bedding"]["CA"] for area in bedded} == {"90000.0"}
    assert {link["kind"] for link in document["links"]} == {"SLNS", "SPTP"}
    assert document["skipped"] == {} and document["symbolic"] == 0


def test_each_object_names_the_python_line_that_declared_it():
    model = Model()  # trace on
    model.point(x=0)
    [point] = scene(model.deck())["points"]
    assert re.fullmatch(r"test_each_object_\w+ in test_view\.py:\d+", point["source"])


def test_a_coordinate_with_a_unit_is_converted_to_metres():
    model = Model(trace=False)
    model.point(x=Q(2000, "mm"), y=Q(0, "m"))
    [point] = scene(model.deck())["points"]
    assert (point["x"], point["y"]) == (2.0, 0.0)


def test_what_is_not_drawn_is_counted():
    model = Model(trace=False)
    model.point(x=0)
    model.point(x=Var("L"))
    model.raw("SOFIMSHC", "SPT 9 X 1 Y 0 Z 0")
    document = scene(model.deck())
    assert len(document["points"]) == 1
    assert document["symbolic"] == 1
    assert document["skipped"] == {"raw text": 1}


def test_the_page_carries_the_scene_and_cannot_be_closed_by_it():
    document = {"title": "</script><b>", "points": [], "groups": {"1": "</script>"}}
    html = page(document)
    assert "<title>&lt;/script&gt;&lt;b&gt; geometry</title>" in html
    payload = re.search(
        r'<script type="application/json" id="scene">(.*?)</script>', html, re.S
    )
    assert payload is not None
    assert json.loads(payload.group(1)) == document


def test_once_writes_one_page(tmp_path, capsys):
    out = tmp_path / "tbeam.html"
    assert main([str(EXAMPLES / "quad_tbeam.py"), "--once", str(out)]) == 0
    assert "8 points, 8 lines, 2 areas" in capsys.readouterr().out
    assert '"areas":[{"no":1' in out.read_text(encoding="utf-8")


# -- loads ----------------------------------------------------------------


def _case(document: dict, title: str) -> dict:
    return next(case for case in document["cases"] if case["title"] == title)


def test_a_line_load_runs_between_its_stations_along_the_line():
    document = scene(load(EXAMPLES / "continuous_beam.py"))
    first = document["cases"][0]["loads"][0]
    assert (first["record"], first["type"], first["target"]) == ("LINE", "PG", "line 1")
    assert first["direction"] == [0, 0, 1]  # no GDIR: gravity along +z
    assert [arrow[0] for arrow in first["arrows"]] == [0.0, 1.25, 2.5, 3.75, 5.0]
    assert {arrow[3] for arrow in first["arrows"]} == {70.0}


def test_an_expression_of_numbers_is_worked_out():
    document = scene(load(EXAMPLES / "wommelsdorf_tbeam.py"))
    point = next(
        load for case in document["cases"] for load in case["loads"] if load["record"] == "POIN"
    )
    assert point["value"] == "114.8/1.35"
    assert point["arrows"] == [[5.2, 0.0, 0.0, round(114.8 / 1.35, 6)]]


def test_a_free_line_load_runs_between_the_points_it_names():
    document = scene(load(EXAMPLES / "plate_buckling.py"))
    first = document["cases"][0]["loads"][0]
    assert first["direction"] == [1, 0, 0]
    ends = [arrow[:3] for arrow in first["arrows"]][::4]
    assert ends == [[0.0, 0.0, 0.0], [0.0, 0.0, 1.8]]  # the two GPT points


@pytest.fixture(scope="module")
def bridge() -> dict:
    return scene(load(EXAMPLES / "integral_bridge"))


def test_an_earth_pressure_grows_with_depth(bridge):
    wall = next(
        load for load in _case(bridge, "Earth pressure, abutment 1")["loads"]
        if load["type"] == "PXX"
    )
    by_height = sorted(wall["arrows"], key=lambda arrow: arrow[2])
    assert by_height[0][3] > by_height[-1][3] >= 0


def test_a_temperature_has_no_direction_to_draw(bridge):
    loads = _case(bridge, "Deck top warmer")["loads"]
    assert loads and all(load["direction"] is None for load in loads)
    assert all(load["arrows"] for load in loads)


def test_a_load_value_python_cannot_know_is_counted():
    model = Model(trace=False)
    span = model.line(model.point(x=0), model.point(x=5))
    model.action("G")
    model.load_case("G", "dead").line_load(span, "PG", Var("g"))
    document = scene(model.deck())
    assert document["cases"][0]["loads"] == []
    assert document["symbolic"] == 1


def test_a_load_on_a_named_group_is_counted_and_an_edge_list_is_drawn():
    document = scene(load(EXAMPLES / "secondary_groups.py"))
    assert document["skipped"]["LINE on BGRP"] == 1
    assert document["skipped"]["AREA on QGRP"] == 2
    # SARB OUT NA 1,2,5,4 NE 2,5,4,1: all four edges in one record.
    assert document["areas"][0]["loops"] == [[1, 2, 5, 4]]
    assert document["symbolic"] == 0


# -- elements and springs -----------------------------------------------------


def test_a_quad_carries_its_nodes_its_group_and_the_bedding_of_its_material():
    document = scene(load(EXAMPLES / "bedded_footing.py"))
    assert len(document["quads"]) == 48
    [first] = [quad for quad in document["quads"] if quad["no"] == 1]
    assert first["nodes"] == [1, 2, 9, 8]
    assert first["thickness"] == "500[mm]"
    # AQUA registers BMAT by name only: its number arrives unnamed.
    assert first["bedding"] == {"C": "50000", "CT": "20000", "CRAC": "0"}
    assert {quad["group"] for quad in document["quads"]} == {1, 2}
    assert "QUAD" not in document["skipped"]


def test_a_brick_carries_its_eight_nodes_and_its_node_loads_are_drawn():
    document = scene(load(EXAMPLES / "brick_compression.py"))
    assert len(document["bricks"]) == 500
    assert all(len(brick["nodes"]) == 8 for brick in document["bricks"])
    assert {brick["group"] for brick in document["bricks"]} == {1}
    [load_] = [l for c in document["cases"] for l in c["loads"] if l["record"] == "NODE"]
    assert load_["direction"] == [1, 0, 0] and len(load_["arrows"]) == 12
    assert document["skipped"] == {} and document["symbolic"] == 0


def test_a_load_on_a_group_of_solids_is_drawn_with_a_bounded_number_of_arrows():
    document = scene(load(EXAMPLES / "volume_beam.py"))
    [load_] = [l for c in document["cases"] for l in c["loads"] if l["record"] == "BRIC"]
    assert 0 < len(load_["arrows"]) <= MOST_ARROWS
    assert "BRIC" not in document["skipped"]


def test_without_a_grp_mode_an_element_number_over_gdiv_is_its_group():
    model = Model(trace=False)
    model.system(group_divisor=1000)
    nodes = [model.node(x, y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 1)]]
    model.quad(nodes, no=3004)
    with model.element_group(5):
        model.quad(nodes, no=6)
    assert [quad["group"] for quad in scene(model.deck())["quads"]] == [3, 5]


def test_an_element_selection_is_neither_drawn_nor_counted():
    model = Model(trace=False)
    model.system()
    nodes = [model.node(x, y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 1)]]
    model.quad(nodes, no=1)
    model.secondary_group("SLAB", quads=[1], quads_in_group=[0])
    document = scene(model.deck())
    assert len(document["quads"]) == 1
    assert document["skipped"] == {} and document["symbolic"] == 0


def test_one_selected_element_is_a_selection_too():
    model = Model(trace=False)
    model.system()
    nodes = [model.node(x, y) for x, y in [(0, 0), (1, 0), (1, 1), (0, 1)]]
    model.quad(nodes, no=1)
    model.secondary_group("SLAB", quads=1)
    document = scene(model.deck())
    assert len(document["quads"]) == 1
    assert document["skipped"] == {} and document["symbolic"] == 0


def test_a_spring_carries_its_axis_and_its_constants():
    document = scene(load(EXAMPLES / "creep_two_span.py"))
    spring = document["springs"][0]
    assert spring["direction"] == [0, 0, 1]
    assert (spring["axial"], spring["transverse"], spring["rotational"]) == (1e6, 1, None)
    assert spring["written"] == {"CP": "1000000.0", "CT": "1"}


def test_a_spring_with_a_symbolic_constant_is_drawn_without_its_value():
    model = Model(trace=False)
    model.system()
    model.spring(model.node(0), direction=(0, 0, 1), stiffness=Var("k"))
    document = scene(model.deck())
    [spring] = document["springs"]
    assert spring["axial"] is None and spring["written"] == {"CP": "#k"}
    assert document["symbolic"] == 0


# -- the live page ----------------------------------------------------------

#: A model script for the live viewer tests. It writes its one point with
#: layer 1, not `Model.point`, because the rebuild runs in a fresh process:
#: on a machine with no SOFiSTiK, layer 2 would fail there, where conftest's
#: skip cannot see it. What these tests check is the watch loop, not layer 3.
SCRIPT = """\
from bearskin.emit import Deck


def build():
    deck = Deck(trace=False)
    deck.block("SOFIMSHC").record("SPT", [(None, 1), ("X", {x})])
    return deck
"""


def _script(folder: Path, x: str = "0") -> Path:
    path = folder / "model.py"
    path.write_text(SCRIPT.format(x=x), encoding="utf-8")
    return path


def test_a_snapshot_changes_when_a_file_is_saved_added_or_removed(tmp_path):
    script = _script(tmp_path)
    first = snapshot([tmp_path])
    assert set(first) == {script}
    (tmp_path / "loads.py").write_text("", encoding="utf-8")
    second = snapshot([tmp_path])
    assert second != first
    os.utime(script, ns=(0, second[script] + 1_000_000))
    third = snapshot([tmp_path])
    assert third != second
    (tmp_path / "loads.py").unlink()
    assert snapshot([tmp_path]).keys() == first.keys()


def test_the_script_folder_and_bearskin_are_watched(tmp_path):
    roots = watched(_script(tmp_path))
    assert roots[0] == tmp_path.resolve()
    assert (roots[1] / "view.py").is_file()


def test_a_rebuild_runs_in_a_fresh_process(tmp_path):
    document, error = rebuild(_script(tmp_path, "2.5"))
    assert error == ""
    assert document is not None and document["points"][0]["x"] == 2.5


def test_a_warm_worker_sees_a_change_to_the_script_folder(tmp_path):
    """It imports bearskin before the save, and nothing of the model's."""
    script = tmp_path / "model.py"
    script.write_text(SCRIPT.format(x="parts.X").replace(
        "from bearskin", "import parts\nfrom bearskin", 1
    ), encoding="utf-8")
    (tmp_path / "parts.py").write_text("X = 1\n", encoding="utf-8")
    worker = Worker()
    try:
        time.sleep(0.5)  # let it import what it imports before a save
        (tmp_path / "parts.py").write_text("X = 4\n", encoding="utf-8")
        assert worker.fresh
        document, error = worker.build(script)
    finally:
        worker.close()
    assert error == ""
    assert document is not None and document["points"][0]["x"] == 4.0


def test_a_build_ignores_bytecode_a_quick_save_left_behind(tmp_path):
    """A .pyc matches its source by size and whole-second mtime only."""
    script = tmp_path / "model.py"
    script.write_text(SCRIPT.format(x="parts.X").replace(
        "from bearskin", "import parts\nfrom bearskin", 1
    ), encoding="utf-8")
    parts = tmp_path / "parts.py"
    parts.write_text("X = 1\n", encoding="utf-8")
    py_compile.compile(str(parts), doraise=True)
    stamp = parts.stat().st_mtime_ns
    parts.write_text("X = 4\n", encoding="utf-8")  # same size, same second
    os.utime(parts, ns=(stamp, stamp))
    document, error = rebuild(script)
    assert error == ""
    assert document is not None and document["points"][0]["x"] == 4.0


def test_a_change_to_bearskin_makes_a_worker_stale(tmp_path, monkeypatch):
    monkeypatch.setattr(view, "BEARSKIN", tmp_path)
    (tmp_path / "model.py").write_text("", encoding="utf-8")
    worker = Worker()
    try:
        assert worker.fresh
        (tmp_path / "layer3.py").write_text("", encoding="utf-8")
        assert not worker.fresh
    finally:
        worker.close()
    assert worker.process.returncode is not None


def test_a_rebuild_that_fails_returns_the_traceback(tmp_path):
    script = _script(tmp_path, "undefined_name")
    document, error = rebuild(script)
    assert document is None
    assert "NameError" in error and "undefined_name" in error
    # The traceback starts at the script, not at the loader that ran it.
    assert "model.py" in error and "runpy" not in error and "view.py" not in error


def test_a_failed_build_keeps_the_last_scene(tmp_path):
    script = _script(tmp_path, "1")
    live = Live(script, title="model")
    live.update()
    assert live.events((-1, -1)).startswith("event: scene\n")
    _script(tmp_path, "oops")
    live.update()
    assert live.version == 2
    assert live.document["points"][0]["x"] == 1.0
    assert live.events((-1, -1)).startswith("event: problem\n")
    assert "oops" in json.loads(live.events((-1, -1)).split("data: ", 1)[1])["error"]


def test_the_page_is_live_only_when_served():
    assert 'data-live="false"' in page({"title": "x"})
    assert 'data-live="true"' in page({"title": "x"}, live=True)


def _next_event(response) -> tuple[str, str]:
    name = data = ""
    while True:
        line = response.readline().decode("utf-8").rstrip("\r\n")
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            data = line[6:]
        elif not line and name:
            return name, data


def test_the_server_sends_the_page_and_then_each_rebuild(tmp_path):
    script = _script(tmp_path, "1")
    live = Live(script, title="model")
    live.update()
    httpd = server(live)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    stop = threading.Event()
    threading.Thread(target=live.watch, args=(stop,), daemon=True).start()
    host, port = httpd.server_address[:2]
    try:
        connection = http.client.HTTPConnection(str(host), port, timeout=30)
        connection.request("GET", "/")
        html = connection.getresponse().read().decode("utf-8")
        assert 'data-live="true"' in html and '"x":1.0' in html

        stream = http.client.HTTPConnection(str(host), port, timeout=30)
        stream.request("GET", "/events")
        response = stream.getresponse()
        assert response.getheader("Content-Type") == "text/event-stream"
        name, data = _next_event(response)
        assert name == "scene" and json.loads(data)["points"][0]["x"] == 1.0

        # A save is picked up by the watch loop, not by a call from here.
        time.sleep(0.5)  # let the watch loop take its first snapshot
        _script(tmp_path, "3")
        name, data = _next_event(response)
        assert name == "scene" and json.loads(data)["points"][0]["x"] == 3.0

        _script(tmp_path, "nope")
        name, data = _next_event(response)
        assert name == "problem" and "nope" in json.loads(data)["error"]
        stream.close()
    finally:
        stop.set()
        httpd.shutdown()
        httpd.server_close()


# -- running each deck --------------------------------------------------------


class _Result:
    ok = True
    errors: list[str] = []
    warnings = ["w"]
    messages = ["model.dat: warning 1: w"]


class _Running:
    """Stands in for bearskin.run.Running: ends when released or cancelled."""

    def __init__(self, dat: Path) -> None:
        self.dat = dat
        self.cancelled = False
        self.released = threading.Event()

    def cancel(self) -> None:
        self.cancelled = True
        self.released.set()

    def wait(self) -> _Result:
        self.released.wait(30)
        return _Result()


def _runner(started: list) -> Callable[..., _Running]:
    def start(dat: Path, *, echo: bool, script: Path) -> _Running:
        assert echo is False and script.name == "model.py"
        started.append(_Running(dat))
        return started[-1]

    return start


def _until(live: Live, state: str) -> dict:
    with live.changed:
        assert live.changed.wait_for(
            lambda: live.verdict is not None and live.verdict["state"] == state, 30
        )
        assert live.verdict is not None
        return dict(live.verdict)


def test_each_deck_that_builds_is_written_and_run(tmp_path):
    started: list = []
    out = tmp_path / "out" / "model.dat"
    out.parent.mkdir()
    live = Live(_script(tmp_path), run=out, runner=_runner(started))
    live.update()
    assert started[0].dat == out.resolve()
    assert "+PROG SOFIMSHC" in out.read_text(encoding="ascii")
    assert _until(live, "running") == {"state": "running", "deck": "model.dat"}

    started[0].released.set()
    verdict = _until(live, "done")
    assert verdict["ok"] and (verdict["errors"], verdict["warnings"]) == (0, 1)
    assert verdict["messages"] == ["model.dat: warning 1: w"]
    # A run that ends sends its verdict and does not send the scene again.
    assert "event: run\n" in live.events((live.version, -1))
    assert "event: scene" not in live.events((live.version, -1))


def test_the_next_save_cancels_a_run_still_going(tmp_path):
    started: list = []
    live = Live(_script(tmp_path, "1"), run=tmp_path / "out.dat", runner=_runner(started))
    live.update()
    _script(tmp_path, "2")
    live.update()
    assert started[0].cancelled and not started[1].cancelled
    assert "X 2" in (tmp_path / "out.dat").read_text(encoding="ascii")
    # The cancelled run says nothing; the verdict is the second run's.
    _until(live, "running")
    started[1].released.set()
    _until(live, "done")


def test_a_failed_build_leaves_the_run_alone(tmp_path):
    started: list = []
    live = Live(_script(tmp_path), run=tmp_path / "out.dat", runner=_runner(started))
    live.update()
    _script(tmp_path, "oops")
    live.update()
    assert len(started) == 1 and not started[0].cancelled
    started[0].released.set()
    _until(live, "done")


def test_no_installation_is_a_verdict_and_not_a_crash(tmp_path):
    def start(dat: Path, *, echo: bool, script: Path) -> None:
        raise SofistikNotFound("no SOFiSTiK installation found")

    live = Live(_script(tmp_path), run=tmp_path / "out.dat", runner=start)
    live.update()
    assert live.verdict == {"state": "unavailable", "note": "no SOFiSTiK installation found"}
    assert live.error == ""


def test_once_and_run_do_not_go_together(tmp_path):
    with pytest.raises(SystemExit):
        main([str(_script(tmp_path)), "--once", "x.html", "--run", "x.dat"])


# -- results of a run made elsewhere ------------------------------------------


def test_the_page_says_when_the_results_are_out_of_date(tmp_path):
    from bearskin import stamp

    script = _script(tmp_path, "1")
    cdb = tmp_path / "out.cdb"
    live = Live(script)
    live.update()
    assert live.verdict is None  # never run, so there is nothing to say
    assert "digest" not in live.document

    stop = threading.Event()
    watcher = threading.Thread(target=live.watch, args=(stop,), daemon=True)
    watcher.start()
    try:
        # A run that ends elsewhere is noticed without a save.
        cdb.write_bytes(b"results")
        stamp.write(stamp.digest(load(script).render()), cdb, script)
        _until(live, "current")
        assert "event: run\n" in live.events((live.version, -1))

        _script(tmp_path, "2")
        _until(live, "stale")
        _script(tmp_path, "nope")
        _until(live, "unknown")
        _script(tmp_path, "1")
        _until(live, "current")

        stamp.stamp_path(cdb).unlink()
        _until(live, "unknown")
    finally:
        stop.set()
        watcher.join(30)


def test_a_folder_model_finds_results_named_after_the_folder(tmp_path):
    folder = tmp_path / "bridge"
    folder.mkdir()
    main_py = folder / "main.py"
    main_py.write_text(_script(tmp_path).read_text(encoding="utf-8"), encoding="utf-8")
    (folder / "bridge.cdb").write_bytes(b"results")  # run in SOFiSTiK: no stamp
    for script in (folder, main_py):
        live = Live(script)
        live.update()
        assert live.verdict is not None and "bridge.cdb" in live.verdict["note"]


def test_results_anywhere_else_are_named(tmp_path):
    live = Live(_script(tmp_path), results=tmp_path / "elsewhere" / "out.dat")
    live.update()
    assert live.verdict is not None and "no out.cdb" in live.verdict["note"]


def test_a_script_with_several_databases_is_current_if_one_matches(tmp_path):
    from bearskin import stamp

    script = _script(tmp_path)
    for name, deck in (("a", stamp.digest(load(script).render())), ("b", "old")):
        cdb = tmp_path / f"{name}.cdb"
        cdb.write_bytes(b"results")
        stamp.write(deck, cdb, script)
    live = Live(script)
    live.update()
    assert live.verdict is not None
    assert live.verdict["state"] == "current" and "a.cdb" in live.verdict["note"]


@pytest.mark.parametrize("other", [["--run", "x.dat"], ["--once", "x.html"], ["--summary"]])
def test_results_go_with_the_live_page_alone(tmp_path, other):
    with pytest.raises(SystemExit):
        main([str(_script(tmp_path)), "--results", "x.dat", *other])


def test_a_point_on_an_axis_is_placed_by_its_station():
    """SOFiMSHC places it; the viewer works the position out the same way."""
    from bearskin.model import Model
    from bearskin.view import scene

    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    axis = model.axis("A1")
    axis.straight(10).arc(10, radius=20)
    a, b = model.point(axis.at(0), no=1), model.point(axis.at(20), no=2)
    model.line(a, b, axis=axis)
    drawn = scene(model.deck())
    end = [p for p in drawn["points"] if p["no"] == 2][0]
    assert end["y"] > 0 and end["x"] < 20
    assert len(drawn["lines"][0]["path"]) > 2
    assert drawn["axes"][0]["name"] == "A1"


def test_a_point_in_a_placement_frame_is_placed_in_it():
    from bearskin.model import Model
    from bearskin.view import scene

    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    axis = model.axis("A1")
    axis.straight(30)
    pier = axis.placement("BB", 25.0)
    with model.coordinates(pier):
        model.point(0, -2.0, 2.5, no=1)
    model.point(1, 0, 0, no=50)
    drawn = {p["no"]: p for p in scene(model.deck())["points"]}
    assert (drawn[1]["x"], drawn[1]["y"], drawn[1]["z"]) == pytest.approx((25, -2, 2.5))
    assert drawn[50]["x"] == 1


def test_an_axis_the_viewer_cannot_work_out_is_counted():
    from bearskin.model import Model
    from bearskin.modules import sofimshc
    from bearskin.view import scene

    model = Model(trace=False)
    axis = model.axis("A1")
    model.add("SOFIMSHC", sofimshc.gaxa(x=10, y=5))     # the tangent-polygon form
    model.point(axis.at(0))
    drawn = scene(model.deck())
    assert drawn["axes"] == [] and drawn["points"] == []
    assert any(key.startswith("axis A1") for key in drawn["skipped"])
    assert drawn["skipped"]["SPT on AX"] == 1


def test_a_varying_section_is_outlined_at_stations_along_its_line():
    import varying_section
    from bearskin.view import scene

    lines = scene(varying_section.build().deck())["lines"]
    outlines = [line["outline"] for line in lines]
    assert all(o["section"] == 10 and o["varies"] for o in outlines)
    first = outlines[0]
    assert first["areas"][0] == pytest.approx(14.973, abs=5e-4)    # AQUA: 1.4973E+01
    assert len(first["outer"][0]) == 11 and len(first["holes"][0]) == 4


def test_a_bare_slope_is_scaled_with_its_value():
    """DV is in the value's unit per metre: 0.1 m/m is 100 mm/m."""
    from bearskin.view import _slope

    assert _slope(0.1, Q(1.75, "m")) == pytest.approx(100.0)
    assert _slope(0.1, 1750) == pytest.approx(0.1)
    assert _slope(None, Q(1.75, "m")) == 0.0


def _on_a_quarter_circle(**vertex) -> tuple[Model, object]:
    from bearskin.model import Vertex

    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    axis = model.axis("A1")
    axis.arc(10 * math.pi / 2, radius=10)
    concrete = model.concrete("C 30/37", grade="30")
    section = model.polygon_section(material=concrete, outline=[
        Vertex(-500, -500, **vertex), Vertex(500, -500), Vertex(500, 500), Vertex(-500, 500),
    ])
    a = model.point(axis.at(0), no=1)
    b = model.point(axis.at(10 * math.pi / 2), no=2)
    return model, model.line(a, b, axis=axis, section=section)


def test_a_rounded_vertex_is_counted_and_not_drawn_sharp():
    model, _ = _on_a_quarter_circle(radius=100)
    drawn = scene(model.deck())
    assert "outline" not in drawn["lines"][0]
    assert any("radius" in key for key in drawn["skipped"])


def test_a_load_on_a_line_along_an_axis_follows_the_curve():
    from bearskin.model import Point

    model, line = _on_a_quarter_circle()
    case = model.load_case(model.action("G"), "dead")
    case.line_load(line, "PG", 1.0)
    case.line_load(line, "PG", 2.0, start=Point(5), end=Point(5))
    drawn = scene(model.deck())
    loads = drawn["cases"][0]["loads"]
    arrows = [arrow for load in loads for arrow in load["arrows"]]
    assert len(arrows) > 2
    for x, y, _, _ in arrows:   # on the circle round (0, +-10), not its chord
        assert math.hypot(x, abs(y) - 10) == pytest.approx(10, abs=1e-3)
    # The curved ribbon samples points all along the circular arc.
    ribbon = loads[0]["ribbons"][0]
    assert len(ribbon["points"]) > 5
    for x, y, _, _ in ribbon["points"]:
        assert math.hypot(x, abs(y) - 10) == pytest.approx(10, abs=1e-3)


def test_area_and_quad_loads_merge_into_patches(tbeam, bridge):
    # AREA REF SAR carries the area's outer loop, corner arrows and one centre label.
    area_load = tbeam["cases"][0]["loads"][0]
    [patch] = area_load["patches"]
    assert len(patch["loops"]) == 1 and len(patch["loops"][0]) == 4
    assert {pt[3] for pt in patch["loops"][0]} == {7.0}
    assert len(patch["arrows"]) >= 4 and len(patch["labels"]) == 1

    # QUAD FROM GRP with a DPZ gradient evaluates the intensity at every corner.
    wall = next(
        load for load in _case(bridge, "Earth pressure, abutment 1")["loads"]
        if load["type"] == "PXX"
    )
    [wall_patch] = wall["patches"]
    by_z = sorted(wall_patch["loops"][0], key=lambda pt: pt[2])
    assert by_z[0][3] > by_z[-1][3] >= 0
    assert len(wall_patch["labels"]) == 4  # varying load: corner labels

    # Free AREA patches (LM1 lanes) carry their own loops.
    traffic = _case(bridge, "LM1 uniform load, span 1")["loads"]
    assert [len(load["patches"][0]["loops"][0]) for load in traffic] == [4, 4]

    # QUAD FROM GRP on 192 coplanar SOFiMSHA quad elements merges into ONE 4-corner patch.
    girder = scene(load(EXAMPLES / "smeared_girder.py"))
    strip = girder["cases"][0]["loads"][0]
    assert len(strip["patches"]) == 1
    assert len(strip["patches"][0]["loops"]) == 1
    assert len(strip["patches"][0]["loops"][0]) == 4
    assert len(strip["patches"][0]["arrows"]) == 6  # 4 corners + 2 mid-span arrows
    assert len(strip["patches"][0]["labels"]) == 1


def test_quad_element_gradient_values_survive_patch_merging():
    model = Model(trace=False)
    model.system()
    # Two adjacent coplanar quads in group 1 under a linear DPX gradient.
    n = [
        model.node(0, 0, 0), model.node(2, 0, 0), model.node(4, 0, 0),
        model.node(0, 2, 0), model.node(2, 2, 0), model.node(4, 2, 0),
    ]
    with model.element_group(1):
        model.quad([n[0], n[1], n[4], n[3]])
        model.quad([n[1], n[2], n[5], n[4]])
    case = model.load_case(model.action("Q"), "grad")
    case.quad_load(kind="global_z", value=10.0, group=1, gradient=(5.0, 0, 0))
    [load_] = scene(model.deck())["cases"][0]["loads"]
    [patch] = load_["patches"]
    # Both quads merge into one 4-corner rectangle with 10 at x=0 and 30 at x=4.
    assert len(patch["loops"][0]) == 4
    by_x = sorted(patch["loops"][0], key=lambda pt: pt[0])
    assert [pt[3] for pt in by_x] == pytest.approx([10.0, 10.0, 30.0, 30.0])


def test_circular_load_continuation_records_join_into_one_polygon():
    document = scene(load(EXAMPLES / "fibre_slab_on_grade.py"))
    assert document["symbolic"] == 0
    [wheel] = document["cases"][0]["loads"]
    [patch] = wheel["patches"]
    assert len(patch["loops"]) == 1
    assert len(patch["loops"][0]) == 18


def test_area_cont_z1_defaults_to_zero_and_explicit_p_values_work():
    from bearskin.emit import Deck

    deck = Deck(trace=False)
    b = deck.block("SOFILOAD")
    b.record("LC", [(None, 1)])
    # Base record at z=2, explicit P on all 3 points.
    b.record("AREA", [
        ("TYPE", "PG"),
        ("P1", 10.0), ("X1", 0.0), ("Y1", 0.0), ("Z1", 2.0),
        ("P2", 20.0), ("X2", 4.0), ("Y2", 0.0),
        ("P3", 30.0), ("X3", 4.0), ("Y3", 4.0),
    ])
    # CONT with no Z1 -> Z1 defaults to 0.0 (sofiload_1.pdf 3.19), Z2 inherits Z1.
    b.record("AREA", [
        ("TYPE", "CONT"),
        ("P1", 40.0), ("X1", 0.0), ("Y1", 4.0),
        ("P2", 50.0), ("X2", 0.0), ("Y2", 2.0),
    ])
    drawn = scene(deck)
    assert drawn["skipped"] == {} and drawn["symbolic"] == 0
    [patch] = drawn["cases"][0]["loads"][0]["patches"]
    loop = patch["loops"][0]
    assert [pt[2] for pt in loop] == [2.0, 2.0, 2.0, 0.0, 0.0]
    assert [pt[3] for pt in loop] == [10.0, 20.0, 30.0, 40.0, 50.0]


def test_area_with_partial_p_values_is_counted_and_not_guessed():
    from bearskin.emit import Deck

    deck = Deck(trace=False)
    b = deck.block("SOFILOAD")
    b.record("LC", [(None, 1)])
    b.record("AREA", [
        ("TYPE", "PG"),
        ("P1", 10.0), ("X1", 0.0), ("Y1", 0.0),
        ("P2", 20.0), ("X2", 4.0), ("Y2", 0.0),
        ("X3", 4.0), ("Y3", 4.0),  # P3 omitted while P2 was given
        ("X4", 0.0), ("Y4", 4.0),
    ])
    drawn = scene(deck)
    assert drawn["cases"][0]["loads"] == []
    assert drawn["skipped"]["AREA with partial P"] == 1


def test_area_cont_resets_across_other_records_and_lc_and_stays_atomic():
    from bearskin.emit import Deck

    deck = Deck(trace=False)
    b = deck.block("SOFILOAD")
    b.record("LC", [(None, 1)])
    b.record("AREA", [
        ("TYPE", "PG"),
        ("P1", 10.0), ("X1", 0.0), ("Y1", 0.0),
        ("X2", 2.0), ("Y2", 0.0),
        ("X3", 2.0), ("Y3", 2.0),
    ])
    # Symbolic CONT mid-record must not partially mutate the base polygon.
    b.record("AREA", [
        ("TYPE", "CONT"),
        ("X1", 0.0), ("Y1", 2.0),
        ("X2", Var("x")), ("Y2", 1.0),
    ])
    # A new LC clears the pending free area; a following CONT is counted.
    b.record("LC", [(None, 2)])
    b.record("AREA", [("TYPE", "CONT"), ("X1", 0.0), ("Y1", 2.0)])
    drawn = scene(deck)
    assert drawn["symbolic"] == 1
    assert drawn["skipped"]["AREA CONT without free AREA"] == 1
    assert len(drawn["cases"][0]["loads"][0]["patches"][0]["loops"][0]) == 3


def test_line_loads_carry_ribbons_and_varying_axial_loads():
    document = scene(load(EXAMPLES / "wommelsdorf_tbeam.py"))
    span_load = document["cases"][0]["loads"][0]
    assert len(span_load["ribbons"]) == 3
    assert all(len(rib["points"]) == 2 for rib in span_load["ribbons"])

    # Free line load between two positions carries a 2-point ribbon.
    plate = scene(load(EXAMPLES / "plate_buckling.py"))
    free_line = plate["cases"][0]["loads"][0]
    assert len(free_line["ribbons"]) == 1
    assert len(free_line["ribbons"][0]["points"]) == 2

    # Varying axial line load keeps both end labels.
    model = Model(trace=False)
    a, b = model.point(0, 0, 0), model.point(10, 0, 0)
    span = model.line(a, b)
    model.load_case(model.action("Q"), "axial").line_load(
        span, "global_x", 10.0, value_end=40.0,
    )
    [rib] = scene(model.deck())["cases"][0]["loads"][0]["ribbons"]
    assert rib["axial"] is True
    assert [lb[3] for lb in rib["labels"]] == [10.0, 40.0]


def test_zero_directional_loads_are_marked_zero_not_other():
    model = Model(trace=False)
    span = model.line(model.point(0), model.point(5))
    model.load_case(model.action("Q"), "zero").line_load(span, "PG", 0.0)
    [load_] = scene(model.deck())["cases"][0]["loads"]
    assert load_["zero"] is True
    assert load_["zero_at"] == [2.5, 0.0, 0.0]


def test_moment_loads_and_node_eccentricity_and_vv_before_lc():
    document = scene(load(EXAMPLES / "continuous_beam.py"))
    moment = next(
        load for load in document["cases"][0]["loads"] if load["type"] == "MYY"
    )
    assert moment["direction"] == [0, 1, 0]
    assert moment["moment"] is True

    model = Model(trace=False)
    model.system()
    n = model.node(1, 2, 3)
    case = model.load_case(model.action("Q"), "nodal")
    case.node_load(n, moment=(0, 10, 0))
    case.node_load(n, force=(5, 0, 0), moment=(0, 0, 20))
    from bearskin.model import Point
    case.node_load(n, force=(0, 0, 10), eccentricity=Point(0.2, 0, 0))
    drawn = scene(model.deck())
    loads = drawn["cases"][0]["loads"]
    assert len(loads) == 4
    assert loads[0]["moment"] is True and loads[0]["direction"] == [0.0, 1.0, 0.0]
    assert loads[1].get("moment") is None and loads[1]["direction"] == [1.0, 0.0, 0.0]
    assert loads[2]["moment"] is True and loads[2]["direction"] == [0.0, 0.0, 1.0]
    assert drawn["skipped"]["NODE eccentricity moment"] == 1

    # VV before any LC counts once, and local MX carries moment=True.
    from bearskin.emit import Deck
    deck = Deck(trace=False)
    b = deck.block("SOFILOAD")
    b.record("NODE", [("NO", 1), ("TYPE", "VV"), ("P1", 1), ("P4", 2)])
    b.record("LC", [(None, 1)])
    b.record("POIN", [("TYPE", "MX"), ("P", 5.0), ("X", 0.0)])
    drawn2 = scene(deck)
    assert drawn2["skipped"]["NODE before any LC"] == 1
    assert drawn2["cases"][0]["loads"][0]["moment"] is True
    assert drawn2["cases"][0]["loads"][0]["direction"] is None


def test_self_weight_factors_and_symbolic_self_weight():
    document = scene(load(EXAMPLES / "beam_results.py"))
    assert document["cases"][0]["dead_load_factor"] == 1.0
    assert "dead_load_factor" not in document["cases"][1]

    from bearskin.emit import Deck
    deck = Deck(trace=False)
    b = deck.block("SOFILOAD")
    b.record("LC", [(None, 1), ("DLZ", 1.0)])
    b.record("LC", [(None, 2), ("FACD", Var("f"))])
    drawn = scene(deck)
    assert drawn["cases"][0]["self_weight"] == [0.0, 0.0, 1.0]
    assert drawn["symbolic"] == 1


def test_incomplete_area_boundary_is_counted_not_distorted():
    from bearskin.emit import Deck

    deck = Deck(trace=False)
    ms = deck.block("SOFIMSHC")
    ms.record("SPT", [(None, 1), ("X", 0), ("Y", 0)])
    ms.record("SPT", [(None, 2), ("X", 4), ("Y", 0)])
    ms.record("SPT", [(None, 3), ("X", 4), ("Y", 4)])
    ms.record("SPT", [(None, 4), ("X", Var("x")), ("Y", 4)])  # symbolic -> missing
    ms.record("SAR", [(None, 1)])
    ms.record("SARB", [("NA", [1, 2, 3, 4]), ("NE", [2, 3, 4, 1])])
    sl = deck.block("SOFILOAD")
    sl.record("LC", [(None, 1)])
    sl.record("AREA", [("REF", "SAR"), ("NO", 1), ("TYPE", "PG"), ("P1", 5.0)])
    drawn = scene(deck)
    assert drawn["skipped"]["area load on incomplete boundary"] == 1
    assert "patches" not in drawn["cases"][0]["loads"][0]


# -- construction stages -------------------------------------------------------


def _staged(*groups: int) -> Model:
    """A model with one beam in each group and nothing else."""
    model = Model(trace=False)
    model.system("spatial")
    concrete = model.concrete(grade="C30/37")
    section = model.section(height=500, width=500, material=concrete)
    for group in groups:
        ends = [model.point(x=x, y=group, z=0) for x in (0, 5)]
        model.line(*ends, section=section, group=group)
    return model


def test_a_stage_lists_the_groups_active_at_it(bridge):
    stages = {stage["no"]: stage for stage in bridge["stages"]}
    assert stages[10]["enters"] == [51, 61]
    assert stages[12]["enters"] == [] and stages[12]["groups"] == [51, 61]
    assert stages[18]["enters"] == [11, 71, 72, 73]
    assert stages[50]["days"] == "36500"
    assert stages[38]["loads"] == [{"case": 101, "factor": 1.0, "new": True}]
    assert stages[40]["loads"][0] == {"case": 101, "factor": 1.0, "new": False}
    assert bridge["never_active"] == []
    # What the page hides with its group knows the group it is in.
    assert {link["group"] for link in bridge["links"]} == {71, 72, 73}
    assert {area["bedding_group"] for area in bridge["areas"]} == {None, 61, 62}


def test_a_group_is_still_active_in_its_last_stage():
    # Measured on SOFiSTiK 2027: with ATIL 20, CSM's deck has the group and
    # the load in stage 20 and not in stage 30.
    model = _staged(1, 2, 3)
    stages = model.construction_stages()
    for no in (10, 20, 30):
        stages.stage(no, "G_1")
    stages.groups(1, first_stage=1)
    stages.groups(2, first_stage=10, until=20)
    case = model.load_case(title="crane", no=100)
    stages.stages[0].activate_loads(case, until=20)
    document = scene(model.deck())
    ten, twenty, thirty = document["stages"]
    assert ten["groups"] == twenty["groups"] == [1, 2]
    assert thirty["groups"] == [1] and thirty["leaves"] == [2]
    assert [len(stage["loads"]) for stage in document["stages"]] == [1, 1, 0]
    # CSM: "Group no. 3 contains elements but is not activated."
    assert document["never_active"] == [3]


def test_the_last_row_of_a_group_replaces_the_ones_before_it():
    # And a row with no stage means the last CS above it, but for the first.
    # Both measured on SOFiSTiK 2027.
    model = _staged(1, 2, 3, 4)
    stages = model.construction_stages()
    for no in (10, 20):
        stages.stage(no, "G_1")
    stages.groups(1, age=7)
    stages.groups(2, age=7)
    stages.groups(3, first_stage=10).groups(3, age=7)
    stages.groups(4, first_stage=20).groups(4, first_stage=10)
    first, last = scene(model.deck())["stages"]
    assert first["groups"] == [1, 4]
    assert last["enters"] == [2, 3]


def test_a_row_for_all_groups_takes_the_place_of_the_rows_above_it():
    model = _staged(1, 2)
    stages = model.construction_stages()
    for no in (10, 20):
        stages.stage(no, "G_1")
    stages.groups(1, first_stage=20)
    stages.groups("ALL", first_stage=10)
    stages.groups(2, first_stage=20)
    first, last = scene(model.deck())["stages"]
    assert first["groups"] == [1] and last["enters"] == [2]


def test_the_digest_lists_the_stages():
    model = _staged(1, 2)
    model.construction_stages().stage(10, "G_1", title="Cast").activate_groups(1)
    text = view.summary(model.deck())
    assert "CS 10 [G_1] 'Cast': 1 group(s) active; enters 1" in text
    assert "Groups no stage activates: 2" in text


def test_a_spring_is_in_the_group_it_was_declared_in():
    document = scene(load(EXAMPLES / "creep_two_span.py"))
    assert {spring["group"] for spring in document["springs"]} == {1}


def test_the_geometry_count_names_springs_quads_and_bricks() -> None:
    from bearskin.view import _counts

    empty: dict = {key: [] for key in (
        "points", "lines", "areas", "nodes", "beams", "springs", "quads", "bricks", "tendons")}
    assert _counts(empty) == "no geometry"
    assert _counts({**empty, "nodes": [{}] * 4, "beams": [{}] * 3}) == "4 nodes, 3 beams"
    assert _counts({**empty, "nodes": [{}] * 8, "springs": [{}] * 2, "quads": [{}] * 5,
                    "bricks": [{}], "tendons": [{}]}) == (
        "8 nodes, 2 springs, 5 quads, 1 bricks, 1 tendons")


def test_the_digest_counts_the_bricks_of_a_solid():
    text = view.summary(load(EXAMPLES / "brick_compression.py"))
    assert "Geometry: 726 nodes, 500 bricks" in text.splitlines()


def test_bedding_no_stage_activates_is_reported():
    model = _staged(1)
    line = model.line(model.point(x=0, y=9, z=0), model.point(x=5, y=9, z=0))
    model.line_support(line, axial=1e5, group=62)
    model.construction_stages().stage(10, "G_1").activate_groups(1)
    document = scene(model.deck())
    assert document["lines"][-1]["bedding_group"] == 62
    assert document["never_active"] == [62]


def test_a_dash_in_a_stage_row_is_a_value_left_out():
    from bearskin.emit import Deck
    from bearskin.values import Kw

    deck = Deck()
    csm = deck.block("CSM")
    csm.record("CS", [(None, 10)])
    csm.record("CS", [(None, 20)])
    csm.record("GRP", [(None, 1), (None, Kw("-")), (None, 10.0)])
    csm.record("LC", [(None, 101), (None, Kw("-")), (None, Kw("-")), (None, 20.0)])
    document = scene(deck)
    assert document["symbolic"] == 0
    first, last = document["stages"]
    assert first["groups"] == [1] and last["leaves"] == [1]
    assert last["loads"] == [{"case": 101, "factor": 1.0, "new": True}]


def test_a_load_case_taken_off_and_put_back_is_new_again():
    model = _staged(1)
    stages = model.construction_stages()
    case = model.load_case(title="crane", no=100)
    for no in (10, 20):
        stage = stages.stage(no, "G_1")
        stage.activate_loads(case, until=no)
    assert [load["new"] for s in scene(model.deck())["stages"] for load in s["loads"]] == [True, True]


# -- tendons --------------------------------------------------------------------


def _prestressed() -> tuple[Model, object, object, object]:
    """Two spans of 10 m in groups 1 and 2, with nothing in them yet."""
    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    section = model.section(height=500, width=500, material=model.concrete(grade="C30/37"))
    a, b, c = [model.point(x) for x in (0, 10, 20)]
    spans = [model.line(a, b, section=section, group=1), model.line(b, c, section=section, group=2)]
    system = model.prestressing_system(
        model.steel(grade="Y1860A"), area=2850, reference_force=3848, minimum_radius=6.5,
        friction=0.21, wobble=0.005, slip=3, duct_diameter=97,
    )
    axis = model.tendon_axis(spans)
    axis.spans([0, 10, 20])
    return model, axis, system, spans


def test_a_duct_runs_through_its_points_beside_its_axis():
    from bearskin.model import DuctPoint

    model, axis, system, _ = _prestressed()
    model.duct(axis, system, [DuctPoint(1.0, y=0.1, z=0.2), DuctPoint(1.5, z=0.4, slope_z=0),
                              DuctPoint(2.0, y=0.1, z=0.2)], stations="spans", title="Web")
    [duct] = scene(model.deck())["ducts"]
    assert duct["path"][0] == [0.0, 0.1, 0.2] and duct["path"][-1] == [10.0, 0.1, 0.2]
    assert [5.0, 0.1, 0.4] in duct["path"]
    assert duct["title"] == "Web"
    assert duct["groups"] == [1]  # it ends where the second span starts


def test_a_tendon_knows_its_ends_its_stages_and_its_part_of_the_duct():
    from bearskin.model import DuctPoint, ForceFactors, JackSteps, ManualStressing, StressLimits

    model, axis, system, _ = _prestressed()
    duct = model.duct(axis, system, [DuctPoint(0, z=0.1), DuctPoint(20, z=0.1)])
    model.tendon(duct, StressLimits("end_then_start"), installed=11, count=4, title="T")
    model.tendon(duct, ForceFactors("start"), installed=12, grouted="unbonded", start=5, end=15)
    model.tendon(duct, ManualStressing(end=JackSteps(1000)), grouted="pretensioned", removed=30)
    document = scene(model.deck())
    first, second, third = document["tendons"]
    assert first["jacks"] == ["end", "start"] and "path" not in first
    assert (first["installed"], first["grouted"], first["removed"]) == (11, 12, None)
    assert (first["count"], first["title"]) == (4, "T")
    assert second["jacks"] == ["start"] and second["grouted"] is None
    assert second["path"][0] == [5.0, 0.0, 0.1] and second["path"][-1] == [15.0, 0.0, 0.1]
    assert third["jacks"] == ["end"]
    assert (third["installed"], third["grouted"], third["removed"]) == (1, 1, 30)
    assert document["skipped"] == {} and document["symbolic"] == 0


def test_a_stage_lists_the_tendons_stressed_and_grouted_at_it():
    from bearskin.model import DuctPoint, StressLimits

    model, axis, system, _ = _prestressed()
    near = model.duct(axis, system, [DuctPoint(0, z=0.1), DuctPoint(10, z=0.1)])
    whole = model.duct(axis, system, [DuctPoint(0, z=0.3), DuctPoint(20, z=0.3)])
    stages = model.construction_stages()
    stages.stage(10, "G_1").activate_groups(1)
    stressed = stages.stage(11, "P")
    stages.stage(20, "G_1").activate_groups(2)
    last = stages.stage(21, "P")
    stages.stage(30, "C_1")
    model.tendon(near, StressLimits("start"), installed=stressed, removed=30)
    model.tendon(whole, StressLimits("end"), installed=last, grouted="unbonded")
    drawn = scene(model.deck())["stages"]
    assert [s["ducts"] for s in drawn] == [[1], [1], [1, 2], [1, 2], [1, 2]]
    assert [s["tendons"] for s in drawn] == [[], [1], [1], [1, 2], [2]]
    assert [s["stresses"] for s in drawn] == [[], [1], [], [2], []]
    assert [s["grouts"] for s in drawn] == [[], [], [1], [], []]
    assert [s["grouted"] for s in drawn] == [[], [], [1], [1], []]
    assert [s["removes"] for s in drawn] == [[], [], [], [], [1]]
    text = view.summary(model.deck())
    assert "Tendon 1: duct 1, stressed from the start, at CS 11, grouted from CS 12" in text
    assert "CS 11 [P]: 1 group(s) active; stresses tendon 1" in text


def test_a_duct_along_an_axis_of_points_beams_or_its_own_curve():
    from bearskin.model import DuctCorner, DuctPoint, Point

    model = Model(trace=False)
    model.system("spatial", gravity="-z")
    system = model.prestressing_system(
        model.steel(grade="Y1860A"), area=2850, reference_force=3848, minimum_radius=6.5,
        friction=0.21, wobble=0.005, slip=3, duct_diameter=97,
    )
    points = model.tendon_axis([Point(0, 5), Point(10, 5)], elements="both")
    model.duct(points, system, [DuctCorner(0, z=0.1), DuctCorner(5, z=0.3), DuctCorner(10, z=0.1)])
    curve = model.axis("CRV")
    curve.straight(10)
    model.duct(points, system, curve)
    corners, own = scene(model.deck())["ducts"]
    assert corners["path"] == [[0.0, 5.0, -0.1], [5.0, 5.0, -0.3], [10.0, 5.0, -0.1]]
    assert own["path"][0] == [0.0, 0.0, 0.0] and own["path"][-1] == [10.0, 0.0, 0.0]

    model = Model(trace=False)
    model.system(gravity="+z", group_divisor=1000)
    nodes = [model.node(x) for x in (0, 4, 8)]
    with model.element_group(3):
        for a, b in zip(nodes, nodes[1:]):
            model.beam_element(a, b)
    system = model.prestressing_system(
        model.steel(grade="Y1860A"), area=2850, reference_force=3848, minimum_radius=6.5,
        friction=0.21, wobble=0.005, slip=3, duct_diameter=97,
    )
    model.duct(model.tendon_axis([nodes[2], nodes[0]]), system,
               [DuctPoint(1, z=0.1), DuctPoint(8, z=0.1)])
    [duct] = scene(model.deck())["ducts"]
    assert duct["path"][0] == [7.0, 0.0, 0.1] and duct["path"][-1] == [0.0, 0.0, 0.1]
    assert duct["groups"] == [3]


def test_a_duct_the_viewer_cannot_place_is_counted_with_its_tendon():
    from bearskin.model import DuctPoint, NodeRef, StressLimits

    model, axis, system, _ = _prestressed()
    good = [DuctPoint(0, z=0.1), DuctPoint(20, z=0.1)]
    ducts = [
        model.duct(axis, system, [DuctPoint(0, z=Var("e")), good[1]]),
        model.duct(axis, system, [DuctPoint(0, z=0.1, section_point="TOP"), good[1]]),
        model.duct(model.tendon_axis([NodeRef(101), NodeRef(121)]), system, good),
        model.duct(axis, system, good[:1]),
    ]
    for duct in ducts:
        model.tendon(duct, StressLimits("start"))
    document = scene(model.deck())
    assert document["ducts"] == document["tendons"] == []
    reasons = " ".join(document["skipped"])
    for no, why in enumerate(["variable", "section point", "from node 101", "fewer than two"], 1):
        assert re.search(rf"duct {no}: [^:]*{why}", reasons)
        assert f"tendon {no}: its duct is not drawn" in reasons


def test_a_tendon_of_a_stage_that_does_not_exist_is_in_no_stage():
    """CSM stops there with error 44."""
    from bearskin.model import DuctPoint, StressLimits

    model, axis, system, _ = _prestressed()
    duct = model.duct(axis, system, [DuctPoint(0, z=0.1), DuctPoint(20, z=0.1)])
    stages = model.construction_stages()
    stages.stage(10, "G_1")
    stages.stage(20, "P")
    model.tendon(duct, StressLimits("start"), installed=15)
    document = scene(model.deck())
    assert len(document["tendons"]) == 1
    assert all(s["tendons"] == s["stresses"] == s["grouts"] == [] for s in document["stages"])
    assert "Tendon 1 is stressed in stage 15, and there is no such stage" in view.summary(model.deck())


def test_a_tendon_whose_stages_are_variables_is_counted():
    from bearskin.model import DuctPoint, StressLimits

    model, axis, system, _ = _prestressed()
    duct = model.duct(axis, system, [DuctPoint(0, z=0.1), DuctPoint(20, z=0.1)])
    model.tendon(duct, StressLimits("start"), grouted=Var("g"))
    model.tendon(duct, StressLimits("start"), removed=Var("r"))
    document = scene(model.deck())
    assert document["tendons"] == [] and len(document["skipped"]) == 2


def _tendon_blocks(*blocks) -> dict:
    """The scene of two lines in a row and some TENDON blocks."""
    from bearskin.modules import tendon

    model, *_ = _prestressed()
    deck = Deck()
    deck.blocks.extend(block for block in model.deck().programs if block.module != "TENDON")
    for records in blocks:
        block = Block("TENDON")
        for name, params in records:
            block.add(getattr(tendon, name)(**params))
        deck.blocks.append(block)
    return scene(deck)


AXIS = [("axes", dict(noh=1, type="SLN", val1=1)), ("axes", dict(noh=1, type="SLN", val1=2))]
DUCT = [("tgeo", dict(nog=1, noh=1)), ("ptuv", dict(type="REFX", s=0, v=0.1)),
        ("ptuv", dict(type="REFX", s=20, v=0.1))]


def test_a_second_tendon_block_replaces_what_it_gives_again():
    tendon = ("tend", {"not_": 1, "nog": 1})
    one = [*AXIS, *DUCT, ("cs", dict(ics1=10)), tendon]
    two = [*AXIS, *DUCT, ("cs", dict(ics1=20)), tendon]
    document = _tendon_blocks(one, two)
    assert document["skipped"] == {}
    [duct], [found] = document["ducts"], document["tendons"]
    assert duct["path"][-1] == [20.0, 0.0, 0.1] and found["installed"] == 20


def test_a_group_switched_off_is_not_one_of_a_duct():
    poly = [("axes", dict(noh=1, type="POLY", val1=x, val2=0, val3=0)) for x in (0, 20)]
    on_off = [("grp", dict(no=no, cmd=cmd)) for no, cmd in ((1, "ON"), (2, "ON"), (1, "OFF"))]
    [duct] = _tendon_blocks([*poly, *on_off, *DUCT])["ducts"]
    assert duct["groups"] == [2]


def test_a_stressing_record_without_an_end_is_from_the_right():
    records = [*AXIS, *DUCT, ("psig", dict(anws="TS")), ("tend", {"not_": 1, "nog": 1}),
               ("psig", dict(kind="LERI", anws="TRS")), ("psig", dict(anws="TS")),
               ("tend", {"not_": 2, "nog": 1})]
    first, second = _tendon_blocks(records)["tendons"]
    assert first["jacks"] == ["end"] and second["jacks"] == ["start", "end"]


def test_spans_out_of_order_place_no_duct():
    records = [*AXIS, ("topp", dict(noh=1, kind="REFX", s=[0, 10, 20], sp=[1, 1, -2])),
               ("tgeo", dict(nog=1, noh=1)), ("ptuv", dict(type="SPAN", s=1.0, v=0.1)),
               ("ptuv", dict(type="SPAN", s=2.0, v=0.1))]
    document = _tendon_blocks(records)
    assert document["ducts"] == [] and "not in order" in " ".join(document["skipped"])


def test_a_duct_along_a_geometric_axis():
    from bearskin.model import DuctPoint

    model = Model(trace=False)
    model.system("spatial", gravity="+z")
    system = model.prestressing_system(
        model.steel(grade="Y1860A"), area=2850, reference_force=3848, minimum_radius=6.5,
        friction=0.21, wobble=0.005, slip=3, duct_diameter=97,
    )
    curve = model.axis("CRV", start=(2, 0))
    curve.straight(10)
    model.duct(model.tendon_axis(curve, elements="both"), system,
               [DuctPoint(1, z=0.1), DuctPoint(9, z=0.1)])
    [duct] = scene(model.deck())["ducts"]
    assert duct["path"][0] == [3.0, 0.0, 0.1] and duct["path"][-1] == [11.0, 0.0, 0.1]


def test_the_runs_that_design_the_stages_are_not_stages():
    document = scene(load(EXAMPLES / "post_tensioned_bridge.py"))
    assert document["skipped"] == {}
    assert [stage["stresses"] for stage in document["stages"]] == [[], [1], [], [], [], []]
    path = {point[0]: point[2] for point in document["ducts"][0]["path"]}
    assert path[21.4] == pytest.approx(0.16) and max(path.values()) == pytest.approx(1.22)
