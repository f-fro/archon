"""
Causal Graph Engine — validates, traverses, and queries the causal DAG.

The causal graph is a DAG where:
  - Nodes are event IDs
  - Edges go from parent events to child events
  - Roots are sentinel "_ROOT_" (genesis marker)

Responsibilities:
  - Verify that all causal parents exist in the store
  - Detect cycles when adding new events to the graph
  - Validate causal monotonicity (child step >= all parent steps)
  - Compute ancestor sets and causal chains for audit/visualisation
"""

from typing import Dict, List, Optional, Set

from archon.core.causality.exceptions import (
    ParentNotFoundError,
    CausalCycleError,
    CausalMonotonicityError,
)
from archon.core.events.store import EventStore


class CausalGraph:
    """
    In-memory DAG that mirrors the causal relationships in EventStore.

    Usage:
        graph = CausalGraph.build(store)
        graph.validate(event_id, causal_parent_ids, step, store)
        ancestors = graph.ancestors(event_id)
    """

    def __init__(self) -> None:
        # parent_map[child_id] = set of parent_ids
        self._parent_map: Dict[str, Set[str]] = {}
        # children_map[parent_id] = set of child_ids (for forward traversal)
        self._children_map: Dict[str, Set[str]] = {}
        # step_map[event_id] = step (for monotonicity checks)
        self._step_map: Dict[str, int] = {}

    @classmethod
    def build(cls, store: EventStore) -> "CausalGraph":
        """Build a CausalGraph from all events in the store."""
        graph = cls()
        events = store.get_events_range(0, 2**31 - 1)
        for event in events:
            graph.add_event(event.event_id, event.causal_parent_ids, event.step)
        return graph

    def add_event(self, event_id: str, causal_parent_ids: List[str], step: int) -> None:
        """Register an event in the graph (no validation)."""
        self._parent_map[event_id] = set(causal_parent_ids)
        self._step_map[event_id] = step
        for pid in causal_parent_ids:
            if pid not in self._children_map:
                self._children_map[pid] = set()
            self._children_map[pid].add(event_id)

    def exists(self, event_id: str) -> bool:
        return event_id in self._parent_map

    def validate(
        self,
        event_id: str,
        causal_parent_ids: List[str],
        step: int,
        store: EventStore,
    ) -> None:
        """
        Run all causal validations for a proposed event.

        Raises:
            ParentNotFoundError: if any parent does not exist
            CausalCycleError: if adding would create a cycle
            CausalMonotonicityError: if step < any parent's step
        """
        self._validate_parents_exist(event_id, causal_parent_ids, store)
        self._validate_acyclic(event_id, causal_parent_ids)
        self._validate_causal_monotonicity(event_id, causal_parent_ids, step, store)

    def ancestors(self, event_id: str) -> Set[str]:
        """
        Return all ancestors of an event (transitive closure of parents).

        Excludes the sentinel "_ROOT_" marker.
        Does NOT include the event itself.
        """
        visited: Set[str] = set()
        stack = list(self._parent_map.get(event_id, set()))
        while stack:
            node = stack.pop()
            if node in visited or node == "_ROOT_":
                continue
            visited.add(node)
            if node in self._parent_map:
                for p in self._parent_map[node]:
                    if p not in visited:
                        stack.append(p)
        return visited

    def causal_chain(self, event_id: str) -> List[str]:
        """
        Return the ordered causal chain from the earliest ancestors to the given event.

        Breadth-first from root toward event_id, preserving topological order.
        """
        all_ancestors = self.ancestors(event_id)
        # Sort ancestors by step then event_id for deterministic display
        sorted_ancestors = sorted(
            all_ancestors,
            key=lambda eid: (self._step_map.get(eid, 0), eid),
        )
        return sorted_ancestors + [event_id]

    def _validate_parents_exist(
        self,
        event_id: str,
        causal_parent_ids: List[str],
        store: EventStore,
    ) -> None:
        """Check that every parent event exists in the store (or is _ROOT_)."""
        for pid in causal_parent_ids:
            if pid == "_ROOT_":
                continue
            if not self.exists(pid) and store.get_event_by_id(pid) is None:
                raise ParentNotFoundError(event_id, pid)

    def _validate_acyclic(
        self,
        event_id: str,
        causal_parent_ids: List[str],
    ) -> None:
        """
        Check that adding this event does not create a cycle.

        A cycle exists when the new event is already an ancestor of any
        of its proposed parents.
        """
        self._parent_map[event_id] = set(causal_parent_ids)
        try:
            for pid in causal_parent_ids:
                if self._is_reachable(event_id, pid):
                    raise CausalCycleError(event_id, pid)
        finally:
            if event_id in self._parent_map:
                del self._parent_map[event_id]

    def _validate_causal_monotonicity(
        self,
        event_id: str,
        causal_parent_ids: List[str],
        step: int,
        store: EventStore,
    ) -> None:
        """Check that event step >= all parents' steps."""
        for pid in causal_parent_ids:
            if pid == "_ROOT_":
                continue
            parent_step = self._step_map.get(pid)
            if parent_step is None:
                parent = store.get_event_by_id(pid)
                if parent is not None:
                    parent_step = parent.step
            if parent_step is not None and step < parent_step:
                raise CausalMonotonicityError(event_id, step, pid, parent_step)

    def _is_reachable(self, source: str, target: str) -> bool:
        """DFS: can we reach `target` starting from `source`?"""
        visited: Set[str] = set()
        stack = [source]
        while stack:
            node = stack.pop()
            if node == target:
                return True
            if node in visited:
                continue
            visited.add(node)
            for child in self._children_map.get(node, set()):
                if child not in visited:
                    stack.append(child)
        return False
