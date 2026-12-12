"use strict";

// mock data for the local demo
const sampleBoard = [
    { name: "Web Development", clues: [
        ["What does HTML stand for?", "HyperText Markup Language"],
        ["Which HTTP method retrieves data?", "GET"],
        ["Which language styles web pages?", "CSS"],
        ["What does HTTP 404 mean?", "Not Found"],
        ["What enables two-way communication over a persistent connection?", "WebSocket"]
    ] },
    { name: "Python", clues: [
        ["Which keyword defines a function?", "def"],
        ["Which function returns the number of items?", "len"],
        ["Which sequence type is immutable: list or tuple?", "tuple"],
        ["Which data type stores key-value pairs?", "dict / dictionary"],
        ["What keyword handles an exception?", "except"]
    ] },
    { name: "Databases", clues: [
        ["What does SQL stand for?", "Structured Query Language"],
        ["What uniquely identifies a row?", "Primary key"],
        ["What references a key in another table?", "Foreign key"],
        ["Which SQL operation combines related rows?", "JOIN"],
        ["What table links a many-to-many relationship?", "Junction table"]
    ] },
    { name: "Science", clues: [
        ["What is H2O?", "Water"],
        ["Which planet is closest to the Sun?", "Mercury"],
        ["What force attracts objects with mass?", "Gravity"],
        ["Which gas do plants absorb for photosynthesis?", "Carbon dioxide"],
        ["What is the chemical symbol for gold?", "Au"]
    ] },
    { name: "General Knowledge", clues: [
        ["How many days are in a week?", "Seven"],
        ["What is the capital of France?", "Paris"],
        ["How many sides does a hexagon have?", "Six"],
        ["What is the largest ocean?", "Pacific Ocean"],
        ["In what year did humans first land on the Moon?", "1969"]
    ] }
].map((category, c) => ({ name: category.name, clues: category.clues.map(([question, answer], r) => ({ id: `${c}-${r}`, points: (r + 1) * 200, question, answer })) }));
const finalClue = { category: "Web Technologies", question: "Which HTTP status code means that a new resource was successfully created?", answer: "201 (Created)" };

// demo only game state and rules
const roomKey = code => `quiz-demo-v1:${code}`;
const sessionKey = "quiz-demo-v1:session";
const loadRoom = code => JSON.parse(localStorage.getItem(roomKey(code)) || "null");
const saveRoom = room => localStorage.setItem(roomKey(room.code), JSON.stringify(room));
const requireRule = (condition, message) => { if (!condition) throw new Error(message); };
const getClue = room => room.board.flatMap(c => c.clues).find(c => c.id === room.activeClue);
const isHost = (room, id) => room.host.id === id;
const findPlayer = (room, id) => room.players.find(p => p.id === id);
const newId = () => crypto.randomUUID();
const eligible = room => room.players.filter(p => p.score > 0);
const allWagered = room => room.final.entries.every(e => e.wager !== null);
const allAnswered = room => room.final.entries.every(e => e.answer !== null);
const cleanName = name => { const result = String(name || "").trim(); requireRule(result.length > 0 && result.length <= 30, "Enter a name (1–30 characters)."); return result; };
const cleanAnswer = answer => { const result = String(answer || "").trim(); requireRule(result.length > 0 && result.length <= 300, "Enter an answer (1–300 characters)."); return result; };

function reveal(room) {
    if (!room.used.includes(room.activeClue)) room.used.push(room.activeClue);
    room.phase = "reveal";
}

function applyAction(room, actor, action, data = {}) {
    const host = isHost(room, actor);
    const player = findPlayer(room, actor);
    const hostOnly = () => requireRule(host, "Only the host can do that.");
    const phase = expected => requireRule(room.phase === expected, "That action is not available now.");
    requireRule(host || player, "You are not in this room.");
    switch (action) {
        case "start_game":
            hostOnly(); phase("lobby");
            requireRule(room.players.length >= 1, "At least one player must join.");
            room.chooser = room.players[0].id;
            room.phase = "board";
            break;
        case "select_clue":
            phase("board");
            requireRule(host || actor === room.chooser, "It is another player's turn to choose.");
            requireRule(room.board.some(c => c.clues.some(q => q.id === data.clueId)) && !room.used.includes(data.clueId), "That clue is unavailable.");
            room.activeClue = data.clueId;
            room.buzzed = null;
            room.attempted = [];
            room.submittedAnswer = null;
            room.phase = "buzzing";
            break;
        case "buzz":
            phase("buzzing"); requireRule(player && !room.attempted.includes(actor), "You cannot buzz again on this clue.");
            room.buzzed = actor;
            room.attempted.push(actor);
            room.phase = "answering";
            break;
        case "submit_answer":
            phase("answering"); requireRule(actor === room.buzzed && room.submittedAnswer === null, "You cannot submit now.");
            room.submittedAnswer = cleanAnswer(data.answer);
            break;
        case "judge_answer": {
            hostOnly(); phase("answering");
            requireRule(typeof data.correct === "boolean", "Invalid judgment.");
            const answering = findPlayer(room, room.buzzed);
            requireRule(answering, "No active player.");
            const delta = getClue(room).points * (data.correct ? 1 : -1);
            answering.score += delta;
            room.history.push({ clueId: room.activeClue, playerId: answering.id, correct: data.correct, points: delta, answer: room.submittedAnswer });
            if (data.correct) { room.chooser = answering.id; reveal(room); }
            else if (room.attempted.length === room.players.length) reveal(room);
            else { room.buzzed = null; room.submittedAnswer = null; room.phase = "buzzing"; }
            break;
        }
        case "end_clue":
            hostOnly(); requireRule(["buzzing", "answering"].includes(room.phase), "No active clue.");
            reveal(room); break;
        case "next_clue":
            hostOnly(); phase("reveal");
            room.activeClue = null; room.buzzed = null; room.submittedAnswer = null; room.attempted = [];
            room.phase = "board"; break;
        case "start_final":
            hostOnly(); phase("board");
            room.final = { ...finalClue, entries: eligible(room).map(p => ({ playerId: p.id, wager: null, answer: null, correct: null })) };
            room.phase = room.final.entries.length ? "final_wager" : "final_judge";
            break;
        case "submit_wager": {
            phase("final_wager");
            const entry = room.final.entries.find(e => e.playerId === actor);
            requireRule(entry && entry.wager === null, "You cannot wager now.");
            requireRule(Number.isInteger(data.wager) && data.wager >= 0 && data.wager <= player.score, "Wager must be a whole number between 0 and your score.");
            entry.wager = data.wager;
            if (allWagered(room)) room.phase = "final_answer";
            break;
        }
        case "submit_final_answer": {
            phase("final_answer");
            const entry = room.final.entries.find(e => e.playerId === actor);
            requireRule(entry && entry.answer === null, "You cannot submit now.");
            entry.answer = cleanAnswer(data.answer);
            if (allAnswered(room)) room.phase = "final_judge";
            break;
        }
        case "close_final_stage":
            hostOnly();
            requireRule(["final_wager", "final_answer"].includes(room.phase), "No submissions to close.");
            if (room.phase === "final_wager") {
                room.final.entries.forEach(e => { if (e.wager === null) e.wager = 0; });
                room.phase = "final_answer";
            } else {
                room.final.entries.forEach(e => { if (e.answer === null) { e.answer = "(No answer)"; e.correct = false; } });
                room.phase = "final_judge";
            }
            break;
        case "judge_final": {
            hostOnly(); phase("final_judge");
            const entry = room.final.entries.find(e => e.playerId === data.playerId);
            requireRule(entry && entry.correct === null && typeof data.correct === "boolean", "Invalid or duplicate judgment.");
            entry.correct = data.correct;
            break;
        }
        case "finish_game":
            hostOnly(); phase("final_judge");
            requireRule(room.final.entries.every(e => e.correct !== null), "Judge all answers first.");
            room.final.entries.forEach(e => { findPlayer(room, e.playerId).score += e.correct ? e.wager : -e.wager; });
            room.phase = "finished";
            break;
        case "leave_lobby":
            phase("lobby");
            if (host) room.phase = "cancelled";
            else room.players = room.players.filter(p => p.id !== actor);
            break;
        default: throw new Error("Unknown action.");
    }
}

// ui transport interface with local browser sync.
// replace with HTTP/Socket.IO after backend integration.
class LocalGameTransport {
    constructor() { this.session = null; this.listeners = new Set(); }
    async lock(callback) {
        requireRule(navigator.locks, "Open the demo on localhost in a browser that supports Web Locks (such as Chrome).");
        return navigator.locks.request("quiz-demo-v1:write", callback);
    }
    remember(session) { this.session = session; sessionStorage.setItem(sessionKey, JSON.stringify(session)); }
    async create(name) {
        const hostName = cleanName(name);
        await this.lock(() => {
            let code; do { code = String(Math.floor(100000 + Math.random() * 900000)); } while (loadRoom(code));
            const id = newId();
            saveRoom({ code, host: { id, name: hostName }, players: [], board: structuredClone(sampleBoard), used: [], phase: "lobby", chooser: null, activeClue: null, buzzed: null, attempted: [], submittedAnswer: null, history: [], final: null });
            this.remember({ code, id });
        });
        this.notify();
    }
    async join(code, name) {
        code = String(code || "").trim(); name = cleanName(name);
        await this.lock(() => {
            const room = loadRoom(code);
            requireRule(room && room.phase === "lobby", "Room not found or game already started.");
            requireRule(![room.host, ...room.players].some(p => p.name.toLowerCase() === name.toLowerCase()), "That name is already in use.");
            const id = newId(); room.players.push({ id, name, score: 0 }); saveRoom(room); this.remember({ code, id });
        });
        this.notify();
    }
    restore() { try { this.session = JSON.parse(sessionStorage.getItem(sessionKey) || "null"); } catch { this.session = null; } this.notify(); }
    getState() {
        if (!this.session) return null;
        const room = loadRoom(this.session.code);
        if (!room || (!isHost(room, this.session.id) && !findPlayer(room, this.session.id))) return null;
        const id = this.session.id, host = isHost(room, id);
        const clue = getClue(room);
        // filter ui data by role; localStorage is still inspectable.
        return {
            code: room.code, me: id, host, hostName: room.host.name,
            players: room.players.map(p => ({ ...p })), phase: room.phase, chooser: room.chooser,
            board: room.board.map(c => ({ name: c.name, clues: c.clues.map(q => ({ id: q.id, points: q.points, used: room.used.includes(q.id) })) })),
            clue: clue ? { id: clue.id, question: clue.question, points: clue.points, category: room.board.find(c => c.clues.some(q => q.id === clue.id)).name, answer: host || room.phase === "reveal" ? clue.answer : null } : null,
            buzzed: room.buzzed, attempted: [...room.attempted], answerSubmitted: room.submittedAnswer !== null,
            submittedAnswer: host ? room.submittedAnswer : null,
            final: room.final ? {
                category: room.final.category, question: ["final_answer", "final_judge", "finished"].includes(room.phase) ? room.final.question : null,
                answer: (host && room.phase === "final_judge") || room.phase === "finished" ? room.final.answer : null,
                entries: room.final.entries.map(e => ({ playerId: e.playerId, wagered: e.wager !== null, answered: e.answer !== null,
                    wager: e.playerId === id || (host && room.phase === "final_judge") || room.phase === "finished" ? e.wager : null,
                    answer: e.playerId === id || (host && room.phase === "final_judge") || room.phase === "finished" ? e.answer : null,
                    correct: (host && room.phase === "final_judge") || room.phase === "finished" ? e.correct : null }))
            } : null
        };
    }
    async send(action, data = {}) {
        requireRule(this.session, "Join a room first.");
        await this.lock(() => {
            const room = loadRoom(this.session.code); requireRule(room, "Room no longer exists.");
            applyAction(room, this.session.id, action, data); saveRoom(room);
        }); this.notify();
    }
    subscribe(listener) { this.listeners.add(listener); return () => this.listeners.delete(listener); }
    notify() { const state = this.getState(); this.listeners.forEach(listener => listener(state)); }
    async leave() {
        if (this.getState()?.phase === "lobby") await this.send("leave_lobby");
        this.session = null; sessionStorage.removeItem(sessionKey); this.notify();
    }
}

const transport = new LocalGameTransport();
window.addEventListener("storage", event => { if (event.key === roomKey(transport.session?.code) || event.key === null) transport.notify(); });

const $ = id => document.getElementById(id);
const setText = (id, text) => { $(id).textContent = text; };
const show = (id, visible) => { $(id).hidden = !visible; };
const playerName = (s, id) => s.players.find(p => p.id === id)?.name || "Unknown player";
let current = null;
let pending = false;
let lastClueId = null;
let lastRoomCode = null;
function showPage(page) { ["home", "lobby", "game", "final", "results"].forEach(id => show(id, id === page)); }
function renderList(id, lines) { $(id).replaceChildren(...lines.map(text => { const li = document.createElement("li"); li.textContent = text; return li; })); }
function sortedPlayers(s) { return [...s.players].sort((a, b) => b.score - a.score); }
function scores(id, s) { renderList(id, sortedPlayers(s).map(p => `${p.name}: ${p.score} points${p.id === s.me ? " (you)" : ""}`)); }
function message(text = "") { setText("message", text); }
async function run(callback, form) {
    if (pending) return;
    pending = true; message();
    try { await callback(); if (form) form.reset(); }
    catch (error) { message(error.message || "Something went wrong."); }
    finally { pending = false; }
}
const send = (action, data) => run(() => transport.send(action, data));
function render(s) {
    current = s;
    show("leave", !!s && !["finished", "cancelled"].includes(s.phase));
    if (!s || s.phase === "cancelled") {
        showPage("home");
        if (s?.phase === "cancelled") message("The host closed this room.");
        return;
    }
    if (lastRoomCode !== s.code) { ["answerForm", "wagerForm", "finalAnswerForm"].forEach(id => $(id).reset()); lastRoomCode = s.code; lastClueId = null; }
    const role = s.host ? `Host: ${s.hostName}` : `Player: ${playerName(s, s.me)}`;
    if (s.phase === "lobby") {
        showPage("lobby"); setText("gameCode", s.code); setText("lobbyRole", role);
        renderList("playerList", s.players.map(p => p.name));
        show("startGame", s.host); $("startGame").disabled = !s.players.length;
        setText("lobbyHint", s.host ? "Share the room code with your players." : "Waiting for the host to start the game.");
    } else if (["board", "buzzing", "answering", "reveal"].includes(s.phase)) {
        showPage("game"); setText("gameRole", `${role} | Room ${s.code}`);
        renderGame(s);
    } else if (s.phase.startsWith("final_")) { showPage("final"); renderFinal(s); }
    else if (s.phase === "finished") { showPage("results"); renderResults(s); }
}
function renderGame(s) {
    const board = $("gameBoard"), head = board.tHead, body = board.tBodies[0];
    head.replaceChildren(); body.replaceChildren();
    const header = head.insertRow();
    s.board.forEach(c => { const th = document.createElement("th"); th.scope = "col"; th.textContent = c.name; header.append(th); });
    const maxRows = Math.max(...s.board.map(c => c.clues.length));
    for (let i = 0; i < maxRows; i++) {
        const row = body.insertRow();
        s.board.forEach(c => {
            const cell = row.insertCell(), clue = c.clues[i];
            if (!clue) return;
            const button = document.createElement("button");
            button.textContent = clue.used ? "Used" : clue.points;
            button.setAttribute("aria-label", `${c.name}, ${clue.points} points${clue.used ? ", used" : ""}`);
            button.disabled = clue.used || s.phase !== "board" || (!s.host && s.chooser !== s.me);
            button.addEventListener("click", () => send("select_clue", { clueId: clue.id })); cell.append(button);
        });
    }
    scores("scoreboard", s);
    const allUsed = s.board.every(c => c.clues.every(q => q.used));
    setText("gameStatus", s.phase === "board" ? (allUsed ? "All clues completed. Ready for Final Round." : `${playerName(s, s.chooser)} chooses the next clue (host may also select).`) : "Question in progress.");
    show("startFinal", s.host && s.phase === "board");
    show("questionPanel", !!s.clue);
    if (!s.clue) return;
    if (lastClueId !== s.clue.id) { $("answerForm").reset(); lastClueId = s.clue.id; }
    setText("questionTitle", `${s.clue.category} — ${s.clue.points} points`); setText("question", s.clue.question);
    const answering = s.phase === "answering", buzzing = s.phase === "buzzing", revealed = s.phase === "reveal";
    setText("buzzStatus", buzzing ? (s.attempted.includes(s.me) ? "You already tried. Waiting for another player." : "Buzzers are open!") : answering ? `${playerName(s, s.buzzed)} buzzed first!${s.answerSubmitted ? " Answer submitted." : ""}` : "Question complete.");
    show("buzzButton", !s.host && !revealed); $("buzzButton").disabled = !buzzing || s.attempted.includes(s.me);
    show("answerForm", !s.host && answering && s.buzzed === s.me && !s.answerSubmitted);
    show("hostControls", s.host && !revealed);
    setText("hostAnswer", `Correct answer: ${s.clue.answer || ""}`);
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
    $("finalJudgments").replaceChildren();
    if (s.host && judging) {
        setText("finalCorrect", `Correct answer: ${f.answer}`);
        f.entries.forEach(e => {
            const section = document.createElement("section"), p = document.createElement("p");
            p.textContent = `${playerName(s, e.playerId)} | Wager: ${e.wager} | Answer: ${e.answer}${e.correct === null ? "" : e.correct ? " | Correct" : " | Incorrect"}`;
            section.append(p);
            [true, false].forEach(correct => { const b = document.createElement("button"); b.textContent = correct ? "Correct" : "Incorrect"; b.disabled = e.correct !== null; b.addEventListener("click", () => send("judge_final", { playerId: e.playerId, correct })); section.append(b); });
            $("finalJudgments").append(section);
        });
        show("finishGame", f.entries.every(e => e.correct !== null));
    }
    scores("finalScoreboard", s);
}
function renderResults(s) {
    const ranked = sortedPlayers(s), best = ranked[0]?.score;
    const winners = ranked.filter(p => p.score === best).map(p => p.name);
    setText("winner", winners.length > 1 ? `Tie: ${winners.join(", ")}` : `Winner: ${winners[0] || "None"}`);
    renderList("finalRanking", ranked.map(p => `${p.name}: ${p.score} points`));
}
function bindForm(id, callback) { $(id).addEventListener("submit", e => { e.preventDefault(); const form = e.currentTarget; const data = Object.fromEntries(new FormData(form)); run(() => callback(data), form); }); }
bindForm("createForm", data => transport.create(data.name));
bindForm("joinForm", data => transport.join(data.code, data.name));
bindForm("answerForm", data => transport.send("submit_answer", { answer: data.answer }));
bindForm("wagerForm", data => transport.send("submit_wager", { wager: Number(data.wager) }));
bindForm("finalAnswerForm", data => transport.send("submit_final_answer", { answer: data.answer }));
$("startGame").onclick = () => send("start_game");
$("buzzButton").onclick = () => send("buzz");
$("correctButton").onclick = () => send("judge_answer", { correct: true });
$("wrongButton").onclick = () => send("judge_answer", { correct: false });
$("skipButton").onclick = () => send("end_clue");
$("nextClue").onclick = () => send("next_clue");
$("startFinal").onclick = () => send("start_final");
$("closeFinalStage").onclick = () => { if (confirm("Close submissions for this stage?")) send("close_final_stage"); };
$("finishGame").onclick = () => send("finish_game");
function returnHome() { if (current && !["lobby", "finished", "cancelled"].includes(current.phase) && !confirm("Leave this game? The local demo does not support rejoining after a game starts.")) return; run(() => transport.leave()); }
$("leave").onclick = returnHome;
$("playAgain").onclick = returnHome;
transport.subscribe(render);
transport.restore();
