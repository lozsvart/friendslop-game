"""Reading map files.

A map file has two sections. Lines starting with ';' are comments ('#' is a
rock wall, so it can't start a comment) and blank lines are ignored.

    [terrain]
    25 lines of 25 terrain symbols, one per row, y going down
    [items]
    x y name        one item per line, e.g. "10 1 relic" or "2 17 bridge kit"
"""

from pathlib import Path

from .rules import ITEM_TYPES, SIZE, TERRAIN_SYMBOLS, on_map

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

    grid is 25 strings of terrain. items maps (x, y) to an item name.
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
    items = _parse_items(sections.get("items", []), source)
    return grid, items


def _parse_terrain(lines, source):
    if len(lines) != SIZE:
        raise MapError(f"[terrain] needs {SIZE} rows, found {len(lines)}.", None, source)
    for y, (n, row) in enumerate(lines):
        if len(row) != SIZE:
            raise MapError(f"row {y} has {len(row)} tiles, expected {SIZE}.", n, source)
        bad = set(row) - TERRAIN_SYMBOLS
        if bad:
            raise MapError(
                f"row {y} has unknown terrain {' '.join(sorted(bad))}. Items go in the [items] section.",
                n,
                source,
            )
    return [row for _, row in lines]


def _parse_items(lines, source):
    items: dict[tuple[int, int], str] = {}
    for n, text in lines:
        parts = text.split(maxsplit=2)
        if len(parts) < 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            raise MapError(f"expected 'x y name', got '{text}'.", n, source)
        pos = (int(parts[0]), int(parts[1]))
        name = " ".join(parts[2].split()).lower()
        if not on_map(*pos):
            raise MapError(f"{pos} is off the {SIZE}x{SIZE} map.", n, source)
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


def format_map(grid, items, header=()):
    """Map text that parse_map reads back as the same (grid, items).

    header lines become comments at the top. Items are listed by half: team A's,
    the centre, then team B's.
    """
    from .mapcheck import half  # mapcheck imports rules only; imported here to keep this module light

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
    groups = [("a", "; Team A's half"), (None, "; Centre"), ("b", "; Team B's half")]
    for team, title in groups:
        here = sorted((pos for pos in items if half(pos) == team), key=lambda p: (p[1], p[0]))
        if here:
            lines.append(title)
            lines += [f"{x:<3}{y:<4}{items[(x, y)]}" for x, y in here]
    return "\n".join(lines) + "\n"
