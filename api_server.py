from flask import Flask, request, jsonify
from flask_cors import CORS
from datetime import datetime
import uuid, json, os

app = Flask(__name__, static_folder='.', static_url_path='')
CORS(app)
DB = "photos_db.json"


def load():
    if not os.path.exists(DB): return []
    with open(DB, "r", encoding="utf-8") as f: return json.load(f)

def save(data):
    with open(DB, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=2)


@app.route('/')
def index():
    return app.send_static_file('index.html')


@app.route("/api/photos", methods=["GET"])
def get_photos():
    channel_id = request.args.get("channel_id")
    user       = request.args.get("user")
    photos     = load()
    if channel_id: photos = [p for p in photos if p.get("channel_id") == channel_id]
    if user:       photos = [p for p in photos if user.lower() in p.get("discord_user","").lower()]
    photos.sort(key=lambda p: p.get("created_at",""), reverse=True)
    return jsonify(photos), 200


@app.route("/api/photos", methods=["POST"])
def add_photo():
    body = request.json or {}
    if not body.get("image_url") or not body.get("channel_id"):
        return jsonify({"error": "image_url e channel_id sao obrigatorios"}), 400

    db = load()

    exists = any(
        p["image_url"] == body["image_url"] and p["channel_id"] == body["channel_id"]
        for p in db
    )
    if exists:
        return jsonify({"skipped": True}), 200

    photo = {
        "id":              str(uuid.uuid4())[:8],
        "discord_user":    body.get("discord_user", "Desconhecido"),
        "discord_user_id": body.get("discord_user_id", ""),
        "channel_id":      body["channel_id"],
        "channel_name":    body.get("channel_name", ""),
        "thread_name":     body.get("thread_name", ""),
        "image_url":       body["image_url"],
        "title":           body.get("title", "Sem titulo"),
        "created_at":      datetime.utcnow().isoformat() + "Z",
    }
    db.append(photo)
    save(db)
    return jsonify(photo), 201


@app.route("/api/photos/<pid>", methods=["DELETE"])
def del_photo(pid):
    db     = load()
    new_db = [p for p in db if p["id"] != pid]
    if len(new_db) == len(db): return jsonify({"error": "nao encontrado"}), 404
    save(new_db)
    return jsonify({"deleted": pid}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3000))
    app.run(host="0.0.0.0", port=port, debug=False)
