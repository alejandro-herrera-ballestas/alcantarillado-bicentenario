"""Interrupciones de dibujo en cruces entre tuberías sin unión."""

from collections import defaultdict
from itertools import combinations

from PySide6.QtCore import QLineF, QPointF
from PySide6.QtGui import QPainterPath


def path_segments(path):
    previous = None
    for index in range(path.elementCount()):
        element = path.elementAt(index)
        point = QPointF(element.x, element.y)
        if not element.isMoveTo():
            yield QLineF(previous, point)
        previous = point


def separate_crossings(routes):
    """Deja continuo el tramo más horizontal y abre un corte en el otro."""
    segments, lengths = [], {}
    for pipe_id, route in routes.items():
        offset = 0.0
        for line in path_segments(route):
            length = line.length()
            if length:
                segments.append((pipe_id, offset, line, QPointF(line.dx() / length, line.dy() / length)))
                offset += length
        lengths[pipe_id] = offset

    gaps = defaultdict(list)
    for (first_id, first_offset, first, first_unit), (second_id, second_offset, second, second_unit) in combinations(
        segments, 2,
    ):
        if first_id == second_id:
            continue
        kind, point = first.intersects(second)
        if kind != QLineF.IntersectionType.BoundedIntersection:
            continue
        first_pos = first_offset + QLineF(first.p1(), point).length()
        second_pos = second_offset + QLineF(second.p1(), point).length()
        if not (8 < first_pos < lengths[first_id] - 8 and 8 < second_pos < lengths[second_id] - 8):
            continue

        sine = abs(first_unit.x() * second_unit.y() - first_unit.y() * second_unit.x())
        half_gap = 6 / max(sine, 0.46)
        if abs(first_unit.x()) >= abs(second_unit.x()):
            pipe_id, distance = second_id, second_pos
        else:
            pipe_id, distance = first_id, first_pos
        gaps[pipe_id].append((max(4.0, distance - half_gap), min(lengths[pipe_id] - 8, distance + half_gap)))

    paths = {}
    for pipe_id, intervals in gaps.items():
        route = routes[pipe_id]
        length = lengths[pipe_id]
        visible = QPainterPath()
        start = 0.0
        for gap_start, gap_end in sorted(intervals):
            if gap_start > start:
                visible.addPath(route.trimmed(start / length, gap_start / length))
            start = max(start, gap_end)
        visible.addPath(route.trimmed(start / length, 1.0))
        paths[pipe_id] = visible
    return paths
