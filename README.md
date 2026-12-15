# Live Quiz Show
 
A real-time, Jeopardy-style quiz game. A host creates a room, players join with a 6-digit code on their own devices, and the first player to buzz in gets to answer. Built for CSE 108 (Final Project) at UC Merced.
 
**Team:** Wumi Adeoti, Edwin Yan, Connor Chang, Tim Zeng
**Live demo:** https://cse108-final-project-gku9.onrender.com
 
## Features
 
- **Accounts or guests:** sign up and log in to reserve a name and reconnect from another device, or play as a guest.
- **Rooms:** the host creates a room and shares a 6-digit code (it can be hidden or copied).
- **Random boards:** each game draws 5 categories with 5 clues each (200 to 1000 points) from the question bank in `questions.json`.
- **Server-side buzzer:** the first buzz the server receives wins, so there are no ties. A player who answers wrong is locked out of that clue and the buzzers reopen.
- **Answer timer:** 10 seconds to answer by default (the host can change it). Players can type an answer, or the host can stop the timer for a spoken answer. The host judges every answer.
- **Steal:** after a wrong answer or a timeout, the next player to answer correctly earns **double points**. Each player gets **one steal per game**, and a wrong steal costs only the normal value.
- **Final round:** private wagers, hidden answers, and host judging.
- **Room settings:** the host chooses the answer time (1 to 120 seconds) and a random or custom board.
- **Custom boards:** build your own questions in the app or import a CSV (`static/quiz-template.csv` is a template). Signed-in hosts can save boards to their account.
- **Profiles:** signed-in players get stats (games, wins, accuracy, best score), match history, saved boards, and a change-password option. Only random-board games count toward stats.
- **Hidden host answers:** the host sees each correct answer only after clicking **Show answer**, so it doesn't appear when the host shares their screen.
- **Reconnecting:** a player who refreshes or loses connection rejoins the same seat. Game state is stored in the database, so it survives a server restart.
- **Host controls:** remove a player, end a clue, close the room, and start another game from the same lobby.
 
## Software stack
 
- Python, Flask, Flask-SQLAlchemy
- Flask-SocketIO (WebSockets, with `simple-websocket`)
- SQLite locally, Postgres when hosted
- HTML, CSS, and vanilla JavaScript front end
 
## Run locally
 
Requires Python 3.10 or newer.
 
```bash
git clone https://github.com/TimZ03-afk354/CSE108_Final_Project.git
cd CSE108_Final_Project
 
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
 
python app.py
```
 
Open http://127.0.0.1:5001. To play with several people on one computer, open extra browser windows (use a private window for each extra player).
 
On macOS, if port 5001 is busy, run `PORT=5002 python app.py`.
 
There are no preset accounts. Click **Sign up** to create one, or just enter a name to play as a guest. The SQLite database (`instance/quiz.db`) is created on first run. To reset it, stop the server and delete that file.
 
## How a game works
 
1. The host enters a name and clicks **Create Game**. A room code appears.
2. Players enter their name and the code to join, and appear in the lobby.
3. The host starts the game and a random player gets the first pick.
4. The player in control picks a clue and the buzzers open.
5. The first player to buzz answers within the time limit (10 seconds by default). The host marks it correct or incorrect.
   - Correct: points are added and that player picks next.
   - Incorrect: points are subtracted and the other players can buzz. A correct answer after a miss is a **steal** worth double, and each player may steal once per game.
6. When the board is cleared, the host starts the **Final Round**: players with positive scores wager, then answer.
7. The host judges the final answers and shows the results. Everyone returns to the lobby, where the host can start another game.
 
## Configuration
 
| Variable       | Purpose                                              |
|----------------|------------------------------------------------------|
| `DATABASE_URL` | Postgres connection string. Defaults to local SQLite. |
| `PORT`         | Port to listen on. Defaults to 5001 locally.         |
| `HOST`         | Address to bind locally. Defaults to 127.0.0.1.      |
 
## Tests
 
```bash
python -m unittest
```
 
The tests cover accounts, the game rules, the buzzer, steals, the answer timer, custom boards, the final round, and reconnecting.
 
## Project structure
 
```
.
├── app.py             # Flask app factory, Socket.IO commands, timers
├── game.py            # Game rules and state machine
├── models.py          # SQLAlchemy models (users, rooms, members, boards)
├── accounts.py        # Sign up, log in, and log out API
├── board_csv.py       # CSV import for custom boards
├── questions.json     # Question bank and final-round clues
├── index.html         # Page markup
├── script.js          # Front end logic
├── style.css          # Styles
├── static/            # Socket.IO client and CSV template
├── test_game.py       # Game tests
├── test_accounts.py   # Account tests
├── Procfile           # Production start command
└── requirements.txt
```
 
## Team contributions
 
| Member |  Work |
|--------|--------|
| Wumi Adeoti  |  Deployment to Render,  README, Procfile, requirements and .gitignore, final testing, Implemented steal feature, revising front/back end features |
| Tim Zeng | Front end: page structure, complete game flow (lobby, board, buzzer, final round) and UI styling |
| Edwin Yan | Back end: game logic and Socket.IO commands, login and accounts, PostgreSQL support, answer timer, room auto-return, show/copy room code button |
| Connor Chang | revising front/back end features, Testing out game features and reporting bugs/ fixes |
 
## Deploy to Render
 
1. Push the repo to GitHub.
2. Create a **Postgres** database on Render and copy its internal URL.
3. Create a **Web Service** from the repo with these settings:
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn --worker-class gthread --workers 1 --threads 100 "app:create_app()"`
   - Environment: `DATABASE_URL` set to the Postgres URL
4. Open the service URL and play a test game before the demo.
 
Use exactly **one** worker. Connected players are tracked in memory, so more workers would split rooms between them. More threads are fine.
 
The free tier sleeps when idle, so open the site a few minutes before the demo.
 
## Known limitations
 
- Connected players are tracked in memory, so the server must run as a single process.
- The host judges answers by hand; there is no automatic answer checking.
 
## License
 
Course project for educational use. The Socket.IO client is MIT licensed (see `socket.io.LICENSE`).
 
