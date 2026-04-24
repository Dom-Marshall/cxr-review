import os
import json
import csv
import random
from datetime import datetime
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, render_template, send_file

app = Flask(__name__)

IMAGE_DIR = Path(__file__).parent / "images_review_1"
DATA_DIR = Path(os.environ.get("DATA_DIR", str(Path(__file__).parent / "data")))
QUEUES_DIR = DATA_DIR / "queues"
RESPONSES_CSV = DATA_DIR / "responses.csv"
REPEATS_PER_IMAGE = 2

DATA_DIR.mkdir(exist_ok=True)
QUEUES_DIR.mkdir(exist_ok=True)

if not RESPONSES_CSV.exists():
    with open(RESPONSES_CSV, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["username", "image_id", "response", "presentation_number", "timestamp"])


def get_images():
    return sorted([p.name for p in IMAGE_DIR.glob("*.png")], key=lambda x: int(x.split(".")[0]))


def build_queue(images):
    """Build a shuffled list with no consecutive duplicates where each image appears REPEATS_PER_IMAGE times."""
    items = images * REPEATS_PER_IMAGE
    random.shuffle(items)
    # Fix consecutive duplicates with a simple swap pass
    for i in range(1, len(items)):
        if items[i] == items[i - 1]:
            # Find a swap candidate
            for j in range(i + 1, len(items)):
                if items[j] != items[i - 1] and (j + 1 >= len(items) or items[j + 1] != items[i]):
                    items[i], items[j] = items[j], items[i]
                    break
    return items


def load_queue(username):
    path = QUEUES_DIR / f"{username}.json"
    if path.exists():
        with open(path) as f:
            return json.load(f)
    images = get_images()
    queue = build_queue(images)
    data = {"queue": queue, "index": 0}
    save_queue(username, data)
    return data


def save_queue(username, data):
    path = QUEUES_DIR / f"{username}.json"
    with open(path, "w") as f:
        json.dump(data, f)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/start", methods=["POST"])
def start():
    body = request.get_json()
    username = body.get("username", "").strip()
    if not username:
        return jsonify({"error": "Username required"}), 400
    data = load_queue(username)
    total = len(data["queue"])
    done = data["index"]
    return jsonify({"username": username, "done": done, "total": total})


@app.route("/api/next", methods=["POST"])
def next_image():
    body = request.get_json()
    username = body.get("username", "").strip()
    if not username:
        return jsonify({"error": "Username required"}), 400
    data = load_queue(username)
    idx = data["index"]
    queue = data["queue"]
    if idx >= len(queue):
        return jsonify({"done": True})
    image_id = queue[idx]
    presentation_number = queue[:idx + 1].count(image_id)
    return jsonify({
        "done": False,
        "image_id": image_id,
        "index": idx,
        "total": len(queue),
        "presentation_number": presentation_number,
    })


@app.route("/api/respond", methods=["POST"])
def respond():
    body = request.get_json()
    username = body.get("username", "").strip()
    image_id = body.get("image_id", "").strip()
    response = body.get("response", "").strip()

    if not username or not image_id or response not in ("real", "synthetic"):
        return jsonify({"error": "Invalid submission"}), 400

    data = load_queue(username)
    idx = data["index"]
    queue = data["queue"]

    if idx >= len(queue) or queue[idx] != image_id:
        return jsonify({"error": "Image mismatch — possible duplicate submission"}), 409

    presentation_number = queue[:idx + 1].count(image_id)
    timestamp = datetime.utcnow().isoformat()

    with open(RESPONSES_CSV, "a", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([username, image_id, response, presentation_number, timestamp])

    data["index"] = idx + 1
    save_queue(username, data)

    next_idx = data["index"]
    if next_idx >= len(queue):
        return jsonify({"done": True, "total": len(queue)})

    next_image_id = queue[next_idx]
    next_pres = queue[:next_idx + 1].count(next_image_id)
    return jsonify({
        "done": False,
        "image_id": next_image_id,
        "index": next_idx,
        "total": len(queue),
        "presentation_number": next_pres,
    })


@app.route("/images/<filename>")
def serve_image(filename):
    return send_from_directory(IMAGE_DIR, filename)


@app.route("/download")
def download():
    if not RESPONSES_CSV.exists():
        return "No responses yet.", 404
    return send_file(RESPONSES_CSV, as_attachment=True, download_name="cxr_responses.csv", mimetype="text/csv")


@app.route("/api/stats")
def stats():
    """Summary stats for all users."""
    results = {}
    if RESPONSES_CSV.exists():
        with open(RESPONSES_CSV) as f:
            reader = csv.DictReader(f)
            for row in reader:
                u = row["username"]
                results.setdefault(u, {"total": 0, "real": 0, "synthetic": 0})
                results[u]["total"] += 1
                results[u][row["response"]] += 1
    # Add queue progress
    for username, info in results.items():
        path = QUEUES_DIR / f"{username}.json"
        if path.exists():
            with open(path) as f:
                q = json.load(f)
            info["progress"] = q["index"]
            info["queue_total"] = len(q["queue"])
    return jsonify(results)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
