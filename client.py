#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Container Vision — простейший клиент для Orange Pi.

Функции:
- send_event(): отправка JSON-телеметрии на /ingest/event (каждые 5 сек)
- send_photo(): отправка JPEG на /ingest/photo (только при переходе порога)
- threshold_bucket(): вычисление диапазона для процента (lt40 / 40-70 / 70-90 / gt90)

Как интегрировать реальную камеру:
- реализуйте get_latest_frame_path() так, чтобы он возвращал путь к свежему кадру,
  или замените capture_and_prepare_image() на код вашей камеры (cv2, libcamera и т.п.).
"""

import os
import time
import json
import shutil
import logging
import requests
from datetime import datetime
from typing import Optional, Tuple
from pathlib import Path
from PIL import Image

# ------------------------------
# Конфигурация
# ------------------------------

SERVER_BASE = "https://containervision-samike.amvera.io/"
EVENT_URL = f"{SERVER_BASE}/ingest/event"
PHOTO_URL = f"{SERVER_BASE}/ingest/photo"

CONTAINER_ID = os.environ.get("CV_CONTAINER_ID", "zelenograd-828")
ADDRESS = os.environ.get("CV_ADDRESS", "Зеленоград, корп. 828")

# Токен авторизации (если проверять на сервере заголовок Authorization)
AUTH_TOKEN = os.environ.get("CV_TOKEN", "")  # оставить пустым, если не нужен

# Локальные директории буфера
BASE_DIR = Path(os.environ.get("CV_BASE_DIR", "/tmp/container-vision"))
OUT_DIR = BASE_DIR / "outgoing" / CONTAINER_ID
SENT_DIR = BASE_DIR / "sent" / CONTAINER_ID  # опционально переносить сюда после успеха
FRAME_PATH = "/tmp/container-vision/image.jpg"

# Параметры отправки
SEND_INTERVAL_SEC = 5
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 10
MAX_RETRIES = 3

# Параметры сжатия изображения
MAX_LONG_SIDE = 960         # пикселей (длинная сторона)
JPEG_QUALITY = 72           # 60-80 — нормальный баланс
JPEG_OPTIMIZE = True

# ------------------------------
# Логирование
# ------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

# ------------------------------
# Утилиты
# ------------------------------

def ensure_dirs() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SENT_DIR.mkdir(parents=True, exist_ok=True)

def now_str_for_event() -> str:
    # формат как просили: "дд.мм.гггг чч:мм:сс"
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")

def timestamp_for_filename() -> str:
    # удобно для имени файла и сортировки: YYYYMMDD-HHMMSS
    return datetime.now().strftime("%Y%m%d-%H%M%S")

def threshold_bucket(p: int) -> str:
    """Возвращает имя диапазона для процента заполненности."""
    if p < 40:
        return "lt40"
    if p < 70:
        return "40-70"
    if p < 90:
        return "70-90"
    return "gt90"

def build_image_name(container_id: str, pct: int) -> str:
    """Собирает удобочитаемое имя файла для снимка."""
    ts = timestamp_for_filename()
    st = threshold_bucket(pct)
    return f"{container_id}__{ts}__state-{st}__p-{pct}.jpg"

def headers_json() -> dict:
    h = {"Content-Type": "application/json"}
    if AUTH_TOKEN:
        h["Authorization"] = f"Bearer {AUTH_TOKEN}"
    return h

def headers_multipart() -> dict:
    h = {}
    if AUTH_TOKEN:
        h["Authorization"] = f"Bearer {AUTH_TOKEN}"
    return h

# ------------------------------
# Заглушки для интеграции с реальным источником данных
# ------------------------------

def get_fill_percent() -> int:
    """
    Верните здесь реальный процентаж (0..100) — из вашей логики/модели.
    Для демо сделаем простую "пилу".
    """
    # сохраняем состояние между вызовами в атрибуте функции
    p = getattr(get_fill_percent, "_p", 35)
    direction = getattr(get_fill_percent, "_d", +1)

    p += direction * 6
    if p >= 100:
        p = 100
        direction = -1
    elif p <= 5:
        p = 5
        direction = +1

    setattr(get_fill_percent, "_p", p)
    setattr(get_fill_percent, "_d", direction)
    return int(p)

def get_latest_frame_path() -> Optional[Path]:
    """
    Верните путь к свежему кадру от камеры.
    В демо — None (чтобы показать, что мы сохраняем кадр сами).
    В реальной жизни здесь может быть путь, созданный вашей камерой.
    """
    return Path(FRAME_PATH)

def capture_and_prepare_image(pct: int) -> Path:
    """
    1) Берёт последний кадр (или делает заглушку).
    2) Даунскейлит до MAX_LONG_SIDE.
    3) Сохраняет JPEG в OUT_DIR под правильным именем.
    Возвращает путь к сохранённому .jpg.
    """
    ensure_dirs()

    # Если камера уже кладёт файл — используйте его
    frame_path = get_latest_frame_path()

    # Если нет реального кадра — создадим простую-заглушку (цветной прямоугольник)
    if frame_path is None:
        img = Image.new("RGB", (1280, 720), (240, 242, 245))
        # рисуем примитивную цветную полоску по высоте процента
        from PIL import ImageDraw
        draw = ImageDraw.Draw(img)
        filled_h = int(img.height * max(0, min(100, pct)) / 100)
        # цвет по бакету
        color = (105, 194, 74) if pct < 40 else (241, 201, 51) if pct < 70 else (243, 156, 18) if pct < 90 else (231, 76, 60)
        draw.rectangle([0, img.height - filled_h, img.width, img.height], fill=color)
    else:
        img = Image.open(frame_path).convert("RGB")

    # Имя файла
    fname = build_image_name(CONTAINER_ID, pct)
    out_path = OUT_DIR / fname

    # Сохранение JPEG
    img.save(
        out_path,
        format="JPEG",
        quality=JPEG_QUALITY,
        optimize=JPEG_OPTIMIZE,
        progressive=True,
    )
    return out_path

# ------------------------------
# Отправка на сервер
# ------------------------------

def send_event(pct: int) -> bool:
    """Отправляет JSON-телеметрию на /ingest/event."""
    payload = {
        "id": CONTAINER_ID,
        "address": ADDRESS,
        "fill_percent": int(pct),
        "updated_at": now_str_for_event(),
        # image_key здесь не нужен: фото уходит отдельно на /ingest/photo
    }
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.post(
                EVENT_URL,
                headers=headers_json(),
                data=json.dumps(payload, ensure_ascii=False),
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            )
            if r.status_code == 200:
                logging.info("EVENT OK %s", payload)
                return True
            else:
                logging.warning("EVENT HTTP %s: %s", r.status_code, r.text[:200])
        except Exception as e:
            logging.warning("EVENT error (try %s/%s): %s", attempt, MAX_RETRIES, e)
        time.sleep(min(2 ** attempt, 10))
    return False

def send_photo(pct: int) -> Tuple[bool, Optional[str]]:
    """
    Отправляет JPEG на /ingest/photo (multipart/form-data).
    Возвращает (успех, локальный_путь_к_файлу | None).
    """
    # 1) Сформировать локальный JPEG (даунскейл, имя)
    jpg_path = capture_and_prepare_image(pct)

    # 2) Сформировать form-data
    data = {
        "id": CONTAINER_ID,
        "updated_at": now_str_for_event(),
        "fill_percent": str(int(pct)),
        "state": threshold_bucket(int(pct)),
        "address": ADDRESS,  # можно и не слать, но полезно
    }
    files = {
        "image": (jpg_path.name, open(jpg_path, "rb"), "image/jpeg")
    }

    # 3) Отправить
    ok = False
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.post(
                PHOTO_URL,
                headers=headers_multipart(),
                data=data,
                files=files,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            )
            if r.status_code == 200:
                logging.info("PHOTO OK %s", jpg_path.name)
                ok = True
                break
            else:
                logging.warning("PHOTO HTTP %s: %s", r.status_code, r.text[:200])
        except Exception as e:
            logging.warning("PHOTO error (try %s/%s): %s", attempt, MAX_RETRIES, e)
        time.sleep(min(2 ** attempt, 10))

    # 4) Переместить файл в sent/ при успехе (опционально)
    try:
        files["image"][1].close()
    except Exception:
        pass

    if ok:
        try:
            SENT_DIR.mkdir(parents=True, exist_ok=True)
            shutil.move(str(jpg_path), SENT_DIR / jpg_path.name)
        except Exception as e:
            logging.warning("move to sent/ failed: %s", e)

    return ok, str(jpg_path)

# ------------------------------
# Главный цикл
# ------------------------------

def main():
    logging.info("Client starting for %s (%s)", CONTAINER_ID, ADDRESS)
    ensure_dirs()

    last_bucket = None

    while True:
        pct = get_fill_percent()

        # 1) JSON-событие — каждый цикл
        send_event(pct)

        # 2) Фото — только при переходе порога
        current_bucket = threshold_bucket(pct)
        if current_bucket != last_bucket:
            ok, path = send_photo(pct)
            if ok:
                last_bucket = current_bucket
        else:
            logging.debug("No photo (same bucket %s)", current_bucket)

        time.sleep(SEND_INTERVAL_SEC)

if __name__ == "__main__":
    main()

