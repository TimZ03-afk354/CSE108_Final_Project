"use strict";

const sessionKey = "quiz-session";
const loginKey = "quiz-login";
const socket = io({ autoConnect: false });
let ready = false;

function updateConnection() {
    const paused = current && !current.hostOnline;
    $("connection").classList.toggle("online", ready && !paused);
    setText("connection", !ready ? "Reconnecting…" : paused ? "Waiting for host to reconnect…" : "Connected");
}

function clearSession(reason = "") {
    sessionStorage.removeItem(sessionKey);
    render(null);
    message(reason);
}

async function command(action, data) {
    if (!socket.connected) throw new Error("Reconnecting. Please try again shortly.");
    try {
        return await socket.timeout(8000).emitWithAck("command", { action, data });
    } catch {
        if (socket.connected) socket.disconnect().connect();
        throw new Error("Connection interrupted. Check the game before trying again.");
    }
}

const transport = {
    async send(action, data = {}) {
        if (!ready) throw new Error("Waiting for the server. Please try again shortly.");
        if (action === "create" || action === "join") {
            const token = sessionStorage.getItem(loginKey);
            if (token) data.loginToken = token;
        }
        const result = await command(action, data);
        if (result.loginExpired) setAccount(null);
        if (result.error) throw new Error(result.error);
        if (result.token) sessionStorage.setItem(sessionKey, result.token);
        if (action === "leave") clearSession();
        return result;
    }
};

const $ = id => document.getElementById(id);
const setText = (id, text) => { $(id).textContent = text; };
const show = (id, visible) => { $(id).hidden = !visible; };
const playerName = (s, id) => s.players.find(p => p.id === id)?.name || "Unknown player";
let current = null;
let pending = false;
let lastClueId = null;
const answerShown = { clue: false, final: false };
function applyAnswerToggle(button, text, shown) {
    $(text).hidden = !shown;
    $(button).setAttribute("aria-expanded", String(shown));
    $(button).querySelector(".label").textContent = shown ? "Hide answer" : "Show answer";
}
let lastRoomCode = null;
const dialog = $("confirmation");
$("cancelAction").onclick = () => dialog.close();

const accountDialog = $("accountDialog");
const accountForm = $("accountForm");
let signingUp = false;

function showInlineErrors(form, errorId) {
    form.addEventListener("invalid", event => {
        event.preventDefault();
        const field = event.target;
        if (field !== form.querySelector("input:invalid")) return;
        const label = field.labels[0].textContent.trim();
        let error = field.validationMessage;
        if (field.validity.valueMissing) {
            error = field.name === "confirmPassword" ? "Confirm your new password." : `Enter your ${label.toLowerCase()}.`;
        } else if (field.validity.tooShort) {
            error = field.name === "confirmPassword"
                ? "The new passwords don’t match."
                : `${label} must be at least ${field.minLength} characters long.`;
        }
        setText(errorId, error);
        field.focus();
    }, true);
    form.addEventListener("input", () => setText(errorId, ""));
}

showInlineErrors(accountForm, "accountError");

function setAccount(account) {
    if (account) sessionStorage.setItem(loginKey, account.token);
    else sessionStorage.removeItem(loginKey);
    show("login", !account);
    show("signup", !account);
    show("profile", !!account);
    show("logout", !!account);
    setText("accountName", account?.username || "");
    setText("accountHint", account
        ? "To reconnect on another device, log in and enter your room code."
        : "Play as a guest or sign up to reserve your name and reconnect from another device.");
    for (const id of ["createForm", "joinForm"]) {
        const input = $(id).elements.namedItem("name");
        input.disabled = !!account;
        input.defaultValue = input.value = account?.username || "";
    }
}

async function accountRequest(action, data, method = data ? "POST" : "GET") {
    const headers = {};
    const token = sessionStorage.getItem(loginKey);
    if (token) headers.Authorization = `Bearer ${token}`;
    if (data) headers["Content-Type"] = "application/json";
    const response = await fetch(`/api/${action}`, {
        method, headers, body: JSON.stringify(data)
    });
    const result = await response.json();
    if (!response.ok) {
        const error = new Error(result.error || "Please try again.");
        error.status = response.status;
        throw error;
    }
    return result;
}

function openAccount(signup) {
    signingUp = signup;
    setText("accountTitle", signup ? "Create an account" : "Log in");
    setText("accountSubmit", signup ? "Sign up" : "Log in");
    setText("switchAccount", signup ? "Already registered? Log in" : "Create an account");
    setText("accountError", "");
    show("signupHint", signup);
    accountForm.elements.password.minLength = signup ? 8 : 0;
    accountForm.elements.password.autocomplete = signup ? "new-password" : "current-password";
    accountForm.elements.password.value = "";
    if (!accountDialog.open) accountDialog.showModal();
    accountForm.elements.username.focus();
}
$("login").onclick = () => openAccount(false);
$("signup").onclick = () => openAccount(true);
$("switchAccount").onclick = () => openAccount(!signingUp);
$("closeAccount").onclick = () => accountDialog.close();
accountDialog.onclose = () => accountForm.reset();
accountForm.onsubmit = async event => {
    event.preventDefault();
    const credentials = Object.fromEntries(new FormData(accountForm));
    setText("accountError", "");
    accountDialog.inert = true;
    try {
        setAccount(await accountRequest(signingUp ? "signup" : "login", credentials));
        message();
        accountDialog.close();
    } catch (error) {
        setText("accountError", error.message);
    } finally {
        accountDialog.inert = false;
    }
};
$("logout").onclick = () => run(async () => {
    await accountRequest("logout", null, "POST");
    setAccount(null);
});

const profileDialog = $("profileDialog");
const passwordForm = $("passwordForm");
showInlineErrors(passwordForm, "passwordError");
const profileSections = $("profileSections").querySelectorAll("button");
const matchDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
let profileRequest = 0;
let nextMatch;

function selectProfileSection(selected) {
    for (const button of profileSections) {
        button.setAttribute("aria-pressed", String(button === selected));
        show(button.getAttribute("aria-controls"), button === selected);
    }
}
for (const button of profileSections) button.onclick = () => selectProfileSection(button);

function renderStats(stats) {
    const number = value => value == null ? "—" : value.toLocaleString();
    const percent = value => value == null ? "—" : number(value) + "%";
    setText("statGames", number(stats.games));
    setText("statWins", number(stats.wins));
    setText("statWinRate", percent(stats.winRate));
    setText("statBest", number(stats.bestScore));
    setText("statAverage", number(stats.averageScore));
    setText("statAccuracy", percent(stats.accuracy));
    setText("accuracyDetail", stats.attempts
        ? `${number(stats.correct)} correct out of ${number(stats.attempts)} judged ${stats.attempts === 1 ? "answer" : "answers"}.`
        : stats.games ? "No regular answers judged yet." : "Play a Random game to start tracking your stats.");
}

function matchRow(match) {
    const row = document.createElement("li");
    const mode = document.createElement("strong");
    const date = document.createElement("time");
    const score = document.createElement("strong");
    const place = document.createElement("span");
    mode.textContent = match.mode;
    mode.className = match.mode === "Random" ? "random-mode" : "custom-mode";
    date.dateTime = new Date(match.finishedAt).toISOString();
    date.textContent = matchDate.format(match.finishedAt);
    score.textContent = `${match.score.toLocaleString()} pts`;
    place.textContent = `${match.tied ? "Tied " : ""}#${match.place} of ${match.players}`;
    row.append(mode, score, date, place);
    return row;
}

async function loadProfile(before) {
    const request = ++profileRequest;
    $("olderMatches").disabled = true;
    setText("profileStatus", "Loading results…");
    try {
        const result = await accountRequest(before ? `profile?before=${before}` : "profile");
        if (request !== profileRequest) return;
        renderStats(result.stats);
        show("statGrid", true);
        $("matchList").append(...result.matches.map(matchRow));
        show("emptyHistory", !$("matchList").childElementCount);
        nextMatch = result.next;
        show("olderMatches", !!nextMatch);
        setText("profileStatus", "");
    } catch (error) {
        if (request !== profileRequest) return;
        if (error.status === 401) {
            setAccount(null);
            profileDialog.close();
            message(error.message);
        } else setText("profileStatus", "Couldn’t load your results. Reopen your profile to try again.");
    } finally {
        if (request === profileRequest) $("olderMatches").disabled = false;
    }
}

$("olderMatches").onclick = () => loadProfile(nextMatch);
$("profile").onclick = () => {
    passwordForm.elements.username.value = $("accountName").textContent;
    setText("profileName", $("accountName").textContent);
    selectProfileSection(profileSections[0]);
    show("statGrid", false);
    show("emptyHistory", false);
    show("olderMatches", false);
    setText("accuracyDetail", "");
    $("matchList").replaceChildren();
    setText("passwordError", "");
    show("passwordForm", true);
    show("passwordSuccess", false);
    profileDialog.showModal();
    loadProfile();
};
$("closeProfile").onclick = () => profileDialog.close();
profileDialog.onclose = () => {
    profileRequest++;
    passwordForm.reset();
};
passwordForm.onsubmit = async event => {
    event.preventDefault();
    const { currentPassword, newPassword, confirmPassword } = passwordForm.elements;
    if (newPassword.value !== confirmPassword.value) {
        setText("passwordError", "The new passwords don’t match.");
        confirmPassword.focus();
        return;
    }
    setText("passwordError", "");
    profileDialog.inert = true;
    try {
        const account = await accountRequest("change-password", {
            currentPassword: currentPassword.value, newPassword: newPassword.value
        });
        setAccount(account);
        passwordForm.reset();
        show("passwordForm", false);
        show("passwordSuccess", true);
    } catch (error) {
        if (error.status === 401) {
            setAccount(null);
            profileDialog.close();
            message(error.message);
            return;
        }
        setText("passwordError", error.message);
    } finally {
        profileDialog.inert = false;
        if (passwordForm.hidden) $("closeProfile").focus();
    }
};

function askConfirmation(title, detail, label, action, data = {}) {
    setText("confirmTitle", title);
    setText("confirmDetail", detail);
    setText("confirmAction", label);
    $("confirmAction").classList.toggle("destructive", action !== "close_final_stage");
    $("confirmAction").onclick = () => {
        dialog.close();
        send(action, data);
    };
    dialog.showModal();
}

function setCodeVisible(button, visible) {
    button.setAttribute("aria-expanded", String(visible));
    button.querySelector(".code-digits").textContent = visible ? current.code : "••••••";
    button.title = visible ? "Hide room code" : "Show room code";
    button.querySelector(".code-action").textContent = button.title;
}
const codeButtons = document.querySelectorAll(".code-toggle");
for (const button of codeButtons) {
    button.insertAdjacentHTML("beforeend", `<svg aria-hidden="true" viewBox="0 0 24 24"
        fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/>
        <circle cx="12" cy="12" r="3"/>
        <path class="eye-slash" d="M3 3l18 18"/>
    </svg>`);
    setCodeVisible(button, false);
    button.onclick = () => setCodeVisible(button, button.getAttribute("aria-expanded") !== "true");
}

async function copyRoomCode(code) {
    if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(code);

    const copy = event => {
        event.clipboardData.setData("text/plain", code);
        event.preventDefault();
    };
    document.addEventListener("copy", copy, { once: true });
    try {
        if (!document.execCommand("copy")) throw new Error("Copy unavailable");
    } finally {
        document.removeEventListener("copy", copy);
    }
}

for (const button of document.querySelectorAll(".copy-code")) {
    button.innerHTML = `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none"
        stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">
        <rect x="8" y="8" width="13" height="13" rx="2"/>
        <path d="M15 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h1"/>
    </svg>`;
    const status = button.parentElement.querySelector(".copy-status");
    let timeout;
    button.onclick = async () => {
        clearTimeout(timeout);
        try {
            await copyRoomCode(current.code);
            status.textContent = "Copied!";
        } catch {
            status.textContent = "Copy failed";
        }
        timeout = setTimeout(() => { status.textContent = ""; }, 1800);
    };
}

function showPage(page) {
    if ($(page).hidden) {
        codeButtons.forEach(button => setCodeVisible(button, false));
        document.querySelectorAll(".copy-status").forEach(status => { status.textContent = ""; });
    }
    ["home", "lobby", "game", "final"].forEach(id => show(id, id === page));
}
function sortedPlayers(s) { return [...s.players].sort((a, b) => b.score - a.score); }
function renderPlayers(id, s) {
    const lobby = s.phase === "lobby";
    const players = lobby ? s.players : sortedPlayers(s);
    $(id).replaceChildren(...players.map(player => {
        const row = document.createElement("li");
        const label = document.createElement("span");
        label.textContent = lobby ? player.name : `${player.name}: ${player.score} points`;
        if (!lobby && player.id === s.me) label.textContent += " (you)";
        if (!lobby && player.stealUsed) label.textContent += " (steal used)";
        if (!player.online) {
            row.classList.add("disconnected");
            label.insertAdjacentHTML("afterbegin", `<svg class="disconnect-icon" role="img"
                aria-label="Disconnected" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                stroke-width="2" stroke-linecap="round">
                <title>Disconnected</title>
                <g transform="rotate(45 12 12)" stroke-linejoin="round">
                    <path d="M12 -1v4M7 8V7a4 4 0 0 1 4-4h2a4 4 0 0 1 4 4v1M6 8h12"/>
                    <path d="M10 12v3m4-3v3M6 15h12M7 15v2a4 4 0 0 0 4 4h2a4 4 0 0 0 4-4v-2M12 21v4"/>
                </g>
            </svg>`);
        }
        row.append(label);
        if (s.host) {
            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "remove-player";
            remove.title = `Remove ${player.name}`;
            remove.setAttribute("aria-label", remove.title);
            remove.innerHTML = `<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24"
                fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <path d="M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>
            </svg>`;
            remove.onclick = () => {
                const detail = lobby ? "They can rejoin with the room code until the game starts."
                    : players.length === 1 ? "Removing the last player will close the room."
                    : "They’ll lose their score and won’t be able to rejoin this game.";
                askConfirmation(`Remove ${player.name}?`, detail, "Remove", "remove_player", { playerId: player.id });
            };
            row.append(remove);
        }
        return row;
    }));
}
function message(text = "") { setText("message", text); }
async function run(callback, form) {
    if (pending) return;
    pending = true; message();
    try { await callback(); if (form) form.reset(); }
    catch (error) { message(error.message || "Something went wrong."); }
    finally { pending = false; }
}
const send = (action, data) => run(() => transport.send(action, data));
const library = createBoardLibrary(accountRequest);
const roomEditor = createRoomEditor(transport, library);
$("manageBoards").onclick = () => library.open();
$("roomSettings").onclick = () => roomEditor.open(current);
let timerFrame;
function renderAnswerTimer(s) {
    cancelAnimationFrame(timerFrame);
    const active = s?.phase === "answering" && s.answerMs != null;
    show("answerTimer", active);
    show("spokenAnswer", active && s.host);
    if (!active) return;

    const deadline = performance.now() + s.answerMs;
    const timer = $("answerTimer"), fill = $("timerFill"), seconds = $("timerSeconds");
    function tick() {
        const left = Math.max(0, deadline - performance.now());
        const label = Math.ceil(left / 1000) + "s";
        if (seconds.textContent !== label) seconds.textContent = label;
        timer.classList.toggle("urgent", left <= 3000);
        fill.style.transform = `scaleX(${left / s.answerLimitMs})`;
        if (left > 0) {
            timerFrame = requestAnimationFrame(tick);
        } else {
            show("answerForm", false);
            show("spokenAnswer", false);
            $("correctButton").disabled = $("wrongButton").disabled = true;
        }
    }
    tick();
}

function render(s) {
    const canEdit = s?.host && s.phase === "lobby";
    show("roomSettings", canEdit);
    if (!canEdit || current?.code !== s.code) roomEditor.close();
    if (dialog.open && (!s || s.phase !== current.phase || s.players.length !== current.players.length)) {
        dialog.close();
    }
    const enteringLobby = s?.phase === "lobby" && current?.phase !== "lobby";
    current = s;
    renderAnswerTimer(s);
    updateConnection();
    show("accountControls", !s);
    document.querySelector("main").inert = !!s && !s.hostOnline;
    show("leave", !!s && s.phase !== "cancelled");
    if (!s || s.phase === "cancelled") {
        showPage("home");
        if (s?.phase === "cancelled") message("The host closed this room.");
        return;
    }
    if (enteringLobby || lastRoomCode !== s.code) {
        ["answerForm", "wagerForm", "finalAnswerForm"].forEach(id => $(id).reset());
        lastRoomCode = s.code;
        lastClueId = null;
        answerShown.clue = answerShown.final = false;
        message();
    }
    const role = s.host ? `Host: ${s.hostName}` : `Player: ${playerName(s, s.me)}`;
    if (s.phase === "lobby" || s.phase === "finished") {
        showPage("lobby");
        const finished = s.phase === "finished";
        $("lobby").querySelector(".lobby-layout").hidden = finished;
        if (finished) {
            message();
            setText("lobbyTitle", "Game Results");
            setText("lobbyRole", role);
            show("results", true);
            renderResults(sortedPlayers(s));
            return;
        }
        setText("lobbyTitle", `${s.hostName}'s Room`);
        setText("lobbyRole", role);
        setText("roomSummary", `${s.answerLimitMs / 1000}s to answer · ${s.useCustom ? "Custom" : "Random"} board`);
        show("results", !!s.lastResults);
        if (s.lastResults) renderResults(s.lastResults);
        setText("startGame", s.lastResults ? "Start Next Game" : "Start Game");
        renderPlayers("playerList", s);
        show("startGame", s.host); $("startGame").disabled = !s.players.some(p => p.online);
        setText("lobbyHint", s.host ? "Share the room code with your players." : "Waiting for the host to start the game.");
    } else if (["board", "buzzing", "answering", "reveal"].includes(s.phase)) {
        showPage("game"); setText("gameRole", role);
        renderGame(s);
    } else if (s.phase.startsWith("final_")) { showPage("final"); renderFinal(s); }
}
function renderGame(s) {
    const board = $("gameBoard"), head = board.tHead, body = board.tBodies[0];
    head.replaceChildren(); body.replaceChildren();
    const header = head.insertRow();
    s.board.forEach(c => { const th = document.createElement("th"); th.scope = "col"; th.textContent = c.name; header.append(th); });
    board.style.minWidth = `${s.board.length * 94}px`;
    const values = new Set(s.board.flatMap(c => c.clues.map(clue => clue.points)));
    for (const points of [...values].sort((a, b) => a - b)) {
        const row = body.insertRow();
        s.board.forEach(c => {
            const cell = row.insertCell(), clue = c.clues.find(item => item.points === points);
            if (!clue) return;
            const button = document.createElement("button");
            button.textContent = clue.used ? "Used" : clue.points;
            button.setAttribute("aria-label", `${c.name}, ${clue.points} points${clue.used ? ", used" : ""}`);
            button.disabled = clue.used || s.phase !== "board" || (!s.host && s.chooser !== s.me);
            button.addEventListener("click", () => send("select_clue", { clueId: clue.id })); cell.append(button);
        });
    }
    renderPlayers("scoreboard", s);
    const allUsed = s.board.every(c => c.clues.every(q => q.used));
    setText("gameStatus", s.phase === "board" ? (allUsed ? "All clues completed. Ready for Final Round." : `${playerName(s, s.chooser)} chooses the next clue (host may also select).`) : "Question in progress.");
    show("startFinal", s.host && s.phase === "board");
    show("questionPanel", !!s.clue);
    if (!s.clue) return;
    if (lastClueId !== s.clue.id) { $("answerForm").reset(); lastClueId = s.clue.id; answerShown.clue = false; }
    setText("questionTitle", s.steal ? `${s.clue.category} — STEAL: ${s.clue.points * 2} points (double)` : `${s.clue.category} — ${s.clue.points} points`); setText("question", s.clue.question);
    const answering = s.phase === "answering", buzzing = s.phase === "buzzing", revealed = s.phase === "reveal";
    const timeout = s.timedOut ? `Time’s up for ${playerName(s, s.timedOut)}. ` : "";
    let status = "Question complete.";
    if (buzzing) status = s.attempted.includes(s.me) ? "Waiting for another player." : s.steal && s.stealUsed ? "You already used your steal this game." : s.steal ? "Steal! A correct answer is worth double (one steal per game)." : "Buzzers are open!";
    if (answering) status = `${playerName(s, s.buzzed)} ${s.steal ? "is stealing for double points!" : "buzzed first!"}${s.answerSubmitted ? " Answer submitted." : ""}`;
    setText("buzzStatus", timeout + status);
    show("buzzButton", !s.host && buzzing); $("buzzButton").disabled = s.attempted.includes(s.me) || (s.steal && s.stealUsed);
    show("answerForm", !s.host && answering && s.buzzed === s.me && !s.answerSubmitted);
    show("hostControls", s.host && !revealed);
    setText("hostAnswer", `Correct answer: ${s.clue.answer || ""}`);
    applyAnswerToggle("toggleAnswer", "hostAnswer", answerShown.clue);
    setText("submittedAnswer", answering ? `Player answer: ${s.submittedAnswer ?? "Waiting for typed or spoken answer"}` : "");
    $("correctButton").disabled = !answering; $("wrongButton").disabled = !answering;
    show("revealAnswer", revealed); setText("revealAnswer", revealed ? `Correct answer: ${s.clue.answer}` : "");
    show("nextClue", s.host && revealed);
}
function renderFinal(s) {
    const f = s.final, entry = f.entries.find(e => e.playerId === s.me);
    const wagering = s.phase === "final_wager", answering = s.phase === "final_answer", judging = s.phase === "final_judge";
    const player = s.players.find(p => p.id === s.me);
    setText("finalCategory", `Category: ${f.category}`);
    setText("finalStatus", wagering ? `Wagers submitted: ${f.entries.filter(e => e.wagered).length}/${f.entries.length}` : answering ? `Answers submitted: ${f.entries.filter(e => e.answered).length}/${f.entries.length}` : "Host is reviewing final answers.");
    setText("finalScore", player ? `Your score: ${player.score}${!entry ? " — only players with positive scores can wager." : ""}` : "Host view");
    show("wagerForm", wagering && !!entry && !entry.wagered);
    if (player) $("wagerForm").elements.wager.max = Math.max(0, player.score);
    show("finalQuestion", !!f.question); setText("finalQuestion", f.question || "");
    show("finalAnswerForm", answering && !!entry && !entry.answered);
    setText("finalOwnSubmission", entry?.answered ? `Your answer: ${entry.answer}` : entry?.wagered ? `Your wager: ${entry.wager}` : "");
    show("closeFinalStage", s.host && (wagering || answering));
    setText("closeFinalStage", wagering ? "Close Wagers (missing = 0)" : "Close Answers (missing = incorrect)");
    show("finalHost", s.host && judging);
    if (!judging) answerShown.final = false;
    $("finalJudgments").replaceChildren();
    if (s.host && judging) {
        setText("finalCorrect", `Correct answer: ${f.answer}`);
        applyAnswerToggle("toggleFinalAnswer", "finalCorrect", answerShown.final);
        f.entries.forEach(e => {
            const section = document.createElement("section"), p = document.createElement("p");
            p.textContent = `${playerName(s, e.playerId)} | Wager: ${e.wager} | Answer: ${e.answer}${e.correct === null ? "" : e.correct ? " | Correct" : " | Incorrect"}`;
            section.append(p);
            [true, false].forEach(correct => { const b = document.createElement("button"); b.textContent = correct ? "Correct" : "Incorrect"; b.disabled = e.correct !== null; b.addEventListener("click", () => send("judge_final", { playerId: e.playerId, correct })); section.append(b); });
            $("finalJudgments").append(section);
        });
        show("finishGame", f.entries.every(e => e.correct !== null));
    }
    renderPlayers("finalScoreboard", s);
}
function renderResults(ranked) {
    const best = ranked[0]?.score;
    const winners = ranked.filter(p => p.score === best).map(p => p.name);
    setText("winner", winners.length > 1 ? `Tie: ${winners.join(", ")}` : `Winner: ${winners[0] || "None"}`);
    $("finalRanking").replaceChildren(...ranked.map(player => {
        const row = document.createElement("li");
        row.textContent = `${player.name}: ${player.score} points`;
        return row;
    }));
}
function bindForm(id, callback) { $(id).addEventListener("submit", e => { e.preventDefault(); const form = e.currentTarget; const data = Object.fromEntries(new FormData(form)); run(() => callback(data), form); }); }
bindForm("createForm", data => transport.send("create", { name: data.name }));
bindForm("joinForm", data => transport.send("join", { code: data.code.trim(), name: data.name }));
bindForm("answerForm", data => transport.send("submit_answer", { answer: data.answer }));
bindForm("wagerForm", data => transport.send("submit_wager", { wager: Number(data.wager) }));
bindForm("finalAnswerForm", data => transport.send("submit_final_answer", { answer: data.answer }));
$("startGame").onclick = () => send("start_game");
$("buzzButton").onclick = () => send("buzz");
$("toggleAnswer").onclick = () => { answerShown.clue = !answerShown.clue; applyAnswerToggle("toggleAnswer", "hostAnswer", answerShown.clue); };
$("toggleFinalAnswer").onclick = () => { answerShown.final = !answerShown.final; applyAnswerToggle("toggleFinalAnswer", "finalCorrect", answerShown.final); };
$("spokenAnswer").onclick = () => send("spoken_answer", { playerId: current.buzzed });
$("correctButton").onclick = () => send("judge_answer", { playerId: current.buzzed, correct: true });
$("wrongButton").onclick = () => send("judge_answer", { playerId: current.buzzed, correct: false });
$("skipButton").onclick = () => send("end_clue");
$("nextClue").onclick = () => send("next_clue");
$("startFinal").onclick = () => send("start_final");
$("closeFinalStage").onclick = () => {
    const stage = current.phase;
    const wagering = stage === "final_wager";
    askConfirmation(
        wagering ? "Close wagers?" : "Close answers?",
        wagering ? "Players who haven’t submitted a wager will wager zero points."
            : "Missing answers will count as incorrect. Those players will lose their wagers.",
        wagering ? "Close wagers" : "Close answers", "close_final_stage", { stage }
    );
};
$("finishGame").onclick = async () => {
    if (pending || current?.phase !== "final_judge") return;
    $("finishGame").disabled = true;
    try { await send("finish_game"); }
    finally { $("finishGame").disabled = false; }
};
function returnHome() {
    if (current.phase === "finished" || (!current.host && current.phase === "lobby")) {
        send("leave");
    } else if (current.host) {
        askConfirmation("Close this room?", "Everyone will return home and the room code will stop working.",
            "Close room", "leave");
    } else {
        askConfirmation("Leave this game?", "You’ll lose your score and won’t be able to rejoin this game.",
            "Leave game", "leave");
    }
}
$("leave").onclick = returnHome;

socket.on("state", render);
socket.on("ended", clearSession);
socket.on("disconnect", () => {
    dialog.close();
    ready = false;
    updateConnection();
});
socket.on("connect_error", updateConnection);
socket.on("connect", async () => {
    const token = sessionStorage.getItem(sessionKey);
    if (token) {
        try {
            const result = await command("resume", { token });
            if (result.error) clearSession(result.error);
        } catch (error) {
            message(error.message);
            return;
        }
    }
    ready = true;
    updateConnection();
});
async function start() {
    const token = sessionStorage.getItem(loginKey);
    if (token) {
        $("home").inert = $("accountControls").inert = true;
        try {
            const account = await accountRequest("account");
            setAccount({ ...account, token });
        } catch (error) {
            setAccount(null);
            message(error.message);
        } finally {
            $("home").inert = $("accountControls").inert = false;
        }
    }
    socket.connect();
}
start();
