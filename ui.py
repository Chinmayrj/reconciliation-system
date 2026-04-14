from __future__ import annotations

import io

import streamlit as st

from main import (
    detect_report_month,
    load_bank_settlements,
    load_platform_transactions,
    parse_decimal,
    reconcile_transactions,
    reconciliation_rows_to_dicts,
)


def uploaded_file_to_text_buffer(uploaded_file) -> io.StringIO:
    content = uploaded_file.getvalue().decode("utf-8-sig")
    return io.StringIO(content)


def build_issue_counts_rows(issue_counts: dict[str, int]) -> list[dict[str, int | str]]:
    return [
        {"status": status, "count": count}
        for status, count in sorted(issue_counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def main() -> None:
    st.set_page_config(page_title="Payments Reconciliation", layout="wide")
    st.title("Payments Reconciliation")
    st.caption("Upload platform and bank CSV files, then run reconciliation.")

    with st.sidebar:
        st.subheader("Inputs")
        platform_file = st.file_uploader(
            "Platform transactions CSV",
            type="csv",
            key="platform_file",
        )
        bank_file = st.file_uploader(
            "Bank settlements CSV",
            type="csv",
            key="bank_file",
        )
        report_month = st.text_input(
            "Report month (optional)",
            placeholder="YYYY-MM",
            help="Leave empty to use the latest month found in platform transactions.",
        )
        rounding_tolerance = st.text_input(
            "Rounding tolerance",
            value="0.01",
            help="Small differences within this amount are treated as rounding differences.",
        )
        run_clicked = st.button("Run reconciliation", type="primary", use_container_width=True)

    if not run_clicked:
        st.info("Upload both files and click Run reconciliation to see the results.")
        return

    if not platform_file or not bank_file:
        st.error("Please upload both the platform transactions file and the bank settlements file.")
        return

    try:
        platform_records = load_platform_transactions(uploaded_file_to_text_buffer(platform_file))
        bank_records = load_bank_settlements(uploaded_file_to_text_buffer(bank_file))
        tolerance = parse_decimal(rounding_tolerance)
        resolved_month = detect_report_month(platform_records, report_month or None)

        results, _, summary = reconcile_transactions(
            platform_records=platform_records,
            bank_records=bank_records,
            report_month=resolved_month,
            rounding_tolerance=tolerance,
        )
    except Exception as exc:
        st.error(f"Reconciliation failed: {exc}")
        return

    st.subheader(f"Summary for {summary['report_month']}")
    metric_columns = st.columns(3)
    metric_columns[0].metric("Platform total", f"Rs. {summary['platform_total_in_report_month']}")
    metric_columns[1].metric("Bank total", f"Rs. {summary['bank_total_in_report_month']}")
    metric_columns[2].metric("Difference", f"Rs. {summary['month_total_difference']}")

    st.subheader("Issue counts")
    issue_counts_rows = build_issue_counts_rows(summary["issue_counts"])
    st.dataframe(issue_counts_rows, use_container_width=True, hide_index=True)

    st.subheader("Reconciliation results")
    results_rows = reconciliation_rows_to_dicts(results)
    status_options = sorted({row["status"] for row in results_rows})
    selected_statuses = st.multiselect(
        "Filter by status",
        options=status_options,
        default=status_options,
    )

    filtered_rows = [row for row in results_rows if row["status"] in selected_statuses]
    st.dataframe(filtered_rows, use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
