"""Upstream dependency graph for solver nodes."""

from __future__ import annotations

import networkx as nx

from testgen.ir.models import SolverIR


def build_upstream_graph(ir: SolverIR) -> nx.DiGraph:
    """Edges point from an upstream node to the node that depends on it."""

    graph = nx.DiGraph()
    known = {node.id for node in ir.nodes}
    for node in ir.nodes:
        graph.add_node(node.id, net=node.net_name, stage=node.stage_id)
        for upstream in node.upstream_nodes:
            if upstream not in known:
                raise ValueError(f"{node.id} lists unknown upstream {upstream}")
            graph.add_edge(upstream, node.id)
    if not nx.is_directed_acyclic_graph(graph):
        raise ValueError("Upstream graph has a cycle")
    return graph
