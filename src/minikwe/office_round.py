"""Additional instructions for office policies using publisher's delivery safeguards."""

RECONCILE = """Make a private checklist of the requested files, each question and each required field.
Use the exact labels and definitions in the sources. Test alternative interpretations where they
change the answer. Calculate before drafting. For each material result give the actual values,
units, time period, denominator, exclusions and how to reproduce it. Break out the requested groups
and exceptions, including zero counts. Cross-check totals by an independent calculation. Connect
each conclusion or recommendation to specific evidence and flag conflicts explicitly.
Make files useful on their own. Stay within the requested format and scope. Save one file per
call. For long reports, append complete sections. Reopen each file and check every requested item,
especially numbers or caveats present in your analysis but missing from the file. Use revise to fix
a specific passage without rewriting correct work."""

OFFICE_PROMPTS = {
    "tables": """Inventory lists SQL tables, including consistently delimited text files.
For wide tables or a compact inventory use schema with the table ID and offset 0 for exact
column names and examples. A headerless table uses col1, col2, ... in source order and keeps
every data row. Check field meanings and units against the sources before calculating.
Use SQL over the full tables for totals and comparisons. CAST numeric text as REAL.""",
    "reader": """Check inventory before using SQL. Query only the input tables it lists.
When there are none, use evidence and read to extract exact values from documents.
Calculate with those values, cite their sources and show the method in the saved work.""",
    "auditor": RECONCILE,
    "surveyor": RECONCILE
    + """
Use inventory's value counts to check category spellings, missing values and scope before filtering.
For large or high-cardinality columns, use query to inspect distinct values and ranges.""",
}
OFFICE_PROMPTS["tablesplus"] = OFFICE_PROMPTS["tables"]
OFFICE_PROMPTS["scribe"] = (
    OFFICE_PROMPTS["surveyor"]
    + """
Aim to save the first useful file by turn 10. Keep each save call under 3,000 characters.
Write a short usable first section, then append the remaining sections to TXT, MD or CSV.
Extend a DOCX with revise. Use export for data tables and workbooks instead of copying rows.
Send only one save at a time. Never repeat a successful write, append or revision."""
)


def guide_draft(wire: list[dict]) -> None:
    """Nudge only after a rejected save in the latest batch, without replaying any action."""
    rejected = set()
    for msg in reversed(wire):
        if msg["role"] == "tool":
            if msg["content"].startswith("Saved "):
                return
            if msg["content"].startswith("Invalid JSON."):
                rejected.add(msg["tool_call_id"])
        if msg["role"] == "assistant":
            if any(
                c["id"] in rejected and c["function"]["name"] in ("write", "append", "export", "revise")
                for c in msg.get("tool_calls", [])
            ):
                wire.append(
                    {
                        "role": "user",
                        "content": "The last save had invalid JSON and did not execute. Make one smaller valid call under 1,000 characters. Save a short first section for a new file, or add only the missing part to an existing one. Never repeat completed edits. For data tables use a concise export query.",
                    }
                )
            return
