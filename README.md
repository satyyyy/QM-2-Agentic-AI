# Contribution Monitor

A Streamlit decision-support dashboard for e-commerce contribution, operational diagnostics, and profit-target planning. It starts without data; upload a compatible CSV using the dashboard.

## Run locally

Use **Python 3.13** (verified with 3.13.2). Run from the project directory.

**Windows PowerShell** — create the environment only if it does not already exist:

```powershell
py -3.13 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

**macOS/Linux**:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

Open [http://127.0.0.1:8501](http://127.0.0.1:8501). All dependencies are installed inside the project environment. No API keys or external data services are needed.

## CSV contract

Use a comma-separated UTF-8 file up to 20 MB, with a single row per order and these case-sensitive headers (order does not matter):

| Required column | Meaning |
| --- | --- |
| `Order_ID` | Unique non-blank order identifier |
| `Order_Date` | Order date, YYYY-MM-DD |
| `Units` | Positive whole number of units |
| `Gross_Sales_INR` | Order sales before discounts |
| `Net_Sales_INR` | Order sales after discounts **before refunds**; cannot exceed gross sales |
| `Unit_Cost_INR` | Product cost per unit |
| `Delivery_Cost_INR` | Outbound delivery cost per order |
| `Return_Handling_Cost_INR` | Recorded handling cost per row; use zero when none |
| `Returned` | Yes/No, True/False or 1/0; returned orders are assumed fully refunded |

All required financial amounts must be finite, non-negative numbers in INR, without currency symbols or grouping separators. Duplicate order identifiers or invalid required data are rejected rather than silently changing totals. Optional grouping columns are `Category`, `Campaign`, `City`, `Product`, and `Sales_Channel`. Optional operations fields are `Customer_Rating` (1–5), `Promised_Delivery_Hours`, `Actual_Delivery_Hours`, and `Return_Reason`. Optional reconciliation fields are `Contribution_Profit_INR`, `Discount_Pct` (0–100), and `List_Price_INR`. Blank or invalid optional numbers are excluded, not set to zero. Extra columns are ignored.

## Interpret the dashboard

- Contribution = gross sales − discounts − refunds − product cost − delivery − handling. Discount equals gross less booked sales; returned revenue is reversed once. Costs are retained on historical returns. No overhead or unobserved costs are inferred.
- Margin divides contribution by realized revenue, not gross sales. On-time delivery and ratings use only available valid observations. See Methodology for coverage and source reconciliation.
- Scenarios keep order volume and mix fixed. Prevented returns are a representative share of observed returns. The refund is computed from the new booked price, so pricing and return effects are combined without double-counting. Implementation cost and demand response are not estimated.
- Goal seeking checks the full-cap combination, a provable maximum under this monotone model, and proposes the smallest common fraction of the limits along a balanced path. It does not optimize real-world implementation cost. Pilot changes before scaling; observed associations are not causal estimates.

## Deploy later to Streamlit Community Cloud

1. Publish the application source, this documentation, the dependency list and Streamlit config to the intended GitHub repository. Do not include any datasets, secrets or the virtual environment.
2. In [Streamlit Community Cloud](https://share.streamlit.io/), create an app from the intended repository and branch, and set the entry point to `app.py`.
3. In Advanced settings, choose **Python 3.13**. No app secrets are needed.
4. After deployment, open the URL, confirm the upload screen has no preloaded data, and check with a compatible non-confidential file.

Files are handled in session memory with no app-level shared cache or persistence. The dashboard only displays aggregates, but users should not upload personal or confidential data to a public instance.
