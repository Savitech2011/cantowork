---
name: budget-and-expenses
description: Turn bank or card statement exports into categorised spending, a monthly budget and clear insights in Excel.
---

# Budget and expenses

Personal financial data is sensitive: keep it on this computer, don't upload it
anywhere, and don't give investment advice — organise and explain the numbers only.

## 1. Load the statements
Most banks export CSV. Load each with pandas (`run_python`), check the columns, and
normalise to: `date, description, amount, account` (spending negative, income
positive — check the bank's sign convention). PDFs: extract tables with the
`pdf-toolkit` skill.

## 2. Clean
- Parse dates with the correct day/month order (ask if ambiguous).
- Remove transfers between the user's own accounts and duplicate rows from
  overlapping exports.

## 3. Categorise
Start with keyword rules, then review the rest with the user:
```python
rules = {"Groceries": ["tesco", "aldi", "carrefour", "walmart"],
         "Transport": ["uber", "shell", "metro", "parking"],
         "Subscriptions": ["netflix", "spotify", "icloud", "adobe"],
         "Eating out": ["restaurant", "cafe", "deliveroo", "doordash"],
         "Bills": ["electric", "water", "internet", "mobile"]}
def cat(d):
    d = d.lower()
    return next((k for k, ws in rules.items() if any(w in d for w in ws)), "Other")
df["category"] = df["description"].map(cat)
```
Save the rules so next month's run is automatic. Keep "Other" under ~10% of spend.

## 4. Analyse
- Monthly totals by category (pivot table), income vs spending, savings rate.
- Recurring payments (same merchant, similar amount, monthly) — list them; forgotten
  subscriptions are the usual quick win.
- Biggest single expenses and month-on-month changes.

## 5. Budget
Propose a monthly budget per category from the 3-month average, adjusted for the
user's goals. Build an Excel workbook (see `excel-workbooks`) with sheets:
Transactions, Summary (formulas), Budget vs Actual, and a chart.

## 6. Summarise
Three to five plain observations with numbers, and let the user decide what to change.
