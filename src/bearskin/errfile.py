"""Parser for SOFiSTiK ``<module>.err`` files.

Each SOFiSTiK module ships an ``.err`` file that declares its complete CADINP
command syntax: parameter names, parameter types, enum values and implicit
units. This module reads that declaration so that layer 2 can be generated
from it instead of transcribed from the manual by hand.

Line layout (section 2 of the file)::

    col 0     '-'
    col 1     language: '1' German, '2' English, '*' both
    col 2     line type: '0' parameters, '1' enums, '2' units, '7' syntax help
    col 3     parameter position index on enum lines, else blank or '='
    col 4-7   command name, blank on a continuation line
    col 8+    5-character parameter blocks: 1 type prefix + 4 name characters
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

BLOCK_WIDTH = 5
FIRST_BLOCK = 8
NAME_OFFSET = 1

#: Type prefix in column 0 of a parameter block.
KINDS = {
    "'": "int",
    '"': "kw",
    "`": "str",
    "=": "ref",
    "!": "var",
    "+": "add",
    " ": "float",
}

#: Default CADINP input and printout units for the implicit unit codes
#: (``cdbase.chm``, "Implicit Units", Default column).
#:
#: The results database stores the base unit instead, which differs for
#: several codes (for example 1011, 1020, 1081, 1090, 1200); see
#: :data:`bearskin.cdb.STORED_UNITS`. ``"0005"`` is an explicit code kept here
#: for compatibility with callers indexing ``UNITS`` directly; see
#: :data:`EXPLICIT_UNITS` and :func:`unit_name` for explicit codes.
UNITS = {
    "1000": "km", "1001": "m", "1002": "m2", "1003": "mm", "1004": "mrad",
    "1005": "1/km", "1006": "m", "1007": "m2", "1008": "m3", "1009": "1/km",
    "1010": "m", "1011": "mm", "1012": "m2", "1013": "m3", "1014": "m4",
    "1015": "m5", "1016": "m6", "1017": "1/m2", "1018": "1/m3",
    "1019": "m2/m", "1020": "cm2", "1021": "cm2/m", "1022": "cm2/m2",
    "1023": "mm", "1024": "mm", "1025": "mm", "1026": "mm", "1027": "mm2",
    "1028": "kN", "1029": "cm2 or cm2/m", "1030": "kg", "1031": "mm",
    "1032": "mm", "1033": "degree", "1034": "degree/m",
    "1080": "bar", "1081": "o/oo", "1082": "1/km", "1083": "1/K",
    "1086": "t/m", "1087": "t/m2", "1088": "kN/m2", "1089": "kN/m2",
    "1090": "N/mm2", "1091": "kN/m3", "1092": "N/mm2", "1093": "N/mm2",
    "1094": "kNm", "1095": "kN/m", "1096": "kN/m2", "1097": "kN/m3",
    "1098": "kNm/rad", "1099": "kNm/m/rad", "1100": "kNm/m2/rad",
    "1101": "kN", "1102": "kN", "1103": "kNm", "1104": "kNm",
    "1105": "kNm2", "1111": "kN/m", "1112": "kN/m", "1113": "kNm/m",
    "1114": "kNm/m", "1151": "kN", "1152": "kNm", "1153": "kN/m",
    "1154": "kNm/m", "1155": "kN/m2", "1156": "kNm/m2",
    "1157": "kN/rad", "1158": "kNm2/m", "1159": "kNm3",
    "1160": "kNsec/m3", "1161": "kNsec/m",
    "1180": "t", "1181": "t/m", "1182": "tm2", "1183": "tm2/m",
    "1184": "t/m2", "1188": "kg/m", "1189": "kg/m3",
    "1190": "kN", "1191": "kN/m", "1192": "kN/m2", "1193": "kN/m3",
    "1194": "kNm", "1195": "kNm/m", "1196": "kNm/m2",
    "1200": "degree", "1201": "m/sec", "1202": "m/sec2", "1203": "km/h",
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
    "0005": "degree",
}

#: Explicit unit codes below 1000 that ``.err`` files use directly (``cdbase.chm``,
#: "Explicit Units"). Keys are stripped of leading zeros; :func:`unit_name`
#: normalises padded codes such as ``"0005"`` or ``"0117"`` before looking here.
EXPLICIT_UNITS = {
    "1": "-", "2": "0.001", "3": "rad", "4": "mrad", "5": "degree",
    "6": "C", "7": "degree/m", "8": "o/o", "9": "o/oo", "10": "1/mrad",
    "11": "km", "13": "m", "14": "dm", "15": "cm", "16": "mm",
    "17": "1/m", "18": "1/km", "19": "degree/m", "20": "1/mm",
    "21": "km2", "22": "m2", "23": "cm3", "24": "cm2", "25": "mm2",
    "26": "cm2/m", "27": "cm2/m2", "28": "m2/m", "29": "mm2/m", "30": "mm2/m2",
    "31": "km3", "32": "m3", "33": "l", "34": "mm3",
    "35": "m3/sec", "36": "l/sec", "37": "l/min", "38": "l/h", "39": "W", "40": "kW",
    "41": "cm4", "42": "cm5", "43": "mm4", "44": "m4", "45": "m5", "46": "m6",
    "47": "mm5", "48": "mm6", "49": "cm6",
    "50": "g", "51": "kg", "52": "t", "53": "tm", "54": "kgm2", "55": "tm2",
    "56": "t/m", "57": "t/m2", "58": "t/m3", "59": "kg/m3",
    "60": "N", "61": "MN", "62": "kN", "63": "MNm", "64": "kNm",
    "65": "MN/m", "66": "kN/m", "67": "MNm/m", "68": "kNm/m",
    "69": "Pa", "70": "kPa", "71": "MPa", "72": "kN/m2", "73": "kN/cm2",
    "74": "N/mm2", "75": "MN/m2", "76": "bar",
    "77": "N/mm3", "78": "kN/m3", "79": "kN/m3", "80": "MN/m3",
    "81": "tm", "82": "tm2/m", "83": "kN*m2",
    "84": "1/m2", "85": "1/m3", "86": "1/cm2", "87": "1/cm3",
    "88": "kNm/m2", "89": "Nmm/mm2",
    "90": "sec", "91": "min", "92": "h", "93": "d", "94": "y",
    "95": "1/sec", "96": "m/sec", "97": "km/h", "98": "rad/sec2", "99": "m/sec2",
    "100": "sec/cm2", "101": "kNsec/m", "102": "kNmsec", "103": "1/msec",
    "104": "1/msec2", "105": "kNsec/m2", "106": "Nsec/m2", "107": "1/K",
    "108": "1/kg", "109": "1/t", "110": "MNm2",
    "111": "Nm", "112": "N/m", "113": "N/m2", "114": "N/m3",
    "115": "Nm/m", "116": "Nmm", "117": "N/mm", "118": "Nmm/m",
    "119": "mm/sec", "120": "mm/sec2",
    "121": "m2/sec", "122": "m2/sec2", "123": "m2/sec3",
    "124": "Nmm2", "125": "Nm2", "126": "Nmm3", "127": "Nm3",
    "128": "J/K/kg", "129": "J/K/m3",
    "130": "W", "131": "kW", "132": "MW", "133": "W/m", "134": "kW/m", "135": "MW/m",
    "136": "W/m2", "137": "kW/m2", "138": "MW/m2",
    "139": "W/K/m2", "140": "kW/K/m2", "141": "MW/K/m2",
    "142": "W/K/m", "143": "kW/K/m", "144": "MW/K/m",
    "145": "W/m3", "146": "kW/m3", "147": "MW/m3",
    "148": "Wsec", "149": "kWsec", "150": "Wh", "151": "kWh", "152": "MWh",
    "153": "Km2/W", "154": "kJ/m3", "155": "kJ/K/m3", "156": "kgm2/m",
    "157": "kg/msec", "158": "kg/m", "159": "kg/m3", "160": "m3/m",
    "161": "Nmm/rad", "162": "Nm/rad", "163": "kNm/rad", "164": "MNm/rad",
    "165": "Nmm/m/rad", "166": "Nm/m/rad", "167": "kNm/m/rad", "168": "MNm/m/rad",
    "169": "kNm3", "170": "Nmm3", "171": "kN/rad", "172": "N/rad",
    "173": "kN/mrad", "174": "N/mrad", "175": "kNm2/rad", "176": "kNm2/mrad",
    "177": "Nm2/rad", "178": "Nm2/mrad", "179": "Nmm2/rad", "180": "Nmm2/mrad",
    "181": "Nsec/m2", "182": "Nsec/mm2", "183": "Nsec/m3", "184": "Nsec/mm3",
    "185": "kNsec/m3", "186": "Nsec/m", "187": "Nsec/mm",
    "188": "Nm/m2", "189": "Nmm/m2", "190": "Nmm/mm2",
    "191": "rad/m", "192": "rad/min", "193": "rad/h",
    "194": "sec/m", "195": "sec2/m2", "196": "m/sec", "197": "m/min", "198": "m/h", "199": "m/d",
    "201": "K", "202": "C", "203": "gon", "204": "F", "206": "F", "207": "F/in",
    "208": "F", "209": "K", "210": "1/F",
    "211": "mi", "212": "yd", "213": "ft", "214": "in",
    "217": "degree/ft", "218": "1/ft", "219": "1/mile", "220": "1/in",
    "221": "yd2", "222": "ft2", "223": "in2", "226": "in2/ft", "227": "in2/ft2",
    "228": "ft2/ft", "229": "lbm-ft",
    "231": "yd3", "232": "ft3", "233": "gal", "234": "in3", "235": "Imp-gal",
    "236": "gal/sec", "237": "gal/min", "238": "gal/h",
    "240": "in4", "241": "in5", "242": "in6", "243": "ft4", "244": "ft5", "245": "ft6",
    "247": "Oz", "248": "lbm", "249": "ton", "250": "slug", "251": "lbm/ft",
    "252": "lbm/ft3", "253": "ft-ton", "254": "ft2-lbm", "255": "ft2-ton",
    "256": "ton/ft", "257": "ton/ft2", "258": "lb/ft", "259": "lb/ft3",
    "260": "lb", "261": "in-lb", "262": "kip", "263": "in-k", "264": "ft-k",
    "265": "lb/ft", "266": "kip/ft", "267": "in-k/ft", "268": "ft-k/ft",
    "269": "in-k/rad", "270": "ft-k/rad", "271": "ksi", "272": "psi", "273": "psf",
    "274": "kip/in2", "275": "lb/in2", "276": "ft-lb", "277": "lb/in3",
    "278": "lb/ft3", "279": "kip/ft3", "280": "lbm/ft3",
    "281": "in-k/ft/rad", "282": "ft-k/ft/rad", "283": "kip-in2",
    "284": "1/in2", "285": "1/in3", "286": "1/ft2", "287": "1/in2",
    "288": "kip-ft/ft2", "289": "kip-in3",
    "290": "sec", "295": "in/sec", "296": "ft/sec", "297": "miles/h",
    "298": "1/min2", "299": "ft/sec2",
    "300": "sec/in2", "301": "k-sec/in", "302": "k-in-sec",
    "303": "kg/sec", "304": "kg/min", "305": "kg/h", "306": "kg/d",
    "307": "kg/sec/m", "308": "kg/min/m", "309": "kg/h/m", "310": "kg/d/m",
    "311": "kg/sec/m2", "312": "kg/min/m2", "313": "kg/h/m2", "314": "kg/d/m2",
    "315": "kg/sec/m3", "316": "kg/min/m3", "317": "kg/h/m3", "318": "kg/d/m3",
    "319": "m3/sec", "320": "m3/min", "321": "m3/h", "322": "m3/d",
    "323": "l/sec", "324": "l/min", "325": "l/h", "326": "l/d",
    "327": "m3/sec/m", "328": "m3/min/m", "329": "m3/h/m", "330": "m3/d/m",
    "331": "l/sec/m", "332": "l/min/m", "333": "l/h/m", "334": "l/d/m",
    "335": "m3/sec/m2", "336": "m3/min/m2", "337": "m3/h/m2", "338": "m3/d/m2",
    "339": "l/sec/m2", "340": "l/min/m2", "341": "l/h/m2", "342": "l/d/m2",
    "343": "m3/sec/m3", "344": "m3/min/m3", "345": "m3/h/m3", "346": "m3/d/m3",
    "347": "l/sec/m3", "348": "l/min/m3", "349": "l/h/m3", "350": "l/d/m3",
    "351": "bar", "352": "mbar", "353": "Pa", "354": "kPa",
    "355": "Nmm/m2/rad", "356": "Nm/m2/rad", "357": "kNm/m2/rad", "358": "MNm/m2/rad",
    "359": "kg/Pa",
    "361": "J/K/kg", "362": "J/K/m3", "363": "W", "364": "kW", "365": "MW",
    "366": "W/m", "367": "kW/m", "368": "MW/m", "369": "W/m2", "370": "kW/m2", "371": "MW/m2",
    "372": "W/K/m2", "373": "kW/K/m2", "374": "MW/K/m2",
    "375": "W/K/m", "376": "kW/K/m", "377": "MW/K/m",
    "378": "W/m3", "379": "kW/m3", "380": "MW/m3",
    "381": "Wsec", "382": "kWsec", "383": "Wh", "384": "kWh", "385": "MWh",
    "386": "Km2/W", "387": "kJ/m3", "388": "kJ/K/m3", "389": "Wsec/kg",
    "391": "msec", "392": "km/sec", "393": "km/sec2",
    "395": "kg/ft", "396": "kg/m", "397": "kg/m2", "398": "lbm/ft2", "399": "kg/ft2",
    "400": "gon/m", "401": "gon/km",
    "417": "Hz", "419": "rad/sec", "420": "1/min", "421": "1/h",
    "422": "kgm/sec", "423": "Nsec", "424": "kNsec", "425": "lbsec", "426": "kipsec",
}


def unit_name(code: str | None) -> str | None:
    """Default CADINP input/printout unit for an ``.err`` unit code, or ``None``."""
    if not code or code == "9999":
        return None
    stripped = code.lstrip("0")
    return UNITS.get(code) or EXPLICIT_UNITS.get(code) or EXPLICIT_UNITS.get(stripped)


@dataclass
class Param:
    """One parameter of one CADINP command."""

    index: int
    name: str
    kind: str
    unit: str | None = None
    enums: list[str] = field(default_factory=list)

    @property
    def reserved(self) -> bool:
        return self.name.upper() == "XXXX"

    @property
    def unit_name(self) -> str | None:
        return unit_name(self.unit)


@dataclass
class Command:
    """One CADINP command, e.g. ``SREC`` in AQUA."""

    name: str
    params: list[Param] = field(default_factory=list)
    help: str | None = None

    def public_params(self) -> list[Param]:
        """Parameters a caller may set: reserved and duplicate slots removed."""
        seen: set[str] = set()
        out: list[Param] = []
        for param in self.params:
            if param.reserved or param.name in seen:
                continue
            seen.add(param.name)
            out.append(param)
        return out

    def get(self, name: str) -> Param | None:
        upper = name.upper()
        for param in self.params:
            if param.name == upper:
                return param
        return None


@dataclass
class Module:
    """Everything one ``.err`` file declares about one SOFiSTiK module."""

    name: str
    version: str = ""
    commands: dict[str, Command] = field(default_factory=dict)

    def __getitem__(self, name: str) -> Command:
        return self.commands[name.upper()]


def _index_from_char(char: str) -> int:
    """Digit 1-9 maps to position 1-9. Letter A-Z maps to position 10-35."""
    if char.isdigit():
        return int(char)
    return ord(char.upper()) - ord("A") + 10


def _redirects(line: str) -> bool:
    """True for an enum line that points at another command's list.

    The form is ``->`` in the two columns after the parameter marker, then
    ``NAME@COMMAND``. It appears wherever one parameter shares its keyword
    list with a ``CTRL`` or ``ECHO`` option.
    """
    return line[4:8].strip().startswith("->")


def _blocks(line: str) -> list[tuple[str, str]]:
    """Split the parameter area into (prefix, name) pairs."""
    out = []
    for start in range(FIRST_BLOCK, len(line), BLOCK_WIDTH):
        chunk = line[start : start + BLOCK_WIDTH]
        if not chunk.strip():
            continue
        prefix = chunk[0]
        name = chunk[NAME_OFFSET:].strip()
        if not name:
            # A stray prefix with no name is padding, not a parameter.
            continue
        out.append((prefix, name))
    return out


def _unit_blocks(line: str) -> list[tuple[int, str]]:
    """Read a unit line as (block position, unit code) pairs.

    Unit codes sit in the 4-character name field of each block, so they are
    aligned with the parameter names on the line above, not with the prefixes.
    """
    out = []
    position = 0
    for start in range(FIRST_BLOCK, len(line), BLOCK_WIDTH):
        chunk = line[start + NAME_OFFSET : start + BLOCK_WIDTH]
        if chunk.strip():
            out.append((position, chunk.strip()))
        position += 1
    return out


class _Builder:
    """Accumulates the commands of one language while the file is scanned."""

    def __init__(self) -> None:
        self.commands: dict[str, Command] = {}
        self.current: Command | None = None
        self.last_span: tuple[int, int] = (0, 0)

    def start(self, name: str) -> None:
        self.current = self.commands.setdefault(name, Command(name))
        self.current.params.clear()
        self.last_span = (0, 0)

    def add_params(self, blocks: list[tuple[str, str]]) -> None:
        if self.current is None:
            return
        start = len(self.current.params)
        for prefix, name in blocks:
            self.current.params.append(
                Param(
                    index=len(self.current.params) + 1,
                    name=name.upper(),
                    kind=KINDS.get(prefix, "float"),
                )
            )
        self.last_span = (start, len(self.current.params))

    def add_units(self, pairs: list[tuple[int, str]]) -> None:
        if self.current is None:
            return
        start, stop = self.last_span
        for position, code in pairs:
            slot = start + position
            if slot < stop:
                self.current.params[slot].unit = code

    def add_enums(self, index: int, values: list[str]) -> None:
        if self.current is None or index > len(self.current.params):
            return
        param = self.current.params[index - 1]
        for value in values:
            if value.strip(".") and value not in param.enums:
                param.enums.append(value)


def parse(path: str | Path, language: str = "2") -> Module:
    """Parse one ``.err`` file and return its English command declarations."""
    text = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    module = Module(name=Path(path).stem.upper())
    builders = {"1": _Builder(), "2": _Builder()}
    targets = {"1": ["1"], "2": ["2"], "*": ["1", "2"]}

    for raw in text.splitlines():
        line = raw.rstrip("\n")
        if line.startswith("0000VERSION"):
            match = re.search(r"(\d{4,})", line)
            if match:
                module.version = match.group(1)
            continue
        if not line.startswith("-") or len(line) < 3:
            continue
        lang, kind = line[1], line[2]
        if lang not in targets:
            continue
        selected = [builders[key] for key in targets[lang]]
        marker = line[3] if len(line) > 3 else " "

        if marker == "=":
            name = line[4:].strip().upper()
            for builder in selected:
                builder.commands.setdefault(name, Command(name))
            continue

        if kind == "0":
            name = line[4:FIRST_BLOCK].strip().upper()
            blocks = _blocks(line)
            for builder in selected:
                if name:
                    builder.start(name)
                builder.add_params(blocks)
        elif kind == "1":
            if _redirects(line):
                # "-218 ->  TORS@CTRL" says the values are those of parameter
                # TORS of command CTRL, not that TORS and CTRL are values. The
                # target is a control option, which this model does not carry,
                # so the parameter is left with no list rather than a wrong
                # one. See CommandSpec.declared for the other case where the
                # .err file declines to say.
                continue
            values = [name for _, name in _blocks(line)]
            index = _index_from_char(marker)
            for builder in selected:
                builder.add_enums(index, values)
        elif kind == "2":
            pairs = _unit_blocks(line)
            for builder in selected:
                builder.add_units(pairs)
        elif kind == "7":
            for builder in selected:
                if builder.current is not None:
                    builder.current.help = line[4:].strip()

    module.commands = builders[language].commands
    return module


def find_err_files(install: str | Path) -> dict[str, Path]:
    """Map module name to .err path for a SOFiSTiK installation directory."""
    root = Path(install)
    return {path.stem.upper(): path for path in sorted(root.glob("*.err"))}
