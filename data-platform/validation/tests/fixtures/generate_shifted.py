from pathlib import Path
import pandas as pd


def generate_shifted_sample(
    source_csv: str | Path,
    output_csv: str | Path,
    price_col: str = "unit_price",
    code_col: str = "warehouse_code",
    drop_fraction: float = 0.5,
    price_multiplier: float = 10.0,
    new_code: str = "WH-UNEXPECTED-99",
) -> Path:
    df = pd.read_csv(source_csv)

    # Drop half the rows
    keep_count = max(1, int(len(df) * (1.0 - drop_fraction)))
    shifted = df.iloc[:keep_count].copy()

    # Multiply prices by 10x
    if price_col in shifted.columns:
        shifted[price_col] = pd.to_numeric(shifted[price_col], errors="coerce") * price_multiplier

    # Inject a new unexpected code
    if code_col in shifted.columns and len(shifted) > 0:
        shifted.iloc[0, shifted.columns.get_loc(code_col)] = new_code

    out_path = Path(output_csv)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shifted.to_csv(out_path, index=False)
    return out_path