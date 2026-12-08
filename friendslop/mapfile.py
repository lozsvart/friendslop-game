"""Reading map files.

A map file has two sections. Lines starting with ';' are comments ('#' is a
rock wall, so it can't start a comment) and blank lines are ignored.

    [terrain]
    one line of terrain symbols per row, y going down; every row the same length.
    The map can be any size. It needs exactly one A and one B: the teams' bases.
    [items]
    x y name        one item per line, e.g. "10 1 relic" or "2 17 bridge kit"
"""

from pathlib import Path

from .rules import ITEM_TYPES, TERRAIN_SYMBOLS, height, on_map, width

SAMPLE_MAP_FILE = Path(__file__).resolve().parent / "maps" / "sample-map.txt"


class MapError(Exception):
    """A problem in a map file. line is the 1-based line number, or None."""

    def __init__(self, message, line=None, source="map"):
        self.message, self.line, self.source = message, line, source
        where = f"{source}:{line}" if line else source
        super().__init__(f"{where}: {message}")


def load_map(path):
    """Read a map file. Returns (grid, items); raises MapError."""
    return parse_map(path.read_text(encoding="utf-8"), source=path.name)


def parse_map(text, source="map"):
    """Parse map text. Returns (grid, items); raises MapError.

    grid is a list of terrain rows, all the same length. items maps (x, y) to an item name.
    """
    sections: dict[str, list[tuple[int, str]]] = {}
    current = None
    for n, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            current = stripped[1:-1].strip().lower()
            if current not in ("terrain", "items"):
                raise MapError(f"unknown section [{current}]; use [terrain] and [items].", n, source)
            sections.setdefault(current, [])
        elif current is None:
            raise MapError("expected a [terrain] or [items] section first.", n, source)
        else:
            sections[current].append((n, stripped))
    grid = _parse_terrain(sections.get("terrain", []), source)
    items = _parse_items(sections.get("items", []), grid, source)
    return grid, items


def _parse_terrain(lines, source):
    if not lines:
        raise MapError("[terrain] needs at least one row.", None, source)
    expected = len(lines[0][1])
    for y, (n, row) in enumerate(lines):
        if len(row) != expected:
            raise MapError(
                f"row {y} has {len(row)} tiles, expected {expected} (the length of row 0).", n, source
            )
        bad = set(row) - TERRAIN_SYMBOLS
        if bad:
            raise MapError(
                f"row {y} has unknown terrain {' '.join(sorted(bad))}. Items go in the [items] section.",
                n,
                source,
            )
    for sym in "AB":
        found = sum(row.count(sym) for _, row in lines)
        if found != 1:
            raise MapError(
                f"the map needs exactly one {sym} (team {sym}'s base), found {found}.", None, source
            )
    return [row for _, row in lines]


def _parse_items(lines, grid, source):
    items: dict[tuple[int, int], str] = {}
    for n, text in lines:
        parts = text.split(maxsplit=2)
        if len(parts) < 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            raise MapError(f"expected 'x y name', got '{text}'.", n, source)
        pos = (int(parts[0]), int(parts[1]))
        name = " ".join(parts[2].split()).lower()
        if not on_map(grid, *pos):
            raise MapError(f"{pos} is off the {width(grid)}x{height(grid)} map.", n, source)
        if name not in ITEM_TYPES:
            raise MapError(f"unknown item '{name}'. Known: {', '.join(ITEM_TYPES)}.", n, source)
        if pos in items:
            raise MapError(f"there is already a {items[pos]} at {pos}; one item per tile.", n, source)
        items[pos] = name
    return items


TERRAIN_LEGEND = [
    "; .  plains (1 AP)   f forest, h hills (2 AP)   A, B bases",
    "; ~  river (rope)    # rock wall (pickaxe)       : chasm (bridge kit)",
]


def format_map(grid, items=None, header=()):
    """Map text that parse_map reads back as the same (grid, items).

    header lines become comments at the top. Items are listed row by row; with
    none, the [items] section has only a comment showing the format.
    """
    items = items or {}
    lines = [f"; {line}" for line in header]
    lines += [
        "",
        "[terrain]",
        *TERRAIN_LEGEND,
        *grid,
        "",
        "[items]",
        f"; x  y   name   (names: {', '.join(ITEM_TYPES)})",
    ]
    lines += [f"{x:<3}{y:<4}{items[(x, y)]}" for x, y in sorted(items, key=lambda p: (p[1], p[0]))]
    return "\n".join(lines) + "\n"
