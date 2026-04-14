from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import TextIOBase
from pathlib import Path
from typing import Iterable


TWOPLACES = Decimal("0.01")


@dataclass
class TransactionRecord:
    source: str
    txn_id: str
    amount: Decimal
    timestamp: datetime
    txn_type: str
    raw: dict
    payment_intent_id: str | None = None
    settlement_id: str | None = None
    batch_id: str | None = None


@dataclass
class ReconciliationRow:
    record_origin: str
    txn_id: str
    txn_type: str
    platform_amount: str
    bank_amount: str
    amount_difference: str
    platform_timestamp: str
    bank_timestamp: str
    settlement_id: str
    batch_id: str
    status: str
    notes: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile platform transactions against bank settlements."
    )
    parser.add_argument(
        "--platform-file",
        default="platform_transactions.csv",
        help="Path to the platform transactions CSV.",
    )
    parser.add_argument(
        "--bank-file",
        default="bank_settlements.csv",
        help="Path to the bank settlements CSV.",
    )
    parser.add_argument(
        "--report-month",
        help="Month to reconcile in YYYY-MM format. Defaults to the latest month in platform data.",
    )
    parser.add_argument(
        "--output-dir",
        default="reconciliation_output",
        help="Directory where output files will be written.",
    )
    parser.add_argument(
        "--rounding-tolerance",
        default="0.01",
        help="Amount difference treated as a small rounding issue.",
    )
    return parser.parse_args()


def parse_decimal(value: str) -> Decimal:
    cleaned = (value or "").strip().replace(",", "")
    try:
        return Decimal(cleaned).quantize(TWOPLACES, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric amount: {value!r}") from exc


def parse_timestamp(value: str) -> datetime:
    cleaned = (value or "").strip()
    for fmt in ("%m/%d/%Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    raise ValueError(f"Unsupported timestamp format: {value!r}")


def month_key(value: datetime) -> str:
    return value.strftime("%Y-%m")


def format_decimal(value: Decimal | None) -> str:
    if value is None:
        return ""
    return f"{value.quantize(TWOPLACES, rounding=ROUND_HALF_UP):.2f}"


def _read_csv_rows(source: Path | TextIOBase) -> list[dict[str, str]]:
    if isinstance(source, Path):
        with source.open("r", newline="", encoding="utf-8-sig") as handle:
            return list(csv.DictReader(handle))

    source.seek(0)
    return list(csv.DictReader(source))


def load_platform_transactions(source: Path | TextIOBase) -> list[TransactionRecord]:
    records: list[TransactionRecord] = []
    for row in _read_csv_rows(source):
        records.append(
            TransactionRecord(
                source="platform",
                txn_id=row["txn_id"].strip(),
                amount=parse_decimal(row["amount"]),
                timestamp=parse_timestamp(row["txn_timestamp"]),
                txn_type=row["type"].strip().lower(),
                raw=row,
                payment_intent_id=row.get("payment_intent_id", "").strip() or None,
            )
        )
    return records


def load_bank_settlements(source: Path | TextIOBase) -> list[TransactionRecord]:
    records: list[TransactionRecord] = []
    for row in _read_csv_rows(source):
        records.append(
            TransactionRecord(
                source="bank",
                txn_id=row["txn_id"].strip(),
                amount=parse_decimal(row["amount"]),
                timestamp=parse_timestamp(row["settlement_timestamp"]),
                txn_type=row["type"].strip().lower(),
                raw=row,
                settlement_id=row.get("settlement_id", "").strip() or None,
                batch_id=row.get("batch_id", "").strip() or None,
            )
        )
    return records


def group_by_txn_and_type(
    records: Iterable[TransactionRecord],
) -> dict[tuple[str, str], list[TransactionRecord]]:
    grouped: dict[tuple[str, str], list[TransactionRecord]] = defaultdict(list)
    for record in records:
        grouped[(record.txn_id, record.txn_type)].append(record)
    return grouped


def duplicate_group(records: list[TransactionRecord]) -> bool:
    return len(records) > 1


def detect_report_month(
    platform_records: list[TransactionRecord], report_month: str | None
) -> str:
    if report_month:
        datetime.strptime(report_month, "%Y-%m")
        return report_month

    if not platform_records:
        raise ValueError("No platform transactions were found.")

    return max(month_key(record.timestamp) for record in platform_records)


def build_row(
    *,
    record_origin: str,
    txn_id: str,
    txn_type: str,
    platform_record: TransactionRecord | None,
    bank_record: TransactionRecord | None,
    status: str,
    notes: str,
) -> ReconciliationRow:
    platform_amount = platform_record.amount if platform_record else None
    bank_amount = bank_record.amount if bank_record else None
    difference = None
    if platform_amount is not None and bank_amount is not None:
        difference = bank_amount - platform_amount

    return ReconciliationRow(
        record_origin=record_origin,
        txn_id=txn_id,
        txn_type=txn_type,
        platform_amount=format_decimal(platform_amount),
        bank_amount=format_decimal(bank_amount),
        amount_difference=format_decimal(difference),
        platform_timestamp=platform_record.timestamp.isoformat(sep=" ") if platform_record else "",
        bank_timestamp=bank_record.timestamp.isoformat(sep=" ") if bank_record else "",
        settlement_id=bank_record.settlement_id or "" if bank_record else "",
        batch_id=bank_record.batch_id or "" if bank_record else "",
        status=status,
        notes=notes,
    )


def reconcile_transactions(
    platform_records: list[TransactionRecord],
    bank_records: list[TransactionRecord],
    report_month: str,
    rounding_tolerance: Decimal,
) -> tuple[list[ReconciliationRow], dict[str, list[ReconciliationRow]], dict]:
    bank_groups = group_by_txn_and_type(bank_records)
    used_bank_keys: set[tuple[str, str]] = set()

    results: list[ReconciliationRow] = []
    issue_buckets: dict[str, list[ReconciliationRow]] = defaultdict(list)

    for platform_record in platform_records:
        key = (platform_record.txn_id, platform_record.txn_type)
        matching_bank_records = bank_groups.get(key, [])

        if not matching_bank_records:
            row = build_row(
                record_origin="platform",
                txn_id=platform_record.txn_id,
                txn_type=platform_record.txn_type,
                platform_record=platform_record,
                bank_record=None,
                status="missing_in_bank",
                notes="No bank settlement found for this platform transaction.",
            )
        elif duplicate_group(matching_bank_records):
            used_bank_keys.add(key)
            settlement_ids = ", ".join(
                record.settlement_id or "unknown" for record in matching_bank_records
            )
            row = build_row(
                record_origin="platform",
                txn_id=platform_record.txn_id,
                txn_type=platform_record.txn_type,
                platform_record=platform_record,
                bank_record=matching_bank_records[0],
                status="duplicate_in_bank",
                notes=f"Multiple bank entries found: {settlement_ids}.",
            )
        else:
            bank_record = matching_bank_records[0]
            used_bank_keys.add(key)
            amount_diff = (bank_record.amount - platform_record.amount).copy_abs()
            txn_month = month_key(platform_record.timestamp)
            settlement_month = month_key(bank_record.timestamp)

            # Month-end transactions can legitimately settle in the next reporting cycle.
            if txn_month == report_month and settlement_month > report_month:
                status = "timing_issue"
                notes = (
                    "Transaction is in the reporting month, but it settled in a later month."
                )
            elif amount_diff == Decimal("0.00"):
                status = "matched"
                notes = "Platform and bank records match."
            elif amount_diff <= rounding_tolerance:
                status = "rounding_difference"
                notes = (
                    f"Small amount difference of {format_decimal(bank_record.amount - platform_record.amount)} "
                    "is within the rounding tolerance."
                )
            else:
                status = "amount_mismatch"
                notes = (
                    f"Amount difference of {format_decimal(bank_record.amount - platform_record.amount)} "
                    "exceeds the rounding tolerance."
                )

            row = build_row(
                record_origin="platform",
                txn_id=platform_record.txn_id,
                txn_type=platform_record.txn_type,
                platform_record=platform_record,
                bank_record=bank_record,
                status=status,
                notes=notes,
            )

        results.append(row)
        issue_buckets[row.status].append(row)

    platform_payment_ids = {
        record.txn_id for record in platform_records if record.txn_type == "payment"
    }

    for key, bank_group in bank_groups.items():
        if key in used_bank_keys:
            continue

        for bank_record in bank_group:
            # Refunds with no corresponding payment are usually higher priority to investigate.
            if bank_record.txn_type == "refund" and bank_record.txn_id not in platform_payment_ids:
                status = "refund_without_original"
                notes = "Refund exists in bank data but no original platform payment was found."
            else:
                status = "bank_only"
                notes = "Bank settlement exists without a corresponding platform transaction."

            row = build_row(
                record_origin="bank",
                txn_id=bank_record.txn_id,
                txn_type=bank_record.txn_type,
                platform_record=None,
                bank_record=bank_record,
                status=status,
                notes=notes,
            )
            results.append(row)
            issue_buckets[status].append(row)

    summary = build_summary(
        platform_records=platform_records,
        bank_records=bank_records,
        results=results,
        issue_buckets=issue_buckets,
        report_month=report_month,
        rounding_tolerance=rounding_tolerance,
    )
    return results, issue_buckets, summary


def build_summary(
    *,
    platform_records: list[TransactionRecord],
    bank_records: list[TransactionRecord],
    results: list[ReconciliationRow],
    issue_buckets: dict[str, list[ReconciliationRow]],
    report_month: str,
    rounding_tolerance: Decimal,
) -> dict:
    # The month summary intentionally uses each dataset's own event date:
    # platform transaction date vs. bank settlement date.
    platform_month_records = [
        record for record in platform_records if month_key(record.timestamp) == report_month
    ]
    bank_month_records = [
        record for record in bank_records if month_key(record.timestamp) == report_month
    ]

    platform_total = sum((record.amount for record in platform_month_records), Decimal("0.00"))
    bank_total = sum((record.amount for record in bank_month_records), Decimal("0.00"))

    rounding_difference_total = sum(
        (
            Decimal(row.amount_difference)
            for row in issue_buckets.get("rounding_difference", [])
            if row.amount_difference
        ),
        Decimal("0.00"),
    )

    counts = Counter(row.status for row in results)
    return {
        "report_month": report_month,
        "rounding_tolerance": format_decimal(rounding_tolerance),
        "platform_transaction_count": len(platform_records),
        "bank_settlement_count": len(bank_records),
        "platform_total_in_report_month": format_decimal(platform_total),
        "bank_total_in_report_month": format_decimal(bank_total),
        "month_total_difference": format_decimal(bank_total - platform_total),
        "rounding_difference_total": format_decimal(rounding_difference_total),
        "issue_counts": dict(sorted(counts.items())),
    }


def write_csv(path: Path, rows: Iterable[dict]) -> None:
    rows = list(rows)
    if not rows:
        return

    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_outputs(
    output_dir: Path,
    results: list[ReconciliationRow],
    issue_buckets: dict[str, list[ReconciliationRow]],
    summary: dict,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    result_rows = [asdict(row) for row in results]
    write_csv(output_dir / "reconciliation_report.csv", result_rows)

    special_files = {
        "duplicate_in_bank": "duplicates.csv",
        "timing_issue": "timing_issues.csv",
        "missing_in_bank": "missing_in_bank.csv",
        "bank_only": "bank_only.csv",
        "refund_without_original": "refunds_without_original.csv",
        "rounding_difference": "rounding_differences.csv",
        "amount_mismatch": "amount_mismatches.csv",
    }

    for status, filename in special_files.items():
        rows = [asdict(row) for row in issue_buckets.get(status, [])]
        if rows:
            write_csv(output_dir / filename, rows)

    with (output_dir / "summary.json").open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)


def reconciliation_rows_to_dicts(results: list[ReconciliationRow]) -> list[dict]:
    return [asdict(row) for row in results]


def print_summary(summary: dict, output_dir: Path) -> None:
    print(f"Reconciliation month: {summary['report_month']}")
    print(f"Platform total: Rs. {summary['platform_total_in_report_month']}")
    print(f"Bank total: Rs. {summary['bank_total_in_report_month']}")
    print(f"Difference: Rs. {summary['month_total_difference']}")
    print(f"Rounding difference total: Rs. {summary['rounding_difference_total']}")
    print("Issue counts:")
    for status, count in summary["issue_counts"].items():
        print(f"  - {status}: {count}")
    print(f"Output written to: {output_dir.resolve()}")


def main() -> None:
    args = parse_args()

    platform_path = Path(args.platform_file)
    bank_path = Path(args.bank_file)
    output_dir = Path(args.output_dir)
    rounding_tolerance = parse_decimal(args.rounding_tolerance)

    platform_records = load_platform_transactions(platform_path)
    bank_records = load_bank_settlements(bank_path)
    report_month = detect_report_month(platform_records, args.report_month)

    results, issue_buckets, summary = reconcile_transactions(
        platform_records=platform_records,
        bank_records=bank_records,
        report_month=report_month,
        rounding_tolerance=rounding_tolerance,
    )
    write_outputs(output_dir, results, issue_buckets, summary)
    print_summary(summary, output_dir)


if __name__ == "__main__":
    main()
