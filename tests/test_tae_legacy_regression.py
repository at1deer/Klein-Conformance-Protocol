"""Regression for the legacy scalar planner, retained as a bounded baseline."""
import math

from klein.common.models import KleinEdge, KleinField, KleinNode, KleinProject
from klein.sim.physics import FieldManager, GeodesicSolver, build_graph, compute_edge_cost


def test_attractor_cannot_make_astar_skip_optimal_path():
    project = KleinProject(
        meta={"version": "1.0", "target_substrate": "test"},
        nodes=[
            KleinNode(id="S", type="source", pos=[0, 0, 0]),
            KleinNode(id="A", type="relay", pos=[1, 1, 0]),
            KleinNode(id="G", type="sink", pos=[2, 0, 0]),
        ],
        edges=[
            KleinEdge(**{"from": "S", "to": "G", "type": "rail", "impedance": 1.0}),
            KleinEdge(**{"from": "S", "to": "A", "type": "rail", "impedance": 1.0}),
            KleinEdge(**{"from": "A", "to": "G", "type": "rail", "impedance": 1.0}),
        ],
        fields=[KleinField(type="attractor", center=[1.5, 0.5, 0],
                           strength=0.95, radius=0.05)],
    )
    graph, positions = build_graph(project)
    field = FieldManager(project.fields)
    direct = compute_edge_cost(graph["S"]["G"]["data"], field)
    detour = sum(compute_edge_cost(graph[u][v]["data"], field)
                 for u, v in [("S", "A"), ("A", "G")])
    assert detour < direct
    result = GeodesicSolver(graph, positions, field).solve("S", "G")
    assert result.success
    assert result.path == ["S", "A", "G"]
    assert math.isclose(result.total_cost, detour)
