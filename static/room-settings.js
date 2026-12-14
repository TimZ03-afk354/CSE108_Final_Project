"use strict";

function showBoardPreview(imported, title, apply) {
    const preview = $("csvDialog");
    setText("csvTitle", title);
    setText("cancelCsv", apply ? "Cancel" : "Close");
    show("csvNotice", !!apply);
    show("applyCsv", !!apply);
    const rows = Object.entries(imported.clues).sort();
    const count = rows.length;
    const final = imported.final ? "custom final" : "random final";
    setText("csvSummary", `${count} ${count === 1 ? "question" : "questions"} · ${final}`);
    const list = $("csvPreview");
    list.replaceChildren();
    function addClue(title, clue) {
        const row = document.createElement("li");
        const heading = document.createElement("strong");
        const answer = document.createElement("span");
        heading.textContent = title;
        answer.textContent = `Answer: ${clue.answer}`;
        row.append(heading, clue.question, answer);
        list.append(row);
    }
    for (const [slot, clue] of rows) {
        const [col, row] = slot.split("-").map(Number);
        addClue(`${imported.categories[col]} · ${(row + 1) * 200} points`, clue);
    }
    if (imported.final) addClue(`Final round · ${imported.final.category}`, imported.final);
    $("applyCsv").onclick = apply ? () => {
        preview.close();
        apply();
    } : null;
    preview.showModal();
    list.scrollTop = 0;
    $("closeCsv").onclick = $("cancelCsv").onclick = () => preview.close();
    preview.onclose = () => {
        $("applyCsv").onclick = null;
        $("csvPreview").replaceChildren();
    };
}

function createRoomEditor(transport, library) {
    const settings = $("settingsDialog"), form = $("settingsForm");
    const editor = $("clueDialog");
    const preview = $("csvDialog"), csvFile = $("csvFile");
    let board, column, key, source;

    function edit(col, row) {
        column = col;
        key = col === null ? null : `${col}-${row}`;
        const clue = key ? board.clues[key] : board.final;
        setText("editorTitle", key ? `${(row + 1) * 200} points` : "Final question");
        setText("clueError", "");
        show("categoryHint", key !== null);
        show("removeClue", !!clue);
        $("clueCategory").value = key ? board.categories[col] : clue?.category || "";
        $("clueQuestion").value = clue?.question || "";
        $("clueAnswer").value = clue?.answer || "";
        editor.showModal();
        ($("clueCategory").value ? $("clueQuestion") : $("clueCategory")).focus();
    }

    function drawGrid() {
        setText("settingsError", "");
        setText("csvError", "");
        setText("boardStatus", "");
        $("saveBoard").disabled = !Object.keys(board.clues).length;
        setText("clueCount", `${Object.keys(board.clues).length} / 25`);
        $("clueGrid").replaceChildren(...board.categories.map((name, col) => {
            const group = document.createElement("div");
            const heading = document.createElement("strong");
            heading.textContent = name || `Cat. ${col + 1}`;
            heading.title = heading.textContent;
            group.append(heading);
            for (let row = 0; row < 5; row++) {
                const clue = board.clues[`${col}-${row}`];
                const points = (row + 1) * 200;
                const tile = document.createElement("button");
                tile.type = "button";
                tile.dataset.slot = `${col}-${row}`;
                tile.textContent = points;
                tile.classList.toggle("filled", !!clue);
                tile.title = clue?.question || "Add question";
                tile.setAttribute("aria-label", `${clue ? "Edit" : "Add"} ${heading.textContent}, ${points} points`);
                tile.onclick = () => edit(col, row);
                group.append(tile);
            }
            return group;
        }));
        setText("editFinal", board.final ? `Edit final question · ${board.final.category}` : "+ Add final question (defaults to random)");
    }

    function loadDraft(content, origin = null) {
        board = content;
        source = origin;
        form.elements.boardType.value = "custom";
        show("boardBuilder", true);
        drawGrid();
        if (source) setText("boardStatus", `Loaded “${source.name}”. Save settings to use it in this room.`);
    }

    $("loadBoard").onclick = () => library.open(saved => loadDraft(saved.board, saved));
    $("saveBoard").onclick = () => library.save(board, source, saved => {
        source = saved;
        setText("boardStatus", `Saved “${saved.name}” to My Boards.`);
    });
    $("importCsv").onclick = () => csvFile.click();
    csvFile.onchange = async event => {
        event.stopPropagation();
        const file = csvFile.files[0];
        if (!file) return;
        csvFile.value = "";
        setText("csvError", "");
        setText("settingsError", "");
        settings.inert = true;
        try {
            if (file.size > 65536) throw new Error("Choose a CSV file up to 64 KB.");
            const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
            const result = await transport.send("preview_csv", { text });
            if (settings.open) showBoardPreview(result.board, "Preview questions", () => loadDraft(result.board));
        } catch (error) {
            setText("csvError", error instanceof TypeError ? "Export the file as UTF-8 CSV and try again." : error.message);
        } finally {
            settings.inert = false;
        }
    };

    function finishEdit() {
        editor.close();
        drawGrid();
        const tile = key ? $("clueGrid").querySelector(`[data-slot="${key}"]`) : $("editFinal");
        tile.focus();
    }

    $("clueForm").onsubmit = event => {
        event.preventDefault();
        const category = $("clueCategory").value.trim();
        const question = $("clueQuestion").value.trim();
        const answer = $("clueAnswer").value.trim();
        if (!category || !question || !answer) {
            setText("clueError", "Enter a category, a question and an answer.");
            return;
        }
        if (key) {
            if (board.categories.some((name, i) => i !== column && name.toLowerCase() === category.toLowerCase())) {
                setText("clueError", "Use a different category name for each column.");
                return;
            }
            board.categories[column] = category;
            board.clues[key] = { question, answer };
        } else {
            board.final = { category, question, answer };
        }
        finishEdit();
    };
    $("removeClue").onclick = () => {
        if (key) {
            delete board.clues[key];
            if (!Object.keys(board.clues).some(id => id.startsWith(column + "-"))) board.categories[column] = "";
        } else {
            board.final = null;
        }
        finishEdit();
    };
    $("editFinal").onclick = () => edit(null, null);
    $("closeClue").onclick = () => editor.close();
    $("closeSettings").onclick = () => settings.close();
    form.onchange = () => {
        show("boardBuilder", form.elements.boardType.value === "custom");
        setText("settingsError", "");
    };
    form.onsubmit = async event => {
        event.preventDefault();
        const useCustom = form.elements.boardType.value === "custom";
        const customBoard = Object.keys(board.clues).length ? board : null;
        if (useCustom && !customBoard) {
            setText("settingsError", "Choose a point value and add at least one question.");
            return;
        }
        settings.inert = true;
        try {
            await transport.send("update_settings", {
                answerSeconds: $("answerSeconds").valueAsNumber, useCustom, customBoard
            });
            settings.close();
        } catch (error) {
            setText("settingsError", error.message);
        } finally {
            settings.inert = false;
        }
    };
    return {
        open(state) {
            const signedIn = !!sessionStorage.getItem(loginKey);
            show("loadBoard", signedIn);
            show("saveBoard", signedIn);
            source = null;
            board = state.customBoard ? structuredClone(state.customBoard)
                : { categories: Array(5).fill(""), clues: {}, final: null };
            $("answerSeconds").value = state.answerLimitMs / 1000;
            form.elements.boardType.value = state.useCustom ? "custom" : "random";
            show("boardBuilder", state.useCustom);
            drawGrid();
            settings.showModal();
        },
        close() {
            if (!settings.open) return;
            if (preview.open) preview.close();
            library.close();
            if (editor.open) editor.close();
            if (settings.open) settings.close();
        }
    };
}
