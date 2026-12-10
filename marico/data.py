from datetime import date, time
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from openpyxl import load_workbook


def sheet_rows(workbook, name):
    rows = iter(workbook[name].values)
    fields = next(rows)
    return [dict(zip(fields, row, strict=True)) for row in rows if any(v is not None for v in row)]


def unique(rows, key):
    index = {key(row): row for row in rows}
    if len(index) != len(rows) or None in index:
        raise ValueError("Missing or duplicate workbook key")
    return index


def paise(value):
    result = Decimal(str(value)) * 100
    if result != result.to_integral_value() or result <= 0:
        raise ValueError(f"Invalid positive billing amount: {value!r}")
    return int(result)


def sku_fields(row):
    units = int(row["MOQ_Units"])
    if units < 1:
        raise ValueError("Minimum order quantity must be positive")
    return {
        "id": row["SKU_ID"],
        "brand": row["Brand"],
        "name": row["Product_Name"],
        "pack": row["Pack_Size"],
        "category": row["Category"],
        "unit": row["Selling_Unit"],
        "minimum": units,
        "price": paise(row["Distributor_Billing_Price_INR"]),
        "mrp": paise(row["MRP_INR"]),
    }


class Dataset:
    def __init__(self, path: Path):
        self.digest = sha256(path.read_bytes()).hexdigest()
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            source = {name: sheet_rows(book, name) for name in book.sheetnames if name != "README"}
        finally:
            book.close()
        self.scenarios = unique(source["Call_Scenarios"], lambda r: r["Scenario_ID"])
        stores = unique(source["Retailer_Master"], lambda r: r["Retailer_ID"])
        prefs = unique(source["Retailer_Preferences"], lambda r: r["Retailer_ID"])
        unique(source["Retailer_Master"], lambda r: r["Synthetic_Contact_ID"])
        if stores.keys() != prefs.keys():
            raise ValueError("Retailer preferences do not match the retailer master")
        self.products = {
            key: sku_fields(row) for key, row in
            unique(source["Product_Master"], lambda r: r["SKU_ID"]).items()
        }
        self.retailers = {}
        for key, row in stores.items():
            pref = prefs[key]
            start, end = map(time.fromisoformat, pref["Preferred_Calling_Window"].split("-"))
            if start >= end or pref["Do_Not_Call_Flag"] not in {"Yes", "No"}:
                raise ValueError(f"Invalid contact preference for {key}")
            if pref["Preferred_Language"] != row["Preferred_Language"]:
                raise ValueError(f"Conflicting preferred languages for {key}")
            self.retailers[key] = {
                "id": key, "name": row["Retailer_Name"], "city": row["City"],
                "type": row["Outlet_Type"], "language": pref["Preferred_Language"],
                "distributor": row["Distributor_ID"], "window": pref["Preferred_Calling_Window"],
                "dnc": pref["Do_Not_Call_Flag"] == "Yes",
                "cadence": max(int(pref["Purchase_Frequency_Days"]), 1),
                "brands": [brand.strip() for brand in pref["Preferred_Brands"].split(",")],
                "opportunity": pref["Cross_Sell_Opportunity"],
            }
        inventory = unique(source["Distributor_Inventory"], lambda r: (r["Distributor_ID"], r["SKU_ID"]))
        expected = {(r["distributor"], p) for r in self.retailers.values() for p in self.products}
        if inventory.keys() != expected:
            raise ValueError("Distributor inventory does not match the retailer and SKU masters")
        self.stock = {key: int(row["Available_Stock_Units"]) for key, row in inventory.items()}
        if min(self.stock.values(), default=0) < 0:
            raise ValueError("Negative source inventory")
        snapshots = {str(row["Last_Updated"])[:10] for row in inventory.values()}
        if len(snapshots) != 1:
            raise ValueError("Expected one inventory snapshot date")
        self.as_of = snapshots.pop()
        date.fromisoformat(self.as_of)
        unique(source["Purchase_History"], lambda row: row["Transaction_ID"])
        history = unique(source["Purchase_History"], lambda row: (row["Retailer_ID"], row["SKU_ID"]))
        self.history = {key: {} for key in stores}
        for (retailer, sku), row in history.items():
            if retailer not in stores or sku not in self.products:
                raise ValueError("Purchase history refers to an unknown retailer or SKU")
            self.history[retailer][sku] = {
                "last": int(row["Last_Order_Quantity_Units"]),
                "average": float(row["Average_Monthly_Quantity_Units"]),
                "days": int(row["Days_Since_Last_Order"]),
            }
        self.counts = {name: len(rows) for name, rows in source.items()}

