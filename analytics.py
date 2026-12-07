"""Order-level validation, reconciliation and fixed-volume scenarios."""

import csv
from dataclasses import dataclass, fields
from io import BytesIO, StringIO
from math import isfinite

import numpy as np
import pandas as pd


DIMENSIONS = {
    "Category": "Category", "Campaign": "Campaign", "City": "City",
    "Product": "Product", "Sales_Channel": "Channel",
}
REQUIRED = (
    "Order_ID", "Order_Date", "Units", "Gross_Sales_INR", "Net_Sales_INR",
    "Unit_Cost_INR", "Delivery_Cost_INR", "Return_Handling_Cost_INR", "Returned",
)
OPTIONAL_NUMBERS = (
    "Customer_Rating", "Promised_Delivery_Hours", "Actual_Delivery_Hours",
    "Contribution_Profit_INR", "Discount_Pct", "List_Price_INR",
)
MAX_BYTES = 20 * 1024 * 1024


def load_orders(content: bytes) -> tuple[pd.DataFrame, list[str]]:
    if not content or len(content) > MAX_BYTES:
        raise ValueError("Upload a non-empty CSV no larger than 20 MB.")
    try:
        decoded = content.decode("utf-8-sig")
        if "\x00" in decoded:
            raise ValueError("Upload a UTF-8 CSV, not a binary file.")
        reader = csv.reader(StringIO(decoded, newline=""), strict=True)
        header = [name.strip() for name in next(reader, [])]
        if len(set(header)) != len(header) or "" in header:
            raise ValueError("Every CSV header must be unique and non-blank.")
        missing = [name for name in REQUIRED if name not in header]
        if missing:
            raise ValueError("Missing required columns: " + ", ".join(missing))
        wrong_width = sum(bool(row) and len(row) != len(header) for row in reader)
        if wrong_width:
            raise ValueError(f"{wrong_width:,} CSV rows have the wrong number of fields.")
        orders = pd.read_csv(BytesIO(content), dtype="string", keep_default_na=False)
    except (UnicodeError, csv.Error, pd.errors.ParserError, pd.errors.EmptyDataError):
        raise ValueError("Could not read this file. Use a well-formed, comma-separated UTF-8 CSV.") from None
    if orders.empty:
        raise ValueError("The CSV has headers but contains no orders.")
    orders.columns = header
    orders = orders[[name for name in (*REQUIRED, *DIMENSIONS, *OPTIONAL_NUMBERS, "Return_Reason")
                     if name in orders]].copy()
    for name in orders:
        orders[name] = orders[name].str.strip()
    notes = []
    bad_ids = orders["Order_ID"].eq("") | orders["Order_ID"].duplicated(keep=False)
    if bad_ids.any():
        raise ValueError(f"Order_ID must be non-blank and unique (one row per order); {bad_ids.sum():,} rows fail.")
    dates = pd.to_datetime(orders["Order_Date"], format="%Y-%m-%d", errors="coerce")
    if dates.isna().any():
        raise ValueError(f"Order_Date must use YYYY-MM-DD; {dates.isna().sum():,} rows fail.")
    orders["Order_Date"] = dates
    returns = orders["Returned"].str.lower().map({
        "yes": True, "no": False, "true": True, "false": False, "1": True, "0": False,
    })
    if returns.isna().any():
        raise ValueError(f"Returned must be Yes/No, True/False or 1/0; {returns.isna().sum():,} rows fail.")
    orders["Returned"] = returns.astype(bool)
    for name in REQUIRED[2:-1]:
        values = pd.to_numeric(orders[name], errors="coerce").astype(float)
        bad = ~np.isfinite(values) | values.lt(0)
        if name == "Units":
            bad |= values.le(0) | values.mod(1).ne(0)
        if bad.any():
            rule = "a positive integer" if name == "Units" else "a finite non-negative number"
            raise ValueError(f"{name} must be {rule}; {bad.sum():,} rows fail.")
        orders[name] = values
    if orders["Net_Sales_INR"].gt(orders["Gross_Sales_INR"]).any():
        raise ValueError("Net_Sales_INR (booked after discount, before refunds) cannot exceed gross sales.")
    for name in DIMENSIONS:
        if name in orders:
            orders[name] = orders[name].replace("", "Unspecified")
    for name in OPTIONAL_NUMBERS:
        if name not in orders:
            continue
        raw = orders[name]
        values = pd.to_numeric(raw, errors="coerce").astype(float)
        valid = np.isfinite(values)
        if name != "Contribution_Profit_INR":
            valid &= values.ge(0)
        if name == "Customer_Rating":
            valid &= values.between(1, 5)
        if name == "Discount_Pct":
            valid &= values.le(100)
        rejected = (~valid & raw.ne("")).sum()
        if rejected:
            notes.append(f"{name}: ignored {rejected:,} invalid optional values.")
        orders[name] = values.where(valid)

    orders["Gross"] = orders["Gross_Sales_INR"]
    orders["Booked"] = orders["Net_Sales_INR"]
    orders["Discount"] = orders["Gross"] - orders["Booked"]
    orders["Refund"] = orders["Booked"].where(orders["Returned"], 0.0)
    orders["Revenue"] = orders["Booked"] - orders["Refund"]
    orders["Product cost"] = orders["Units"] * orders["Unit_Cost_INR"]
    orders["Delivery"] = orders["Delivery_Cost_INR"]
    orders["Handling"] = orders["Return_Handling_Cost_INR"]
    orders["Profit"] = orders["Revenue"] - orders[["Product cost", "Delivery", "Handling"]].sum(axis=1)
    numeric = orders[["Gross", "Booked", "Product cost", "Delivery", "Handling", "Profit"]]
    if not np.isfinite(numeric.to_numpy()).all() or not np.isfinite(numeric.abs().sum()).all():
        raise ValueError("Financial amounts are too large to calculate reliably.")
    if "Customer_Rating" in orders:
        orders["Rating"] = orders["Customer_Rating"]
    else:
        orders["Rating"] = np.nan
    orders["On time"] = np.nan
    if {"Actual_Delivery_Hours", "Promised_Delivery_Hours"} <= set(orders):
        valid = orders[["Actual_Delivery_Hours", "Promised_Delivery_Hours"]].notna().all(axis=1)
        orders.loc[valid, "On time"] = (
            orders.loc[valid, "Actual_Delivery_Hours"] <= orders.loc[valid, "Promised_Delivery_Hours"]
        ).astype(float)
    if "Contribution_Profit_INR" in orders:
        reported = orders["Contribution_Profit_INR"]
        discrepant = (reported - orders["Profit"]).abs().gt(0.011).sum()
        notes.append(f"Source contribution check: {discrepant:,} of {reported.count():,} reported rows differ by more than ₹0.011. Dashboards use recomputed contribution.")
    if "Discount_Pct" in orders:
        implied = orders["Gross"] * orders["Discount_Pct"] / 100
        discrepant = (implied - orders["Discount"]).abs().gt(0.011).sum()
        notes.append(f"Reported discount check: {discrepant:,} rows differ from gross minus booked sales by more than ₹0.011. The model uses gross minus booked sales.")
    if "List_Price_INR" in orders:
        discrepant = (orders["List_Price_INR"] * orders["Units"] - orders["Gross"]).abs().gt(0.011).sum()
        notes.append(f"List-price check: {discrepant:,} rows differ from gross sales by more than ₹0.011. The model uses reported gross sales.")
    return orders, notes


def filter_orders(orders, dates, selections):
    if len(dates) != 2:
        return orders.iloc[0:0]
    mask = orders["Order_Date"].between(pd.Timestamp(dates[0]), pd.Timestamp(dates[1]))
    for column, selected in selections.items():
        if selected:
            mask &= orders[column].isin(selected)
    return orders.loc[mask]


def segments(orders, dimension):
    report = orders.groupby(dimension).agg(
        Orders=("Order_ID", "size"), Gross=("Gross", "sum"), Revenue=("Revenue", "sum"),
        Profit=("Profit", "sum"), Return_rate=("Returned", "mean"),
        Discount=("Discount", "sum"), Delivery=("Delivery", "sum"),
        Rating=("Rating", "mean"), On_time=("On time", "mean"),
    ).reset_index()
    report["Margin"] = report["Profit"] / report["Revenue"].replace(0, np.nan)
    report["Effective_discount"] = report["Discount"] / report["Gross"].replace(0, np.nan)
    return report


@dataclass(frozen=True)
class Levers:
    discount: float = 0.0
    returns: float = 0.0
    product: float = 0.0
    delivery: float = 0.0

    def __post_init__(self):
        if not all(isfinite(value) and 0 <= value <= 1 for value in self.values()):
            raise ValueError("Interventions must be between 0% and 100%.")

    def values(self):
        return tuple(getattr(self, field.name) for field in fields(self))

    def scaled(self, fraction):
        return Levers(*(fraction * value for value in self.values()))


@dataclass(frozen=True)
class Snapshot:
    gross: float
    booked: float
    refunds: float
    product: float
    delivery: float
    handling: float
    return_rate: float

    @property
    def revenue(self):
        return self.booked - self.refunds

    @property
    def profit(self):
        return self.revenue - self.product - self.delivery - self.handling

    @property
    def margin(self):
        return self.profit / self.revenue if self.revenue > 0 else None


@dataclass(frozen=True)
class Baseline:
    gross: float
    kept_booked: float
    returned_booked: float
    discount: float
    returned_discount: float
    product: float
    delivery: float
    handling: float
    returned_handling: float
    return_rate: float

    @classmethod
    def from_orders(cls, orders):
        returned = orders.loc[orders["Returned"]]
        kept = orders.loc[~orders["Returned"]]
        return cls(
            float(orders["Gross"].sum()), float(kept["Booked"].sum()),
            float(returned["Booked"].sum()), float(orders["Discount"].sum()),
            float(returned["Discount"].sum()), float(orders["Product cost"].sum()),
            float(orders["Delivery"].sum()), float(orders["Handling"].sum()),
            float(returned["Handling"].sum()), float(orders["Returned"].mean()),
        )

    def scenario(self, levers=Levers()):
        booked = self.kept_booked + self.returned_booked + self.discount * levers.discount
        refunds = (self.returned_booked + self.returned_discount * levers.discount) * (1 - levers.returns)
        return Snapshot(
            self.gross, booked, refunds, self.product * (1 - levers.product),
            self.delivery * (1 - levers.delivery),
            self.handling - self.returned_handling * levers.returns,
            self.return_rate * (1 - levers.returns),
        )


def seek_target(baseline, measure, target, limits):
    """Find a balanced package along the common fraction-of-limits ramp."""
    if measure not in {"profit", "margin"} or not isfinite(target):
        raise ValueError("Enter a finite target profit or margin.")
    maximum = getattr(baseline.scenario(limits), measure)
    if maximum is None:
        return "undefined", None, maximum
    if maximum < target:
        return "unattainable", None, maximum
    actual = getattr(baseline.scenario(), measure)
    if actual is not None and actual >= target:
        return "already met", Levers(), maximum
    low, high = 0.0, 1.0
    for _ in range(50):
        middle = (low + high) / 2
        value = getattr(baseline.scenario(limits.scaled(middle)), measure)
        if value is not None and value >= target:
            high = middle
        else:
            low = middle
    candidate = limits.scaled(high)
    value = getattr(baseline.scenario(candidate), measure)
    if value is None or value < target:
        return "not found", None, maximum
    return "feasible", candidate, maximum
