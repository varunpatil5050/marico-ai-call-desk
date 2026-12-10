from datetime import datetime
from html import escape

from .engine import IST


def billing_amount(paise):
    rupees, fractional = divmod(paise, 100)
    return f"₹{rupees:,}.{fractional:02d}"


def bill_markup(order, retailer_name):
    reference = escape(order["external_order_ref"])
    retailer_id = escape(order["retailer_id"])
    retailer = escape(retailer_name)
    distributor = escape(order["distributor_id"])
    status = escape(order["integration_status"].replace("_", " ").capitalize())
    confirmed = datetime.fromisoformat(order["confirmed_at"]).astimezone(IST).strftime("%d %b %Y · %H:%M IST")
    receipt = f'<div><dt>Distributor receipt</dt><dd>{escape(order["receipt"])}</dd></div>' if order["receipt"] else ""
    rows = []
    for line in order["lines"]:
        quantity, price = line["quantity"], line["billing_price_paise"]
        rows.append(
            f'<tr><th scope="row">{escape(line["name"])} <small>{escape(line["sku_id"])}</small></th>'
            f'<td>{escape(line["pack"])}</td><td class="number">{quantity}</td>'
            f'<td class="number">{billing_amount(price)}</td>'
            f'<td class="number">{billing_amount(quantity * price)}</td></tr>'
        )
    total = billing_amount(order["order_total_paise"])
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Marico order bill · {reference[:8].upper()}</title>
  <link rel="stylesheet" href="/assets/style.css">
</head>
<body class="bill">
  <main>
    <nav class="bill-controls" aria-label="Bill actions">
      <a class="text-link" href="/#order-history">Past orders</a>
      <button type="button" class="primary" onclick="window.print()">Print or save PDF</button>
    </nav>
    <article class="card">
      <p class="bill-brand">Marico</p>
      <h1>Order bill</h1>
      <p class="muted">Simulated order · {status}</p>
      <dl class="bill-details">
        <div><dt>Retailer</dt><dd>{retailer} · {retailer_id}</dd></div>
        <div><dt>Distributor</dt><dd>{distributor}</dd></div>
        <div><dt>Confirmed</dt><dd>{confirmed}</dd></div>
        {receipt}
        <div><dt>Order reference</dt><dd class="bill-reference">{reference}</dd></div>
      </dl>
      <div class="table-wrap">
        <table class="order-table bill-table">
          <thead><tr><th scope="col">Product</th><th scope="col">Pack</th><th scope="col" class="number">Qty</th>
            <th scope="col" class="number">Unit price</th><th scope="col" class="number">Amount</th></tr></thead>
          <tbody>{"".join(rows)}</tbody>
          <tfoot><tr><th scope="row" colspan="4">Total (INR)</th><td class="number">{total}</td></tr></tfoot>
        </table>
      </div>
    </article>
  </main>
</body>
</html>"""
