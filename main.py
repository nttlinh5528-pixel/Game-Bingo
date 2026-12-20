from flask import Flask, render_template, request, jsonify
import random
import sqlite3
from datetime import datetime
from pathlib import Path

app = Flask(__name__)
DB_PATH = Path(__file__).resolve().parent / "leaderboard.db"

state = {
    "n": 5,
    "player_board": [],
    "robot_board": [],
    "player_marked": [],
    "robot_marked": [],
    "player_lines": 0,
    "robot_lines": 0,
    "robot_order": [],
    "robot_idx": 0,
    "phase": "player_pick",
    "pending_robot_num": None,
    "winner": None,
    "recorded": False,
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS leaderboard (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                board_size INTEGER NOT NULL,
                result TEXT NOT NULL,
                player_lines INTEGER NOT NULL,
                robot_lines INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
        """)


def record_match_result():
    if state["winner"] is None or state["recorded"]:
        return
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO leaderboard (board_size, result, player_lines, robot_lines, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                state["n"],
                state["winner"],
                state["player_lines"],
                state["robot_lines"],
                datetime.now().strftime("%d/%m %H:%M"),
            ),
        )
    state["recorded"] = True


def get_leaderboard(limit=10):
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT id, board_size, result, player_lines, robot_lines, created_at
            FROM leaderboard
            ORDER BY
                CASE result WHEN 'player' THEN 0 WHEN 'draw' THEN 1 ELSE 2 END,
                player_lines DESC,
                id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        stats_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN result = 'player' THEN 1 ELSE 0 END) AS wins,
                SUM(CASE WHEN result = 'draw' THEN 1 ELSE 0 END) AS draws,
                SUM(CASE WHEN result = 'robot' THEN 1 ELSE 0 END) AS losses
            FROM leaderboard
            """
        ).fetchone()

    items = [dict(r) for r in rows]
    stats = {
        "total": stats_row["total"] or 0,
        "wins": stats_row["wins"] or 0,
        "draws": stats_row["draws"] or 0,
        "losses": stats_row["losses"] or 0,
    }
    return items, stats


def init_game(size=5):
    size = int(size)
    if size not in (5, 7, 10):
        size = 5

    player_board = list(range(1, size * size + 1))
    robot_board = list(range(1, size * size + 1))
    robot_order = list(range(1, size * size + 1))
    random.shuffle(player_board)
    random.shuffle(robot_board)
    random.shuffle(robot_order)

    state.update({
        "n": size,
        "player_board": player_board,
        "robot_board": robot_board,
        "player_marked": [False] * (size * size),
        "robot_marked": [False] * (size * size),
        "player_lines": 0,
        "robot_lines": 0,
        "robot_order": robot_order,
        "robot_idx": 0,
        "phase": "player_pick",
        "pending_robot_num": None,
        "winner": None,
        "recorded": False,
    })


def count_bingo_lines(marked, n):
    count = 0
    for r in range(n):
        if all(marked[r * n + c] for c in range(n)):
            count += 1
    for c in range(n):
        if all(marked[r * n + c] for r in range(n)):
            count += 1
    if all(marked[i * n + i] for i in range(n)):
        count += 1
    if all(marked[i * n + (n - 1 - i)] for i in range(n)):
        count += 1
    return count


def mark_number_on_board(board, marked, num):
    idx = board.index(num)
    marked[idx] = True
    return idx


def check_winner():
    p_win = state["player_lines"] >= 5
    r_win = state["robot_lines"] >= 5
    if p_win and r_win:
        state["winner"] = "draw"
        state["phase"] = "ended"
    elif p_win:
        state["winner"] = "player"
        state["phase"] = "ended"
    elif r_win:
        state["winner"] = "robot"
        state["phase"] = "ended"

    if state["winner"] is not None:
        record_match_result()


def update_scores():
    n = state["n"]
    state["player_lines"] = count_bingo_lines(state["player_marked"], n)
    state["robot_lines"] = count_bingo_lines(state["robot_marked"], n)
    check_winner()


def build_response(extra=None):
    data = {
        "n": state["n"],
        "player_board": state["player_board"],
        "player_marked": state["player_marked"],
        "player_lines": state["player_lines"],
        "robot_lines": state["robot_lines"],
        "phase": state["phase"],
        "pending_robot_num": state["pending_robot_num"],
        "winner": state["winner"],
    }
    if state["winner"] is not None:
        data["robot_board"] = state["robot_board"]
        data["robot_marked"] = state["robot_marked"]
    if extra:
        data.update(extra)
    return jsonify(data)


init_db()


@app.route("/")
def index():
    init_game(5)
    return render_template("index.html", n=state["n"], list_num=state["player_board"])


@app.route("/reset-game", methods=["POST"])
def reset_game():
    data = request.get_json() or {}
    size = int(data.get("size", 5))
    init_game(size)
    return build_response()


@app.route("/api/cell", methods=["POST"])
def click_cell():
    if state["phase"] == "ended":
        return build_response({"action": "ended"})

    data = request.get_json() or {}
    row = int(data["row"])
    col = int(data["col"])
    n = state["n"]
    idx = row * n + col

    if idx < 0 or idx >= n * n:
        return jsonify({"error": "Invalid cell"}), 400

    clicked_num = state["player_board"][idx]

    if state["phase"] == "player_confirm":
        target = state["pending_robot_num"]
        if clicked_num == target:
            state["player_marked"][idx] = True
            update_scores()
            if state["winner"] is None:
                state["phase"] = "player_pick"
                state["pending_robot_num"] = None
            return build_response({
                "action": "confirm_correct",
                "num": target,
            })
        else:
            return build_response({
                "action": "confirm_wrong",
                "num": target,
            })

    if state["phase"] == "player_pick":
        if state["player_marked"][idx]:
            return build_response({"action": "already_marked"})

        state["player_marked"][idx] = True
        mark_number_on_board(state["robot_board"], state["robot_marked"], clicked_num)
        update_scores()

        if state["winner"] is None:
            state["phase"] = "robot_wait"

        return build_response({
            "action": "player_picked",
            "num": clicked_num,
        })

    return build_response({"action": "ignored"})


@app.route("/robot-turn", methods=["POST"])
def robot_turn():
    if state["phase"] != "robot_wait":
        return build_response({"action": "ignored"})

    next_num = None
    while state["robot_idx"] < len(state["robot_order"]):
        candidate = state["robot_order"][state["robot_idx"]]
        state["robot_idx"] += 1
        r_idx = state["robot_board"].index(candidate)
        if not state["robot_marked"][r_idx]:
            next_num = candidate
            state["robot_marked"][r_idx] = True
            break

    if next_num is None:
        update_scores()
        return build_response({"action": "no_move"})

    state["pending_robot_num"] = next_num
    update_scores()

    if state["winner"] is None:
        state["phase"] = "player_confirm"

    return build_response({
        "action": "robot_picked",
        "num": next_num,
    })


@app.route("/api/leaderboard", methods=["GET"])
def api_leaderboard():
    items, stats = get_leaderboard(limit=10)
    return jsonify({"items": items, "stats": stats})


@app.route("/api/leaderboard/clear", methods=["POST"])
def api_leaderboard_clear():
    with get_db() as conn:
        conn.execute("DELETE FROM leaderboard")
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True)
