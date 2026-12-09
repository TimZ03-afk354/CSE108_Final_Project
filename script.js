function showPage(page) {
    document.getElementById("home").hidden = true;
    document.getElementById("lobby").hidden = true;
    document.getElementById("game").hidden = true;
    document.getElementById(page).hidden = false;
}

function createGame() {
    document.getElementById("gameCode").textContent = "123456";
    showPage("lobby");
}

function joinGame() {
    const code = document.getElementById("roomCode").value;
    if (code === "") {
        alert("Please enter a room code.");
        return;
    }
    document.getElementById("gameCode").textContent = code;
    showPage("lobby");
}

function startGame() {
    showPage("game");
    createBoard();
}

function createBoard() {
    const categories = [
        "Category 1",
        "Category 2",
        "Category 3",
        "Category 4",
        "Category 5"
    ];

    const points = [200, 400, 600, 800, 1000];
    const board = document.getElementById("gameBoard");
    board.innerHTML = "";
    const header = board.insertRow();

    categories.forEach(category => {
        const cell = document.createElement("th");
        cell.textContent = category;
        header.appendChild(cell);
    });

    points.forEach(point => {
        const row = board.insertRow();
        categories.forEach(category => {
            const cell = row.insertCell();
            const button = document.createElement("button");
            button.textContent = point;
            cell.appendChild(button);
        });
    });
}
