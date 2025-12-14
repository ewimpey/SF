import heapq
from typing import Tuple, Dict, List
from .grid import Grid
from .models import Unit

Coord = Tuple[int, int]

def reachable_tiles(grid: Grid, unit: Unit, start: Coord) -> Dict[Coord, float]:
    """
    Return all tiles reachable by the unit from start within its move allowance.
    Dijkstra search with float costs.
    """
    frontier: List[Tuple[float, Coord]] = []
    heapq.heappush(frontier, (0.0, start))

    costs: Dict[Coord, float] = {start: 0.0}

    while frontier:
        g, current = heapq.heappop(frontier)
        if g > unit.move:
            continue
        x, y = current
        for nx, ny in grid.neighbors4(x, y):
            step_cost = grid.step_cost(unit.move_modes, nx, ny)
            if step_cost >= 1e9:  # impassable
                continue
            new_cost = g + step_cost
            if new_cost <= unit.move and ( (nx, ny) not in costs or new_cost < costs[(nx, ny)] ):
                costs[(nx, ny)] = new_cost
                heapq.heappush(frontier, (new_cost, (nx, ny)))
    return costs

def reconstruct_path(came_from: Dict[Coord, Coord], start: Coord, goal: Coord) -> List[Coord]:
    """
    Reconstruct path from A* search. Returns [start, ..., goal].
    """
    if goal not in came_from:
        return []
    cur = goal
    path = [cur]
    while cur != start:
        cur = came_from[cur]
        path.append(cur)
    path.reverse()
    return path

def a_star(grid: Grid, unit: Unit, start: Coord, goal: Coord) -> List[Coord]:
    """
    A* path from start to goal. Returns list of coordinates.
    If goal not reachable, returns [].
    """
    def heuristic(a: Coord, b: Coord) -> float:
        dx, dy = abs(a[0]-b[0]), abs(a[1]-b[1])
        # admissible heuristic: Manhattan × min possible step cost for this unit
        min_step = min(
            grid.step_cost(unit.move_modes, x, y)
            for x, y in [a, b]
            if grid.can_enter(unit.move_modes, x, y)
        ) or 1.0
        return (dx + dy) * min_step

    open_heap: List[Tuple[float, Coord]] = []
    heapq.heappush(open_heap, (0.0, start))

    g_cost: Dict[Coord, float] = {start: 0.0}
    came_from: Dict[Coord, Coord] = {}

    while open_heap:
        _, current = heapq.heappop(open_heap)
        if current == goal:
            return reconstruct_path(came_from, start, goal)
        x, y = current
        for nx, ny in grid.neighbors4(x, y):
            step = grid.step_cost(unit.move_modes, nx, ny)
            if step >= 1e9:
                continue
            tentative = g_cost[current] + step
            if tentative <= unit.move and ( (nx, ny) not in g_cost or tentative < g_cost[(nx, ny)] ):
                g_cost[(nx, ny)] = tentative
                came_from[(nx, ny)] = current
                f = tentative + heuristic((nx, ny), goal)
                heapq.heappush(open_heap, (f, (nx, ny)))
    return []
