# Live Quiz Show

A multiplayer quiz for CSE 108. One host runs the board and judges answers. Players join with a six-digit code, compete for the first buzz, and wager in the final round.

## Run locally

Use Python 3.10 or newer. From the project directory on macOS or Linux, run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5001](http://127.0.0.1:5001). Flask serves the page and Socket.IO connections together. Opening `index.html` directly or through Live Server skips the backend.

To play on multiple devices on the same trusted network, start the server with `HOST=0.0.0.0 python app.py`. On each device, open the host computer’s LAN address using port 5001, for example `http://192.168.1.10:5001`. Set `PORT` to change the port.

## Try a game

1. Create a room. Open two fresh tabs or separate browsers and join with different names and the room code.
2. Start the game as host. The host or the designated player selects a clue.
3. Buzz in as a player. The host can judge a typed or spoken response. A wrong answer deducts points and gives the other players a chance. The host can also end a question.
4. Return to the board and start the final round. Players with positive scores submit wagers, then answers. The host can close either stage early. Missing wagers count as zero and missing answers count as incorrect.
5. Judge the final answers and select **Show Results**. Everyone automatically returns to the same lobby, where the winner and final scores stay visible until the host selects **Start Next Game**. The room code stays the same and each new game starts with a fresh board and zero scores.

## Adding questions

When the host selects **Start Game**, the server picks five different categories, five questions per category, and one final clue. Each game gets a fresh draw, so some questions may repeat across games. SQLite saves the draw for everyone in the room.

Edit [questions.json](questions.json) and restart Flask to use new questions in future games.

- Add a `["Question?", "Answer"]` pair to a category’s `clues` list. Keep easier questions first. The five selected questions stay in that order for 200 through 1,000 points.
- To add a category, copy an object in `board`, give it a unique `name`, and include at least five distinct clues.
- To add a final question, append an object with `category`, `question`, and `answer` to `finalClues`.
