"use strict";

function createBoardLibrary(request) {
    const list = $("boardsDialog"), action = $("boardAction");
    const name = $("boardName"), form = $("boardActionForm");
    const confirm = $("confirmBoardAction");

    function edit(mode, item, board, onDone) {
        const removing = mode === "Delete";
        setText("boardActionTitle", `${mode} board`);
        setText("boardActionError", "");
        show("boardNameLabel", !removing);
        name.disabled = removing;
        name.value = item?.name || "";
        confirm.classList.toggle("destructive", removing);
        setText("boardActionHint", removing
            ? `Delete “${item.name}” from your account? Rooms already using it will keep their copy.`
            : mode === "Rename" ? "Choose a unique name for this board."
            : item ? "Keep the name to update this board or enter a new name to save a copy."
            : "Save these questions and the final round to your account for future games.");
        const updating = () => mode === "Save" && item && name.value.trim() === item.name;
        name.oninput = () => {
            setText("boardActionError", "");
            confirm.textContent = updating() ? "Update board" : `${mode} board`;
        };
        name.oninput();
        form.onsubmit = async event => {
            event.preventDefault();
            const create = mode === "Save" && !updating();
            const path = create ? "boards" : `boards/${item.id}`;
            const data = removing ? undefined : { name: name.value.trim(), board };
            action.inert = true;
            try {
                const result = await request(path, data, removing ? "DELETE" : create ? "POST" : "PATCH");
                if (action.open) {
                    action.close();
                    onDone(result);
                }
            } catch (error) {
                setText("boardActionError", error.message);
            } finally {
                action.inert = false;
            }
        };
        action.showModal();
        if (removing) $("cancelBoardAction").focus();
        else name.select();
    }

    function button(label, item, handler) {
        const control = document.createElement("button");
        control.type = "button";
        control.textContent = label;
        control.setAttribute("aria-label", `${label} ${item.name}`);
        if (label !== "Load") control.className = "secondary";
        control.onclick = handler;
        return control;
    }

    async function open(load) {
        const rows = $("savedBoards");
        rows.replaceChildren();
        setText("boardsHint", "Loading boards…");
        setText("boardsError", "");
        if (!list.open) list.showModal();
        list.inert = true;
        try {
            const { boards } = await request("boards");
            if (!list.open) return;
            setText("boardsHint", !boards.length
                ? "No saved boards yet. In Room Settings, choose Custom, add a question and select Save board to account."
                : load ? "Preview a board before loading it into this room." : "Manage the boards saved to your account.");
            for (const item of boards) {
                const row = document.createElement("li");
                const title = document.createElement("strong");
                title.textContent = item.name;
                row.append(title, button(load ? "Load" : "View", item, async () => {
                    list.inert = true;
                    setText("boardsError", "");
                    try {
                        const saved = await request(`boards/${item.id}`);
                        if (list.open) showBoardPreview(saved.board, saved.name, load && (() => {
                            list.close();
                            load(saved);
                        }));
                    } catch (error) {
                        setText("boardsError", error.message);
                    } finally {
                        list.inert = false;
                    }
                }));
                if (!load) {
                    for (const mode of ["Rename", "Delete"]) {
                        row.append(button(mode, item, () => edit(mode, item, undefined, () => open())));
                    }
                }
                rows.append(row);
            }
        } catch (error) {
            setText("boardsHint", "");
            setText("boardsError", error.message);
        } finally {
            list.inert = false;
        }
    }

    $("closeBoards").onclick = () => list.close();
    $("cancelBoardAction").onclick = () => action.close();
    list.onclose = () => $("savedBoards").replaceChildren();
    action.onclose = () => {
        form.onsubmit = name.oninput = null;
        form.reset();
    };
    return {
        open,
        save: (board, source, done) => edit("Save", source, board, done),
        close() {
            if (action.open) action.close();
            if (list.open) list.close();
        }
    };
}
