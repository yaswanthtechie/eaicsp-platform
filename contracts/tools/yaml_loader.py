"""YAML loading for contracts: dates stay strings, as JSON Schema expects."""
from typing import Any

import yaml


class _StringDateLoader(yaml.SafeLoader):
    """SafeLoader without the timestamp resolver, so `2026-10-15` stays a string."""


_StringDateLoader.yaml_implicit_resolvers = {
    first: [(tag, regexp) for tag, regexp in resolvers if tag != "tag:yaml.org,2002:timestamp"]
    for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def load_yaml(stream: Any) -> Any:
    loader = _StringDateLoader(stream)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()