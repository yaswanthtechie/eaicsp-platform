import strawberry

from app.graphql.extensions import DepthAndComplexityLimiter
from app.graphql.queries import Query

schema = strawberry.Schema(
    query=Query,
    extensions=[DepthAndComplexityLimiter],
)
