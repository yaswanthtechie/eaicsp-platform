"""
The product class of every SKU (R16-K7): category, ABC or XYZ class, chosen by
configuration and read from a CSV (see PRODUCT_CLASS_* in src/config.py).
"""

import logging
import os

import pandas as pd

from . import config

log = logging.getLogger("product_classes")

PRODUCT_ALIASES = ("sku_id", "product_code", "sku")
UNKNOWN = "unknown"

_cache: dict[tuple[str, str], tuple[tuple[int, int], dict[str, str]]] = {}


def class_column(environ=None):
    """The configured class column (default: category)."""

    value = (os.environ if environ is None else environ).get(
        config.PRODUCT_CLASS_COLUMN_ENV, ""
    )

    return value.strip() or config.PRODUCT_CLASS_COLUMN_DEFAULT


def class_file(environ=None):
    """The configured product file, or None."""

    value = (os.environ if environ is None else environ).get(
        config.PRODUCT_CLASS_FILE_ENV, ""
    )

    return value.strip() or None


def classes_from_frame(frame, column):
    """
    {product: class} from a product file read as text. Rows without a product
    or class are left out; the first row of a product wins.
    """

    product_column = next((c for c in PRODUCT_ALIASES if c in frame.columns), None)

    if product_column is None or column not in frame.columns:
        raise ValueError(
            f"The product file needs a product column {PRODUCT_ALIASES} and the "
            f"class column '{column}'; got {list(frame.columns)}."
        )

    mapping = {}

    for product, value in zip(frame[product_column], frame[column], strict=True):
        if pd.isna(product) or pd.isna(value):
            continue

        product, value = str(product).strip(), str(value).strip()

        if product and value:
            mapping.setdefault(product, value)

    return mapping


def load_classes(path=None, column=None):
    """
    {product: class} from the given or configured file; {} when none is
    configured. Read again only when the file changes. A configured file that
    cannot be read raises OSError or ValueError.
    """

    path = path or class_file()
    column = column or class_column()

    if path is None:
        return {}

    stat = os.stat(path)
    key = (str(path), column)
    stamp = (stat.st_mtime_ns, stat.st_size)

    if key not in _cache or _cache[key][0] != stamp:
        mapping = classes_from_frame(pd.read_csv(path, dtype=str), column)
        _cache[key] = (stamp, mapping)

    return _cache[key][1]
