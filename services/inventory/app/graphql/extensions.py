from collections.abc import Iterator

from graphql import (
    FieldNode,
    FragmentDefinitionNode,
    FragmentSpreadNode,
    GraphQLError,
    InlineFragmentNode,
    OperationDefinitionNode,
)
from strawberry.extensions import SchemaExtension

from app.core.config import settings


def _measure_selection_set(
    selection_set,
    fragments: dict,
    depth: int = 1,
) -> tuple[int, int]:
    """Return (max_depth, field_complexity) for a GraphQL selection set."""
    if selection_set is None:
        return depth - 1, 0

    max_depth = depth
    complexity = 0

    for selection in selection_set.selections:
        if isinstance(selection, FieldNode):
            if selection.name.value.startswith("__"):
                continue
            complexity += 1
            if selection.selection_set is not None:
                sub_depth, sub_complexity = _measure_selection_set(
                    selection.selection_set, fragments, depth + 1
                )
                max_depth = max(max_depth, sub_depth)
                complexity += sub_complexity
        elif isinstance(selection, InlineFragmentNode):
            sub_depth, sub_complexity = _measure_selection_set(
                selection.selection_set, fragments, depth
            )
            max_depth = max(max_depth, sub_depth)
            complexity += sub_complexity
        elif isinstance(selection, FragmentSpreadNode):
            frag = fragments.get(selection.name.value)
            if frag is not None:
                sub_depth, sub_complexity = _measure_selection_set(
                    frag.selection_set, fragments, depth
                )
                max_depth = max(max_depth, sub_depth)
                complexity += sub_complexity

    return max_depth, complexity


class DepthAndComplexityLimiter(SchemaExtension):
    """Enforce configured GraphQL depth and complexity limits on every query."""

    def on_validate(self) -> Iterator[None]:
        ctx = self.execution_context
        doc = ctx.graphql_document
        if doc is not None:
            fragments = {
                defn.name.value: defn
                for defn in doc.definitions
                if isinstance(defn, FragmentDefinitionNode)
            }
            for defn in doc.definitions:
                if isinstance(defn, OperationDefinitionNode):
                    depth, complexity = _measure_selection_set(
                        defn.selection_set, fragments, depth=1
                    )
                    if depth > settings.GRAPHQL_MAX_DEPTH:
                        raise GraphQLError(
                            f"Query depth {depth} exceeds maximum allowed depth {settings.GRAPHQL_MAX_DEPTH}"
                        )
                    if complexity > settings.GRAPHQL_MAX_COMPLEXITY:
                        raise GraphQLError(
                            f"Query complexity {complexity} exceeds maximum allowed complexity {settings.GRAPHQL_MAX_COMPLEXITY}"
                        )
        yield
