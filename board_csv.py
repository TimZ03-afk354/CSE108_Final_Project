import csv
from io import StringIO

from game import COLUMNS, ROWS, RuleError, clean_board, clean_question, clean_text, require

POINTS = [str(200 * n) for n in range(1, ROWS + 1)]


def parse_board_csv(text):
    require(isinstance(text, str) and text.strip(), "Choose a CSV file with at least one question.")
    require(len(text.encode("utf-8", errors="replace")) <= 65536, "Choose a CSV file up to 64 KB.")
    reader = csv.reader(StringIO(text.removeprefix("\ufeff"), newline=""), strict=True, skipinitialspace=True)
    names = None
    rows = {}
    final = {}
    try:
        for fields in reader:
            row = [field.strip() for field in fields]
            if not any(row):
                continue
            if names is None:
                require([value.casefold() for value in row[:2]] == ["points", "type"],
                        "Start with Points, Type, then your category names across the top.")
                names = row[2:]
                require(1 <= len(names) <= COLUMNS and any(names), "Add one to five category headers.")
                used = [clean_text(name, "category name", 50).casefold() for name in names if name]
                require(len(used) == len(set(used)), "Each category needs a different name.")
                continue
            require(len(row) >= 2, "Include both the point value and row type.")
            points, kind = row[0].casefold(), row[1].casefold()
            cells = row[2:]
            if points == "final":
                require(kind in ("category", "question", "answer"), "Use Category, Question or Answer for Final.")
                require(kind not in final, f"Duplicate final {kind} row.")
                require(not any(cells[1:]), "Put the final round entry in column C only.")
                final[kind] = cells[0] if cells else ""
                continue
            require(points in POINTS, "Use 200, 400, 600, 800 or 1000 points, or Final.")
            require(kind in ("question", "answer"), "Use Question or Answer in the Type column.")
            require(len(cells) <= len(names), "Extra columns. Put text containing commas in double quotes.")
            pair = rows.setdefault(points, {})
            require(kind not in pair, f"Duplicate {points}-point {kind} row.")
            pair[kind] = cells + [""] * (len(names) - len(cells))
    except csv.Error as error:
        raise RuleError(f"Line {reader.line_num}: Check the CSV quotation marks.") from error
    except RuleError as error:
        raise RuleError(f"Line {reader.line_num}: {error}") from error

    clues = {}
    for points, pair in rows.items():
        require(len(pair) == 2, f"Include both Question and Answer rows for {points} points.")
        for col, (question, answer) in enumerate(zip(pair["question"], pair["answer"])):
            if not question and not answer:
                continue
            name = names[col]
            require(name, f"Add a category header in column {chr(67 + col)}.")
            try:
                clues[f"{col}-{POINTS.index(points)}"] = clean_question(dict(question=question, answer=answer))
            except RuleError as error:
                raise RuleError(f"{name}, {points} points: {error}") from error

    require(clues, "Include at least one regular question and answer in the CSV.")
    if any(final.values()):
        require(final.get("question") and final.get("answer"), "Enter both a final question and answer.")
        final["category"] = final.get("category") or "Final"
    else:
        final = None
    return clean_board(dict(categories=names + [""] * (COLUMNS - len(names)), clues=clues, final=final))
