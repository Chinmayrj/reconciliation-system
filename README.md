# Payments Reconciliation System

A small Python project for reconciling platform payment transactions against bank settlement data.

It includes:
- a CLI script for running reconciliation on CSV files
- a simple Streamlit UI for uploading files and reviewing results
- issue classification for common reconciliation problems like timing differences, duplicates, missing records, and refund anomalies

## Features

- Loads platform transactions and bank settlements from CSV
- Cleans and validates timestamps and numeric amounts
- Reconciles records using `txn_id` and `type`
- Flags records with statuses such as:
  - `matched`
  - `timing_issue`
  - `rounding_difference`
  - `duplicate_in_bank`
  - `missing_in_bank`
  - `bank_only`
  - `refund_without_original`
  - `amount_mismatch`
- Generates summary totals and issue counts
- Exports detailed output files for investigation
- Provides a Streamlit UI with upload, summary, and status filtering

## Project Files

- [main.py](./main.py) - CLI reconciliation script and core reconciliation logic
- [ui.py](./ui.py) - Streamlit app
- [requirements.txt](./requirements.txt) - Python dependencies for the UI

## Input Files

Expected CSV structure:

### Platform transactions

Required columns:
- `txn_id`
- `payment_intent_id`
- `amount`
- `txn_timestamp`
- `type`
- `status`

### Bank settlements

Required columns:
- `settlement_id`
- `txn_id`
- `amount`
- `settlement_timestamp`
- `type`
- `batch_id`

## How To Run

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

If you only want to use the CLI script, Python standard library is enough and `streamlit` is not required.

### 2. Run the CLI version

```bash
python main.py
```

Optional arguments:

```bash
python main.py --platform-file platform_transactions.csv --bank-file bank_settlements.csv --report-month 2026-03 --output-dir reconciliation_output --rounding-tolerance 0.01
```

## CLI Output

The CLI writes files into `reconciliation_output/`:

- `summary.json`
- `reconciliation_report.csv`
- `duplicates.csv`
- `timing_issues.csv`
- `missing_in_bank.csv`
- `bank_only.csv`
- `refunds_without_original.csv`
- `rounding_differences.csv`
- `amount_mismatches.csv`

It also prints a console summary with:
- platform total
- bank total
- month difference
- rounding difference total
- issue counts

## Run The UI

```bash
streamlit run ui.py
```

The UI allows you to:
- upload platform and bank CSV files
- optionally set a report month
- configure rounding tolerance
- run reconciliation with a button
- view summary totals
- see issue counts
- filter the full reconciliation table by status

## Reconciliation Logic

The script compares platform transactions with bank settlements using `txn_id` and `type`.

Examples of how records are classified:

- `matched`: same transaction exists in both datasets with the same amount
- `timing_issue`: transaction is in the report month but settlement appears in the next month
- `rounding_difference`: small amount difference within the configured tolerance
- `duplicate_in_bank`: more than one matching settlement is found in bank data
- `missing_in_bank`: platform transaction has no matching bank record
- `bank_only`: bank transaction exists without a matching platform record
- `refund_without_original`: refund appears in bank data but no original platform payment is found
- `amount_mismatch`: amount difference is larger than the allowed rounding tolerance

## Example Workflow

1. Prepare the two CSV files.
2. Run `python main.py` or start the UI with `streamlit run ui.py`.
3. Review the totals and issue counts.
4. Filter the report to inspect specific issue types.
5. Use the exported CSV files for investigation or sharing with operations/finance teams.

## Notes

- Amounts are handled with decimal precision.
- Timestamps are parsed from common formats such as `MM/DD/YYYY HH:MM`.
- The default report month is the latest month found in platform transaction data.
