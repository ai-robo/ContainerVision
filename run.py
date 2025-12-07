# run.py
import os
from typing import Dict, Any
from flask import Flask, render_template, jsonify, abort, request
from flask_socketio import SocketIO, emit
from pathlib import Path
from werkzeug.utils import secure_filename

app = Flask(__name__, static_folder="static", template_folder="templates")
socketio = SocketIO(app, cors_allowed_origins="*")

# ограничение на размер файла (например, до 8 МБ)
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024  # 8 MB
UPLOAD_ROOT = Path(app.static_folder) / "uploads"    # .../static/uploads
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

# ---- Хранилище (in-memory) ----
# ключ: container_id -> dict
CONTAINERS: Dict[str, Dict[str, Any]] = {
    "zelenograd-828": {
        "id": "zelenograd-828",
        "address": "Зеленоград, корп. 828",
        "fill_percent": 10,
        "updated_at": "04.11.2025 12:30",
        "image_key": None,
    },
    "zelenograd-839": {
        "id": "zelenograd-839",
        "address": "Зеленоград, корп. 839",
        "fill_percent": 100,
        "updated_at": "04.11.2025 12:35",
        "image_key": "demo/zelenograd-839_2025-11-04_1235.jpg",
    },
    "zelenograd-931": {
        "id": "zelenograd-931",
        "address": "Зеленоград, корп. 931",
        "fill_percent": 38,
        "updated_at": "04.11.2025 11:20",
        "image_key": None,
    },
    "zelenograd-912": {
        "id": "zelenograd-912",
        "address": "Зеленоград, корп. 912",
        "fill_percent": 78,
        "updated_at": "04.11.2025 11:50",
        "image_key": "demo/zelenograd-912_2025-11-04_1150.jpg",
    },
    "zelenograd-1023": {
        "id": "zelenograd-1023",
        "address": "Зеленоград, корп. 1023",
        "fill_percent": 65,
        "updated_at": "04.11.2025 12:12",
        "image_key": "demo/zelenograd-1023_2025-11-04_1212.jpg",
    },
}

def get_bucket_color(p: int) -> str:
    """Цвет по диапазону для SVG-заливки."""
    if p < 40:
        return "#69c24a"   # green
    if p < 70:
        return "#f1c933"   # yellow
    if p < 90:
        return "#f39c12"   # orange
    return "#e74c3c"       # red

@app.get("/")
def index():
    data = sorted(CONTAINERS.values(), key=lambda x: x["address"])
    return render_template("index.html", containers=data)

@app.get("/container/<cid>")
def detail(cid):
    c = CONTAINERS.get(cid)
    if not c:
        abort(404)
    return render_template("detail.html", c=c)

@app.get("/data/containers")
def data_containers():
    """Полезно для отладки/фоллбэка."""
    return jsonify(sorted(CONTAINERS.values(), key=lambda x: x["address"]))

@app.post("/ingest/event")
def ingest_event():
    """
    Приём телеметрии от клиента.
    Ожидает JSON:
    {
      "id": "zelenograd-828",
      "address": "Зеленоград, корп. 828",
      "fill_percent": 38,
      "updated_at": "04.11.2025 12:30",
      "image_key": "demo/..." | null | отсутствует
    }
    """
    data = request.get_json(silent=True) or {}
    required = {"id", "address", "fill_percent", "updated_at"}
    if not required.issubset(data.keys()):
        return {"error": "invalid payload"}, 400

    cid = data["id"]
    # нормализуем поля
    try:
        fp = int(data["fill_percent"])
    except Exception:
        return {"error": "fill_percent must be int"}, 400

    item = CONTAINERS.get(cid, {"id": cid})
    item["address"] = data["address"]
    item["fill_percent"] = max(0, min(100, fp))
    item["updated_at"] = str(data["updated_at"])
    item["image_key"] = data.get("image_key")  # может отсутствовать

    CONTAINERS[cid] = item

    # Рассылаем фронту живое событие
    socketio.emit("state_update", item, namespace="/events")

    return {"ok": True}, 200

@app.post("/ingest/photo")
def ingest_photo():
    form = request.form
    files = request.files

    cid = form.get("id")
    updated_at = form.get("updated_at")
    fill_percent = form.get("fill_percent")
    address = form.get("address")

    if not cid or not updated_at or fill_percent is None:
        return {"error": "missing required fields (id, updated_at, fill_percent)"}, 400

    try:
        fp = int(fill_percent)
        fp = max(0, min(100, fp))
    except Exception:
        return {"error": "fill_percent must be int"}, 400

    img = files.get("image")
    if not img:
        return {"error": "missing file 'image'"}, 400

    # безопасное имя
    orig_name = secure_filename(img.filename or "upload.jpg")
    if not orig_name.lower().endswith((".jpg", ".jpeg", ".png")):
        # если без расширения — добавим .jpg
        if "." not in orig_name:
            orig_name += ".jpg"

    # папка контейнера
    dest_dir = UPLOAD_ROOT / cid
    dest_dir.mkdir(parents=True, exist_ok=True)

    # сохраняем
    dest_path = dest_dir / orig_name
    img.save(dest_path)

    # ключ для шаблона: ОТ papки static/
    image_key = str(dest_path.relative_to(app.static_folder)).replace("\\", "/")
    # т.е. здесь будет: uploads/<cid>/<filename>.jpg

    # обновляем запись
    item = CONTAINERS.get(cid, {"id": cid})
    item["address"] = address or item.get("address") or cid
    item["fill_percent"] = fp
    item["updated_at"] = updated_at
    item["image_key"] = image_key
    CONTAINERS[cid] = item
    
    app.logger.info("Saved photo: %s; image_key: %s", dest_path, image_key)

    # пушим фронту обновление
    socketio.emit("state_update", item, namespace="/events")

    return {"ok": True, "image_key": image_key}, 200

@app.get("/healthz")
def healthz():
    return "ok", 200

