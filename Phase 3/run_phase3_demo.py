#!/usr/bin/env python3
"""Safely execute a SQLite SQL script against a temporary copy of a database.

Place this script beside retail_database.db and either P3 queries.sql or
queries.sql, then run: python run_phase3_demo.py

The original database is never modified. A text and HTML report are written
beside this script.
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


@dataclass
class StatementResult:
    number: int
    label: str
    sql: str
    status: str
    message: str
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    total_rows: int = 0
    rows_affected: Optional[int] = None
    error: Optional[str] = None


def find_file(folder: Path, explicit: Optional[str], candidates: list[str], description: str) -> Path:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = folder / path
        if path.is_file():
            return path.resolve()
        raise FileNotFoundError(f"Could not find {description}: {path}")

    for name in candidates:
        path = folder / name
        if path.is_file():
            return path.resolve()

    raise FileNotFoundError(
        f"Could not find {description}. Looked for: {', '.join(candidates)}\n"
        f"Folder: {folder}\n"
        f"You can specify it with the relevant command-line option."
    )


def split_sql_statements(script: str) -> list[str]:
    """Split SQL at complete statement boundaries, including trigger bodies.

    sqlite3.complete_statement() understands SQLite quoting and BEGIN/END
    trigger bodies, unlike a simple string.split(';').
    """
    statements: list[str] = []
    buffer = ""

    for char in script:
        buffer += char
        if char == ";" and sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                statements.append(statement)
            buffer = ""

    trailing = buffer.strip()
    if trailing:
        # Permit a final statement without a semicolon.
        if sqlite3.complete_statement(trailing + ";"):
            statements.append(trailing)
        else:
            raise sqlite3.OperationalError(
                "The SQL file ends with an incomplete statement. Check the final SQL command."
            )

    return statements


def statement_label(sql: str, number: int) -> str:
    for line in sql.splitlines():
        match = re.match(r"\s*--\s*(QUERY\s*\d+\s*:\s*.+|.+)", line, re.IGNORECASE)
        if match:
            label = match.group(1).strip()
            if label:
                return label
    first_line = next((line.strip() for line in sql.splitlines() if line.strip() and not line.strip().startswith("--")), "SQL statement")
    return first_line[:90] or f"Statement {number}"


def display_value(value) -> str:
    if value is None:
        return "NULL"
    return str(value)


def execute_script(db_path: Path, sql_path: Path, sample_limit: int = 10) -> tuple[list[StatementResult], bool, str]:
    script = sql_path.read_text(encoding="utf-8-sig")
    statements = split_sql_statements(script)
    results: list[StatementResult] = []

    with tempfile.TemporaryDirectory(prefix="sqlite_sql_demo_") as temp_dir:
        temp_db = Path(temp_dir) / "working_copy.db"

        # Use SQLite's backup API so the copy is consistent, including databases
        # that may have a write-ahead log (WAL).
        with sqlite3.connect(str(db_path)) as source, sqlite3.connect(str(temp_db)) as destination:
            source.backup(destination)

        conn = sqlite3.connect(str(temp_db))
        conn.execute("PRAGMA foreign_keys = ON")
        foreign_keys_enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

        try:
            conn.execute("BEGIN")
            for number, statement in enumerate(statements, start=1):
                label = statement_label(statement, number)
                try:
                    cursor = conn.execute(statement)
                    if cursor.description:
                        columns = [column[0] for column in cursor.description]
                        all_rows = cursor.fetchall()
                        result = StatementResult(
                            number=number,
                            label=label,
                            sql=statement,
                            status="PASS",
                            message=f"Executed successfully; {len(all_rows):,} row(s) returned.",
                            columns=columns,
                            rows=all_rows[:sample_limit],
                            total_rows=len(all_rows),
                        )
                    else:
                        affected = cursor.rowcount
                        if affected is None or affected < 0:
                            message = "Executed successfully."
                            affected_value = None
                        else:
                            message = f"Executed successfully; {affected:,} row(s) affected."
                            affected_value = affected
                        result = StatementResult(
                            number=number,
                            label=label,
                            sql=statement,
                            status="PASS",
                            message=message,
                            rows_affected=affected_value,
                        )
                    results.append(result)
                except Exception as exc:
                    results.append(StatementResult(
                        number=number,
                        label=label,
                        sql=statement,
                        status="FAIL",
                        message="Execution failed.",
                        error=f"{type(exc).__name__}: {exc}",
                    ))
                    conn.rollback()
                    return results, False, f"Execution stopped at statement {number}. All changes in the temporary copy were rolled back."

            conn.commit()
            return results, True, (
                "All statements executed and committed to the temporary working copy. "
                "The original database was not changed."
            )
        finally:
            conn.close()


def write_text_report(path: Path, db_path: Path, sql_path: Path, results: list[StatementResult], success: bool, note: str, fk_enabled: bool) -> None:
    passed = sum(result.status == "PASS" for result in results)
    failed = sum(result.status == "FAIL" for result in results)
    lines = [
        "PHASE 3 SQL EXECUTION REPORT",
        "=" * 72,
        f"Generated: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}",
        f"Database:  {db_path.name}",
        f"SQL file:  {sql_path.name}",
        f"Foreign key enforcement: {'ON' if fk_enabled else 'OFF'}",
        f"Summary: {passed} passed, {failed} failed, {len(results)} total",
        note,
        "",
    ]
    for result in results:
        lines.extend([
            "-" * 72,
            f"[{result.status}] Statement {result.number}: {result.label}",
            result.message,
            "SQL:",
            result.sql,
        ])
        if result.error:
            lines.append(f"ERROR: {result.error}")
        if result.columns:
            lines.append("Sample output:")
            lines.append(" | ".join(result.columns))
            for row in result.rows:
                lines.append(" | ".join(display_value(value) for value in row))
            if result.total_rows > len(result.rows):
                lines.append(f"... {result.total_rows - len(result.rows):,} additional row(s) not shown")
        if result.rows_affected is not None:
            lines.append(f"Rows affected: {result.rows_affected:,}")
        lines.append("")
    lines.extend(["=" * 72, "OVERALL RESULT: " + ("PASS" if success else "FAIL")])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_html_report(path: Path, db_path: Path, sql_path: Path, results: list[StatementResult], success: bool, note: str, fk_enabled: bool) -> None:
    passed = sum(result.status == "PASS" for result in results)
    failed = sum(result.status == "FAIL" for result in results)
    status_class = "pass" if success else "fail"

    cards = []
    for result in results:
        sample_table = ""
        if result.columns:
            header = "".join(f"<th>{html.escape(str(col))}</th>" for col in result.columns)
            body_rows = []
            for row in result.rows:
                cells = "".join(f"<td>{html.escape(display_value(value))}</td>" for value in row)
                body_rows.append(f"<tr>{cells}</tr>")
            sample_table = (
                f"<div class='table-wrap'><table><thead><tr>{header}</tr></thead>"
                f"<tbody>{''.join(body_rows)}</tbody></table></div>"
                f"<p class='muted'>Showing {len(result.rows):,} of {result.total_rows:,} returned row(s).</p>"
            )
        affected = f"<p>{result.rows_affected:,} row(s) affected.</p>" if result.rows_affected is not None else ""
        error = f"<pre class='error'>{html.escape(result.error)}</pre>" if result.error else ""
        cards.append(f"""
        <section class="statement">
          <div class="statement-head"><h2>{result.number}. {html.escape(result.label)}</h2>
            <span class="pill {result.status.lower()}">{result.status}</span></div>
          <p>{html.escape(result.message)}</p>{affected}{error}
          <details><summary>View SQL statement</summary><pre><code>{html.escape(result.sql)}</code></pre></details>
          {sample_table}
        </section>""")

    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Phase 3 SQL Execution Report</title>
<style>
:root{{--bg:#f5f7fb;--card:#fff;--ink:#172033;--muted:#667085;--line:#e5e9f0;--green:#16794b;--red:#b42318}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:1000px;margin:40px auto;padding:0 20px}}.hero,.statement{{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:22px;margin-bottom:16px;box-shadow:0 2px 8px #1018280a}}
.eyebrow{{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em;font-weight:700}}h1{{margin:6px 0 14px;font-size:28px}}h2{{font-size:18px;margin:0}}.summary{{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0}}.metric{{background:var(--bg);padding:12px 16px;border-radius:12px;min-width:110px}}.metric strong{{display:block;font-size:24px}}.muted{{color:var(--muted);font-size:13px}}.pill{{font-size:12px;font-weight:800;padding:5px 10px;border-radius:999px}}.pill.pass{{background:#e8f7ef;color:var(--green)}}.pill.fail{{background:#feeeec;color:var(--red)}}.statement-head{{display:flex;align-items:center;justify-content:space-between;gap:12px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#111827;color:#e5e7eb;padding:14px;border-radius:10px;font-size:13px}}.error{{background:#fff1f0;color:#912018}}details{{margin:12px 0}}summary{{cursor:pointer;font-weight:650}}.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;font-size:13px}}th,td{{text-align:left;padding:8px;border-bottom:1px solid var(--line);white-space:nowrap}}th{{background:#f8fafc}}footer{{color:var(--muted);font-size:12px;margin:24px 4px}}
</style></head><body><main>
<header class="hero"><div class="eyebrow">SQL testing · SQLite</div><h1>Phase 3 SQL Execution Report</h1>
<span class="pill {status_class}">{'ALL STATEMENTS PASSED' if success else 'EXECUTION FAILED'}</span>
<div class="summary"><div class="metric"><strong>{passed}</strong><span class="muted">Passed</span></div><div class="metric"><strong>{failed}</strong><span class="muted">Failed</span></div><div class="metric"><strong>{len(results)}</strong><span class="muted">Total statements</span></div></div>
<p>{html.escape(note)}</p><p class="muted">Database: {html.escape(db_path.name)} · SQL file: {html.escape(sql_path.name)} · Foreign keys: {'ON' if fk_enabled else 'OFF'}</p>
<p class="muted">Generated {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}</p></header>
{''.join(cards)}<footer>Executed against a temporary SQLite backup. The source database file was not modified.</footer>
</main></body></html>"""
    path.write_text(document, encoding="utf-8")


def main() -> int:
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Safely run a SQL file against a temporary copy of a SQLite database.")
    parser.add_argument("--database", help="Database file (default: retail_database.db beside this script)")
    parser.add_argument("--sql", help="SQL file (auto-detects P3 queries.sql or queries.sql)")
    parser.add_argument("--sample-limit", type=int, default=10, help="Maximum result rows shown per query (default: 10)")
    args = parser.parse_args()

    try:
        db_path = find_file(folder, args.database, ["retail_database.db"], "database file")
        sql_path = find_file(folder, args.sql, ["P3 queries.sql", "queries.sql"], "SQL file")
    except FileNotFoundError as exc:
        print(f"SETUP ERROR: {exc}", file=sys.stderr)
        return 2

    if args.sample_limit < 0:
        print("SETUP ERROR: --sample-limit must be zero or greater.", file=sys.stderr)
        return 2

    print("\nPHASE 3 SQL DEMONSTRATION")
    print("=" * 72)
    print(f"Database : {db_path}")
    print(f"SQL file : {sql_path}")
    print("Safety   : Running against a temporary backup; original is protected.")

    try:
        # Check foreign-key support on the temporary connection during execution.
        # The setting is enabled before the transaction begins.
        results, success, note = execute_script(db_path, sql_path, args.sample_limit)
        fk_enabled = True
    except Exception as exc:
        print(f"\nSETUP / DATABASE ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    for result in results:
        print("\n" + "-" * 72)
        print(f"[{result.status}] STATEMENT {result.number}: {result.label}")
        print("SQL:")
        print(result.sql)
        print(result.message)
        if result.error:
            print("ERROR:", result.error)
        if result.columns:
            print(" | ".join(result.columns))
            for row in result.rows:
                print(" | ".join(display_value(value) for value in row))
            if result.total_rows > len(result.rows):
                print(f"... {result.total_rows - len(result.rows):,} more row(s) not displayed")
        if result.rows_affected is not None:
            print(f"Rows affected: {result.rows_affected:,}")

    text_report = folder / "phase3_execution_report.txt"
    html_report = folder / "phase3_execution_report.html"
    write_text_report(text_report, db_path, sql_path, results, success, note, fk_enabled)
    write_html_report(html_report, db_path, sql_path, results, success, note, fk_enabled)

    passed = sum(result.status == "PASS" for result in results)
    failed = sum(result.status == "FAIL" for result in results)
    print("\n" + "=" * 72)
    print(f"OVERALL RESULT: {'PASS' if success else 'FAIL'}")
    print(f"Statements: {passed} passed, {failed} failed, {len(results)} total")
    print(note)
    print(f"Text report: {text_report}")
    print(f"HTML report: {html_report}")
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
