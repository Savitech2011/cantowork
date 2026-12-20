---
name: invoices
description: Create professional, numbered PDF invoices and quotes, and track which are paid or overdue.
---

# Invoices

## Information needed
Seller details (name, address, tax/VAT number, payment details), client details,
invoice number, issue date, due date (e.g. 14 or 30 days), line items (description,
quantity, unit price), tax rate, currency, and payment terms. Save the seller details
once (ask the user) in a JSON file in their documents so future invoices reuse them.

## Numbering
Sequential and never reused: e.g. `2026-0042`. Keep a register (`invoices.xlsx` or CSV)
with: number, client, issue date, due date, total, currency, status, paid date.
Read the register to get the next number.

## Build the PDF (`run_python`)
Generate HTML with a clean layout and convert it, or draw with reportlab:
- Header: seller name/logo, "INVOICE", number and dates.
- Bill-to block.
- Items table: description · qty · unit price · line total.
- Subtotal, tax (rate and amount), **total due** in bold with currency.
- Payment instructions and terms; a polite note.
Do all money maths with `decimal.Decimal` and round to 2 places per line — never
floats.

## Quotes
Same layout titled "QUOTE" with a validity date instead of a due date, numbered in
their own series (`Q-2026-0007`).

## Tracking
- Overdue = status unpaid and due date passed. List them with days overdue.
- Offer to draft a friendly reminder email (see `write-emails`) — sending only after
  the user approves.
- Mark paid with the date when the user confirms payment.

Check the PDF (open it, or render a page and look) before handing it over, and file
it as `<number>_<client>.pdf`.
