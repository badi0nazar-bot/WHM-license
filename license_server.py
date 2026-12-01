import json
import os
import threading
import time
from datetime import datetime, timezone
from flask import Flask, jsonify, request

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(BASE_DIR, "licenses_state.json")
STATE_LOCK = threading.Lock()

# duration_seconds:
# 86400 = يوم واحد (24 ساعة)
# 2592000 = 30 يوم
# None = مدى الحياة
DEFAULT_KEYS = {
    "WHM-DAY-101": {
        "hwid": None,
        "active": True,
        "duration_seconds": 86400,
        "activated_at": None,
        "expires_at_ts": None,
        "label": "يوم واحد",
    },
    "WHM-MONTH-303": {
        "hwid": None,
        "active": True,
        "duration_seconds": 2592000,
        "activated_at": None,
        "expires_at_ts": None,
        "label": "30 يوم",
    },
    "WHM-LIFE-999": {
        "hwid": None,
        "active": True,
        "duration_seconds": None,
        "activated_at": None,
        "expires_at_ts": None,
        "label": "مدى الحياة",
    },
}


def format_remaining(expires_at_ts: float | None, label: str) -> str:
    if expires_at_ts is None:
        return label or "مدى الحياة"
    rem = int(expires_at_ts - time.time())
    if rem <= 0:
        return "منتهي"
    days, rem = divmod(rem, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    dt_str = datetime.fromtimestamp(expires_at_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"{days}ي {hours}س {minutes}د (ينتهي: {dt_str})"


def load_keys_db() -> dict:
    db = {k.upper(): dict(v) for k, v in DEFAULT_KEYS.items()}
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            for k, v in saved.items():
                ku = str(k).upper()
                if ku in db:
                    db[ku]["hwid"] = v.get("hwid", db[ku]["hwid"])
                    db[ku]["active"] = bool(v.get("active", db[ku]["active"]))
                    db[ku]["duration_seconds"] = v.get("duration_seconds", db[ku]["duration_seconds"])
                    db[ku]["activated_at"] = v.get("activated_at", db[ku]["activated_at"])
                    db[ku]["expires_at_ts"] = v.get("expires_at_ts", db[ku]["expires_at_ts"])
                    db[ku]["label"] = v.get("label", db[ku]["label"])
                else:
                    db[ku] = {
                        "hwid": v.get("hwid"),
                        "active": bool(v.get("active", True)),
                        "duration_seconds": v.get("duration_seconds"),
                        "activated_at": v.get("activated_at"),
                        "expires_at_ts": v.get("expires_at_ts"),
                        "label": v.get("label", "مخصص"),
                    }
        except Exception:
            pass
    return db


def save_keys_db(db: dict):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


KEYS_DB = load_keys_db()


@app.route("/")
def home():
    return "WHM License Server is Running!", 200


@app.route("/verify", methods=["POST"])
def verify():
    data = request.get_json(silent=True) or {}
    key = str(data.get("key", "")).strip().upper()
    hwid = str(data.get("hwid", "")).strip()

    if not key or not hwid or len(hwid) < 16:
        return jsonify({"valid": False, "reason": "بيانات التحقق أو بصمة الجهاز ناقصة."}), 400

    now = time.time()

    with STATE_LOCK:
        record = KEYS_DB.get(key)
        if not record or not record.get("active", False):
            return jsonify({"valid": False, "reason": "المفتاح غير صالح أو موقوف."}), 403

        # التحقق من انتهاء المدة إذا كان قد تم تفعيله مسبقاً
        expires_at_ts = record.get("expires_at_ts")
        if expires_at_ts is not None and now >= float(expires_at_ts):
            return jsonify({"valid": False, "reason": "انتهت مدة صلاحية هذا الرمز."}), 403

        bound_hwid = record.get("hwid")
        duration = record.get("duration_seconds")

        # أول تفعيل للمفتاح: ربط الجهاز وبدء احتساب المدة من الآن
        if not bound_hwid:
            record["hwid"] = hwid
            record["activated_at"] = now
            if duration is not None:
                record["expires_at_ts"] = now + float(duration)
            else:
                record["expires_at_ts"] = None
            save_keys_db(KEYS_DB)
            return jsonify({
                "valid": True,
                "expires_at": format_remaining(record.get("expires_at_ts"), record.get("label", "")),
                "reason": "تم تفعيل الرمز وبدء احتساب مدته على هذا الجهاز.",
            }), 200

        # التحقق من مطابقة الجهاز
        if bound_hwid != hwid:
            return jsonify({
                "valid": False,
                "reason": "هذا الرمز مرتبط بجهاز آخر ولا يمكن مشاركته.",
            }), 403

        return jsonify({
            "valid": True,
            "expires_at": format_remaining(record.get("expires_at_ts"), record.get("label", "")),
            "reason": "تم التحقق بنجاح.",
        }), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)