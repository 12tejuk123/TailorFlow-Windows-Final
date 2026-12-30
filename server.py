#!/usr/bin/env python3
"""
TailorFlow - Local-First Tailor Inventory & Shop Management Software
Zero external dependencies required (uses Python 3 standard library + SQLite WAL).
Run: python3 server.py
Open: http://127.0.0.1:8765
"""

import csv
import hashlib
import platform
import uuid
import datetime as dt
import io
import json
import os
import shutil
import socket
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import sys
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    STATIC_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR)) / "static"
else:
    BASE_DIR = Path(__file__).resolve().parent
    STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "data"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "tailorflow.db"
HOST = os.environ.get("TAILORFLOW_HOST", "0.0.0.0")
PORT = int(os.environ.get("TAILORFLOW_PORT", "8765"))

STAGES = ["Received", "Cut", "Stitch", "Iron", "Ready", "Delivered"]

DEFAULT_SETTINGS = {
    "shop_name": "[Your Tailor Shop Name]",
    "shop_phone": "[Shop Phone]",
    "shop_address": "[Shop Address]",
    "shop_hours": "Mon-Sat, 10:00 AM - 8:30 PM",
    "gstin": "",
    "gst_enabled": "0",
    "gst_rate": "12",
    "currency": "₹",
    "default_language": "en-IN",
    "barcode_prefix": "TF",
    "label_size": "50x25",
    # WhatsApp Business Cloud API (Optional - works with wa.me link without keys)
    "wa_enabled": "0",
    "wa_phone_number_id": "",
    "wa_access_token": "",
    "wa_verify_token": "tailorflow_verify_2026",
    # Human-Voice Calling Agent (Optional - Exotel / Twilio + Sarvam AI / ElevenLabs)
    "voice_enabled": "0",
    "voice_provider": "exotel",
    "voice_webhook_url": "",
    "exotel_sid": "",
    "exotel_api_key": "",
    "exotel_api_token": "",
    "exotel_caller_id": "",
    "tts_provider": "sarvam",
    "tts_api_key": "",
    "tts_voice": "meera",
    "auto_queue_on_ready": "1",
    "auto_backup_daily": "1",
    "offline_mode": "1",
    "shop_id": "",
    "sync_passkey": "",
    "cloud_sync_url": "",
    "cloud_api_key": "",
    "trial_start_ms": "",
    "last_seen_ms": "",
    "amc_year": "0",
    "amc_expiry_ms": "0",
}

MEASUREMENT_TEMPLATES = {
    "Shirt": ["Neck", "Chest", "Waist", "Shoulder", "Sleeve Length", "Shirt Length", "Cuff", "Armhole"],
    "Trouser": ["Waist", "Hip", "Thigh", "Knee", "Bottom Opening", "Outseam Length", "Inseam", "Rise"],
    "Kurta": ["Neck", "Chest", "Waist", "Hip", "Shoulder", "Sleeve Length", "Kurta Length", "Chalk Open"],
    "Blouse": ["Bust", "Waist", "Shoulder", "Front Neck", "Back Neck", "Sleeve Length", "Armhole", "Blouse Length", "Apex Point"],
    "Suit / Blazer": ["Neck", "Chest", "Stomach", "Hip", "Shoulder", "Sleeve Length", "Jacket Length", "Cross Back"],
    "Salwar / Churidar": ["Waist", "Hip", "Length", "Knee", "Ankle / Bottom", "Crotch"],
    "Custom": ["Chest / Bust", "Waist", "Hip", "Shoulder", "Length", "Sleeve"],
}

db_lock = threading.Lock()


def now_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today_str() -> str:
    return dt.date.today().isoformat()


def get_conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    with db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_code TEXT UNIQUE,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                email TEXT DEFAULT '',
                address TEXT DEFAULT '',
                preferred_lang TEXT DEFAULT 'en-IN',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS measurements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER NOT NULL,
                garment_type TEXT NOT NULL,
                unit TEXT NOT NULL DEFAULT 'in',
                values_json TEXT NOT NULL DEFAULT '{}',
                notes TEXT DEFAULT '',
                recorded_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_no TEXT NOT NULL UNIQUE,
                customer_id INTEGER NOT NULL,
                order_date TEXT NOT NULL,
                trial_date TEXT DEFAULT '',
                due_date TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'Received',
                subtotal REAL NOT NULL DEFAULT 0,
                discount REAL NOT NULL DEFAULT 0,
                gst_rate REAL NOT NULL DEFAULT 0,
                gst_amount REAL NOT NULL DEFAULT 0,
                total_amount REAL NOT NULL DEFAULT 0,
                advance_paid REAL NOT NULL DEFAULT 0,
                payment_mode TEXT DEFAULT 'Cash',
                notes TEXT DEFAULT '',
                fabric_details TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS garment_pieces (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                barcode_id TEXT NOT NULL UNIQUE,
                garment_type TEXT NOT NULL,
                description TEXT DEFAULT '',
                fabric_note TEXT DEFAULT '',
                style_note TEXT DEFAULT '',
                alteration_note TEXT DEFAULT '',
                price REAL NOT NULL DEFAULT 0,
                stage TEXT NOT NULL DEFAULT 'Received',
                stage_updated_at TEXT NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                mode TEXT NOT NULL DEFAULT 'Cash',
                note TEXT DEFAULT '',
                paid_at TEXT NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                customer_id INTEGER NOT NULL,
                rating INTEGER NOT NULL CHECK(rating >= 1 AND rating <= 5),
                comment TEXT DEFAULT '',
                fit_status TEXT DEFAULT 'Good Fit',
                created_at TEXT NOT NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE,
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notification_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel TEXT NOT NULL, -- 'whatsapp' or 'voice'
                customer_id INTEGER,
                order_id INTEGER,
                recipient_phone TEXT NOT NULL,
                language TEXT DEFAULT 'en-IN',
                message_text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', -- pending, sent, failed, cancelled
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                sent_at TEXT DEFAULT '',
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS call_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER,
                order_id INTEGER,
                phone TEXT NOT NULL,
                language TEXT DEFAULT 'en-IN',
                script TEXT NOT NULL,
                provider TEXT DEFAULT 'local_preview',
                outcome TEXT DEFAULT 'queued',
                response_note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE SET NULL,
                FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_pieces_barcode ON garment_pieces(barcode_id);
            CREATE INDEX IF NOT EXISTS idx_orders_no ON orders(order_no);
            CREATE INDEX IF NOT EXISTS idx_queue_status ON notification_queue(status);
            """
        )
        # Safe auto-migration for existing databases without customer_code
        cols = [r["name"] for r in cur.execute("PRAGMA table_info(customers)").fetchall()]
        if "customer_code" not in cols:
            cur.execute("ALTER TABLE customers ADD COLUMN customer_code TEXT")
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_code ON customers(customer_code)")
        missing = cur.execute("SELECT id FROM customers WHERE customer_code IS NULL OR customer_code = '' ORDER BY id ASC").fetchall()
        for row in missing:
            cur.execute("UPDATE customers SET customer_code = ? WHERE id = ?", (f"CUST-{row['id']:04d}", row["id"]))
        for k, v in DEFAULT_SETTINGS.items():
            cur.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))
        conn.commit()
        conn.close()


def load_settings(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT key, value FROM settings").fetchall()
    data = dict(DEFAULT_SETTINGS)
    for r in rows:
        data[r["key"]] = r["value"]
    return data




OWNER_SECRET = "TF_OWNER_SECRET_2026_PRIVATE"
DAY_MS = 24 * 60 * 60 * 1000
TRIAL_DURATION_MS = 3 * DAY_MS
AMC_DURATION_MS = 365 * DAY_MS


def get_machine_code() -> str:
    raw = f"{uuid.getnode()}:{platform.node()}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest().upper()[:8]
    return f"TF-{digest[:4]}-{digest[4:8]}"


def compute_amc_passkey(device_code: str, amc_year: int) -> str:
    payload = f"{device_code.strip().upper()}:Y{amc_year}:{OWNER_SECRET}"
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest().upper()[:8]
    return f"KEY-{digest[:4]}-{digest[4:8]}"


def get_license_status(conn: sqlite3.Connection) -> dict:
    s = load_settings(conn)
    now_ms = int(time.time() * 1000)
    start_ms = int(s.get("trial_start_ms") or "0")
    last_seen = int(s.get("last_seen_ms") or "0")
    if start_ms == 0:
        start_ms = now_ms
        last_seen = now_ms
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('trial_start_ms', ?)", (str(start_ms),))
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_seen_ms', ?)", (str(last_seen),))
        conn.commit()
    clock_tampered = (now_ms + 300_000) < last_seen
    if not clock_tampered and now_ms > last_seen:
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_seen_ms', ?)", (str(now_ms),))
        conn.commit()
    amc_year = int(s.get("amc_year") or "0")
    amc_expiry = int(s.get("amc_expiry_ms") or "0")
    dev_id = get_machine_code()
    if amc_year > 0 and amc_expiry > 0:
        rem = max(0, amc_expiry - now_ms)
        expired = clock_tampered or rem <= 0
        return {
            "device_id": dev_id,
            "mode": "amc",
            "amcYear": amc_year,
            "nextYear": amc_year + 1,
            "unlocked": not expired,
            "expired": expired,
            "days": rem // DAY_MS,
            "hours": (rem % DAY_MS) // (60 * 60 * 1000),
            "clockTampered": clock_tampered,
        }
    elapsed = max(0, now_ms - start_ms)
    rem = max(0, TRIAL_DURATION_MS - elapsed)
    expired = clock_tampered or rem <= 0
    return {
        "device_id": dev_id,
        "mode": "trial",
        "amcYear": 0,
        "nextYear": 1,
        "unlocked": False,
        "expired": expired,
        "days": rem // DAY_MS,
        "hours": (rem % DAY_MS) // (60 * 60 * 1000),
        "clockTampered": clock_tampered,
    }


def get_local_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"

def generate_customer_code(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT id FROM customers ORDER BY id DESC LIMIT 1").fetchone()
    next_num = (row["id"] + 1) if row else 1
    while conn.execute("SELECT 1 FROM customers WHERE customer_code = ?", (f"CUST-{next_num:04d}",)).fetchone():
        next_num += 1
    return f"CUST-{next_num:04d}"

def generate_order_no(conn: sqlite3.Connection, prefix: str = "TF") -> str:
    ym = dt.date.today().strftime("%y%m")
    row = conn.execute(
        "SELECT order_no FROM orders WHERE order_no LIKE ? ORDER BY id DESC LIMIT 1",
        (f"{prefix}-{ym}-%",),
    ).fetchone()
    if not row:
        seq = 1
    else:
        try:
            seq = int(row["order_no"].split("-")[-1]) + 1
        except ValueError:
            seq = conn.execute("SELECT COUNT(*) AS c FROM orders").fetchone()["c"] + 1
    return f"{prefix}-{ym}-{seq:04d}"


def build_voice_script(shop_name: str, customer_name: str, order_no: str, balance: float, currency: str, lang: str, kind: str = "ready") -> str:
    bal_int = int(round(balance))
    if lang.startswith("mr"):
        if kind == "trial":
            return f"नमस्कार {customer_name}, {shop_name} मधून बोलत आहोत. तुमची ऑर्डर {order_no} ची ट्रायल तयार आहे. कृपया दुकानात भेट द्या. धन्यवाद."
        bal_txt = f"बाकी रक्कम {bal_int} रुपये आहे." if balance > 0 else "पेमेंट पूर्ण झाले आहे."
        return f"नमस्कार {customer_name}, {shop_name} मधून बोलत आहोत. तुमचे कपडे, ऑर्डर नंबर {order_no}, तयार आहेत. {bal_txt} कृपया पिकअपसाठी या. धन्यवाद."
    if lang.startswith("hi"):
        if kind == "trial":
            return f"नमस्ते {customer_name}, हम {shop_name} से बोल रहे हैं। आपके ऑर्डर {order_no} की ट्रायल तैयार है। कृपया दुकान पर आएं। धन्यवाद।"
        bal_txt = f"बकाया राशि {bal_int} रुपये है।" if balance > 0 else "आपका भुगतान पूरा हो चुका है।"
        return f"नमस्ते {customer_name}, हम {shop_name} से बोल रहे हैं। आपके कपड़े, ऑर्डर नंबर {order_no}, तैयार हैं। {bal_txt} कृपया पिकअप के लिए पधारें। धन्यवाद।"
    if kind == "trial":
        return f"Hello {customer_name}, this is a reminder from {shop_name}. Your order {order_no} is ready for a fitting trial. Please visit the shop at your convenience. Thank you."
    bal_txt = f"The balance due is {currency}{bal_int}." if balance > 0 else "Payment is fully settled."
    return f"Hello {customer_name}, this is a message from {shop_name}. Your garments for order {order_no} are ready for pickup. {bal_txt} Thank you."


def dispatch_whatsapp(settings: dict, phone: str, text: str) -> tuple[bool, str]:
    if settings.get("offline_mode") == "1":
        return False, "Offline Mode is ON (local-only). Disable Offline Mode in Settings to send live WhatsApp API messages."
    phone_id = settings.get("wa_phone_number_id", "").strip()
    token = settings.get("wa_access_token", "").strip()
    if settings.get("wa_enabled") != "1" or not phone_id or not token:
        return False, "WhatsApp Cloud API not configured (use wa.me button or add keys in Settings)."
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 10:
        digits = "91" + digits
    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": digits,
        "type": "text",
        "text": {"body": text},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}"
    except Exception as e:
        return False, str(e)[:200]


def dispatch_voice_call(settings: dict, phone: str, script: str, lang: str) -> tuple[bool, str]:
    if settings.get("offline_mode") == "1":
        return False, "Offline Mode is ON (local-only). Use Voice Preview offline or disable Offline Mode in Settings."
    if settings.get("voice_enabled") != "1":
        return False, "Voice Calling Agent disabled in Settings (use Play Voice Preview to test offline)."
    webhook = settings.get("voice_webhook_url", "").strip()
    if webhook:
        payload = {
            "to": phone,
            "script": script,
            "language": lang,
            "tts_provider": settings.get("tts_provider", "sarvam"),
            "tts_voice": settings.get("tts_voice", "meera"),
        }
        req = urllib.request.Request(
            webhook,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                return 200 <= resp.status < 300, f"Webhook HTTP {resp.status}"
        except Exception as e:
            return False, str(e)[:200]
    return False, "Set Voice Webhook URL (Bolna/Vapi/Exotel relay) in Settings."


def create_backup_file(reason: str = "manual") -> str:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / f"tailorflow_{reason}_{ts}.db"
    with db_lock:
        src = sqlite3.connect(str(DB_PATH))
        dst = sqlite3.connect(str(dest))
        src.backup(dst)
        dst.close()
        src.close()
    return str(dest)


def daily_backup_check() -> None:
    try:
        conn = get_conn()
        settings = load_settings(conn)
        conn.close()
        if settings.get("auto_backup_daily") != "1":
            return
        prefix = f"tailorflow_auto_{dt.date.today().strftime('%Y%m%d')}"
        existing = list(BACKUP_DIR.glob(f"{prefix}*.db"))
        if not existing and DB_PATH.exists():
            create_backup_file("auto")
    except Exception:
        pass


def fetch_order_full(conn: sqlite3.Connection, order_id: int):
    row = conn.execute(
        """
        SELECT o.*, c.customer_code AS customer_code, c.name AS customer_name, c.phone AS customer_phone,
               c.address AS customer_address, c.preferred_lang AS customer_lang
        FROM orders o
        JOIN customers c ON c.id = o.customer_id
        WHERE o.id = ?
        """,
        (order_id,),
    ).fetchone()
    if not row:
        return None
    order = dict(row)
    pieces = [
        dict(p)
        for p in conn.execute(
            "SELECT * FROM garment_pieces WHERE order_id = ? ORDER BY id ASC", (order_id,)
        ).fetchall()
    ]
    payments = [
        dict(p)
        for p in conn.execute(
            "SELECT * FROM payments WHERE order_id = ? ORDER BY paid_at DESC, id DESC", (order_id,)
        ).fetchall()
    ]
    paid_total = round(sum(p["amount"] for p in payments), 2)
    order["pieces"] = pieces
    order["payments"] = payments
    order["paid_total"] = paid_total
    order["balance_due"] = round(max(0.0, order["total_amount"] - paid_total), 2)
    fb = conn.execute(
        "SELECT * FROM feedback WHERE order_id = ? ORDER BY id DESC LIMIT 1", (order_id,)
    ).fetchone()
    order["feedback"] = dict(fb) if fb else None
    return order


def recompute_order_status(conn: sqlite3.Connection, order_id: int) -> str:
    pieces = conn.execute(
        "SELECT stage FROM garment_pieces WHERE order_id = ?", (order_id,)
    ).fetchall()
    if not pieces:
        return "Received"
    stages = [p["stage"] for p in pieces]
    indices = [STAGES.index(s) if s in STAGES else 0 for s in stages]
    min_idx = min(indices)
    new_status = STAGES[min_idx]
    conn.execute("UPDATE orders SET status = ? WHERE id = ?", (new_status, order_id))
    return new_status


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


class TailorFlowHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def log_message(self, format, *args):
        # Keep console output concise
        pass

    def _send_json(self, payload, status=HTTPStatus.OK):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/api/license/status":
            with db_lock:
                conn = get_conn()
                status = get_license_status(conn)
                conn.close()
            return self._send_json(status)

        if path == "/api/network/info":
            conn = get_conn()
            s = load_settings(conn)
            conn.close()
            ip = get_local_ip()
            return self._send_json({
                "ok": True,
                "ip": ip,
                "port": PORT,
                "url": f"http://{ip}:{PORT}",
                "shop_id": (s.get("shop_id") or "").strip().upper(),
                "shop_name": s.get("shop_name", ""),
                "sync_hash": hashlib.sha256((s.get("sync_passkey") or "").strip().upper().encode("utf-8")).hexdigest()[:12] if s.get("sync_passkey") else "",
            })

        if path == "/api/health":
            return self._send_json({"ok": True, "db": str(DB_PATH), "time": now_iso()})

        if path == "/api/templates":
            return self._send_json({"templates": MEASUREMENT_TEMPLATES, "stages": STAGES})

        if path == "/api/settings":
            conn = get_conn()
            s = load_settings(conn)
            conn.close()
            return self._send_json({"settings": s})

        if path == "/api/dashboard":
            return self._handle_dashboard()

        if path == "/api/customers":
            q = (qs.get("q", [""])[0] or "").strip()
            conn = get_conn()
            if q:
                like = f"%{q}%"
                rows = conn.execute(
                    """
                    SELECT c.*,
                      (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id) AS order_count,
                      (SELECT COUNT(*) FROM measurements m WHERE m.customer_id = c.id) AS measurement_count
                    FROM customers c
                    WHERE c.customer_code LIKE ? OR c.name LIKE ? OR c.phone LIKE ?
                    ORDER BY c.id DESC
                    """,
                    (like, like, like),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT c.*,
                      (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.id) AS order_count,
                      (SELECT COUNT(*) FROM measurements m WHERE m.customer_id = c.id) AS measurement_count
                    FROM customers c
                    ORDER BY c.id DESC
                    """
                ).fetchall()
            conn.close()
            return self._send_json({"customers": [dict(r) for r in rows]})

        if path.startswith("/api/customers/") and path.endswith("/measurements"):
            cid = int(path.split("/")[3])
            conn = get_conn()
            rows = conn.execute(
                "SELECT * FROM measurements WHERE customer_id = ? ORDER BY recorded_at DESC, id DESC",
                (cid,),
            ).fetchall()
            conn.close()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["values"] = json.loads(d["values_json"])
                except Exception:
                    d["values"] = {}
                out.append(d)
            return self._send_json({"measurements": out})

        if path == "/api/orders":
            status_filter = (qs.get("status", [""])[0] or "").strip()
            q = (qs.get("q", [""])[0] or "").strip()
            conn = get_conn()
            sql = """
                SELECT o.*, c.customer_code AS customer_code, c.name AS customer_name, c.phone AS customer_phone,
                  COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.order_id = o.id), 0) AS paid_total,
                  (SELECT COUNT(*) FROM garment_pieces g WHERE g.order_id = o.id) AS piece_count
                FROM orders o
                JOIN customers c ON c.id = o.customer_id
                WHERE 1=1
            """
            params = []
            if status_filter:
                sql += " AND o.status = ?"
                params.append(status_filter)
            if q:
                sql += " AND (o.order_no LIKE ? OR c.customer_code LIKE ? OR c.name LIKE ? OR c.phone LIKE ?)"
                params.extend([f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%"])
            sql += " ORDER BY o.id DESC"
            rows = conn.execute(sql, params).fetchall()
            orders = []
            for r in rows:
                d = dict(r)
                d["balance_due"] = round(max(0.0, d["total_amount"] - d["paid_total"]), 2)
                orders.append(d)
            conn.close()
            return self._send_json({"orders": orders})

        if path.startswith("/api/orders/"):
            try:
                oid = int(path.split("/")[3])
            except ValueError:
                return self._send_json({"error": "Invalid order ID"}, HTTPStatus.BAD_REQUEST)
            conn = get_conn()
            order = fetch_order_full(conn, oid)
            conn.close()
            if not order:
                return self._send_json({"error": "Order not found"}, HTTPStatus.NOT_FOUND)
            return self._send_json({"order": order})

        if path == "/api/pieces":
            stage = (qs.get("stage", [""])[0] or "").strip()
            q = (qs.get("q", [""])[0] or "").strip()
            conn = get_conn()
            sql = """
                SELECT g.*, o.order_no, o.due_date, c.customer_code AS customer_code, c.name AS customer_name, c.phone AS customer_phone
                FROM garment_pieces g
                JOIN orders o ON o.id = g.order_id
                JOIN customers c ON c.id = o.customer_id
                WHERE 1=1
            """
            params = []
            if stage:
                sql += " AND g.stage = ?"
                params.append(stage)
            if q:
                sql += " AND (g.barcode_id LIKE ? OR o.order_no LIKE ? OR c.name LIKE ?)"
                params.extend([f"%{q}%", f"%{q}%", f"%{q}%"])
            sql += " ORDER BY g.id DESC LIMIT 300"
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            conn.close()
            return self._send_json({"pieces": rows})

        if path == "/api/barcode/lookup":
            code = (qs.get("code", [""])[0] or "").strip()
            if not code:
                return self._send_json({"error": "Barcode required"}, HTTPStatus.BAD_REQUEST)
            conn = get_conn()
            row = conn.execute(
                """
                SELECT g.*, o.order_no, o.due_date, o.total_amount, o.customer_id,
                       c.customer_code AS customer_code, c.name AS customer_name, c.phone AS customer_phone, c.preferred_lang AS customer_lang
                FROM garment_pieces g
                JOIN orders o ON o.id = g.order_id
                JOIN customers c ON c.id = o.customer_id
                WHERE UPPER(g.barcode_id) = UPPER(?)
                """,
                (code,),
            ).fetchone()
            conn.close()
            if not row:
                return self._send_json({"error": f"Barcode '{code}' not found"}, HTTPStatus.NOT_FOUND)
            return self._send_json({"piece": dict(row)})

        if path == "/api/feedback":
            conn = get_conn()
            rows = conn.execute(
                """
                SELECT f.*, c.customer_code AS customer_code, c.name AS customer_name, c.phone AS customer_phone, o.order_no
                FROM feedback f
                JOIN customers c ON c.id = f.customer_id
                JOIN orders o ON o.id = f.order_id
                ORDER BY f.id DESC LIMIT 200
                """
            ).fetchall()
            conn.close()
            return self._send_json({"feedback": [dict(r) for r in rows]})

        if path == "/api/queue":
            conn = get_conn()
            rows = conn.execute(
                """
                SELECT q.*, c.name AS customer_name, o.order_no
                FROM notification_queue q
                LEFT JOIN customers c ON c.id = q.customer_id
                LEFT JOIN orders o ON o.id = q.order_id
                ORDER BY q.id DESC LIMIT 200
                """
            ).fetchall()
            logs = conn.execute(
                """
                SELECT l.*, c.name AS customer_name, o.order_no
                FROM call_logs l
                LEFT JOIN customers c ON c.id = l.customer_id
                LEFT JOIN orders o ON o.id = l.order_id
                ORDER BY l.id DESC LIMIT 100
                """
            ).fetchall()
            conn.close()
            return self._send_json({
                "queue": [dict(r) for r in rows],
                "call_logs": [dict(r) for r in logs],
            })

        if path == "/api/backups":
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            files = []
            for p in sorted(BACKUP_DIR.glob("*.db"), key=lambda x: x.stat().st_mtime, reverse=True):
                files.append({
                    "name": p.name,
                    "size_bytes": p.stat().st_size,
                    "modified": dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                })
            return self._send_json({"backups": files})


        if path == "/api/sync/export":
            conn = get_conn()
            settings = load_settings(conn)
            payload = {
                "format": "tailorflow_shop_sync_v1",
                "shop_id": settings.get("shop_id", ""),
                "sync_passkey": (settings.get("sync_passkey") or "").strip().upper(),
                "exported_at": now_iso(),
                "settings": settings,
                "customers": [dict(r) for r in conn.execute("SELECT * FROM customers ORDER BY id ASC").fetchall()],
                "measurements": [
                    {**dict(r), "values": json.loads(r["values_json"] or "{}")}
                    for r in conn.execute("SELECT * FROM measurements ORDER BY id ASC").fetchall()
                ],
                "orders": [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id ASC").fetchall()],
                "pieces": [dict(r) for r in conn.execute("SELECT * FROM garment_pieces ORDER BY id ASC").fetchall()],
                "payments": [dict(r) for r in conn.execute("SELECT * FROM payments ORDER BY id ASC").fetchall()],
                "feedback": [dict(r) for r in conn.execute("SELECT * FROM feedback ORDER BY id ASC").fetchall()],
                "queue": [dict(r) for r in conn.execute("SELECT * FROM notification_queue ORDER BY id ASC").fetchall()],
                "call_logs": [dict(r) for r in conn.execute("SELECT * FROM call_logs ORDER BY id ASC").fetchall()],
            }
            conn.close()
            raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            sid = (settings.get("shop_id") or "UNASSIGNED").replace(" ", "_")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="TailorFlow_{sid}_{today_str()}.json"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/api/backup/download":
            if not DB_PATH.exists():
                return self._send_json({"error": "Database not created yet"}, HTTPStatus.NOT_FOUND)
            data = DB_PATH.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="tailorflow_{today_str()}.db"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/export/csv":
            target = (qs.get("type", ["orders"])[0] or "orders").strip()
            return self._handle_export_csv(target)

        # WhatsApp webhook verification (GET)
        if path == "/api/webhooks/whatsapp":
            mode = qs.get("hub.mode", [""])[0]
            token = qs.get("hub.verify_token", [""])[0]
            challenge = qs.get("hub.challenge", [""])[0]
            conn = get_conn()
            s = load_settings(conn)
            conn.close()
            if mode == "subscribe" and token == s.get("wa_verify_token"):
                data = challenge.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return self._send_json({"error": "Verification failed"}, HTTPStatus.FORBIDDEN)

        # SPA fallback
        if path == "/" or not (STATIC_DIR / path.lstrip("/")).exists():
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json()
        except Exception:
            return self._send_json({"error": "Invalid JSON body"}, HTTPStatus.BAD_REQUEST)

        if path == "/api/settings":
            with db_lock:
                conn = get_conn()
                for k, v in body.items():
                    if k in DEFAULT_SETTINGS:
                        conn.execute(
                            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                            (k, str(v)),
                        )
                conn.commit()
                s = load_settings(conn)
                conn.close()
            return self._send_json({"ok": True, "settings": s})

        if path == "/api/customers":
            name = (body.get("name") or "").strip()
            phone = (body.get("phone") or "").strip()
            if not name or not phone:
                return self._send_json({"error": "Name and phone are required"}, HTTPStatus.BAD_REQUEST)
            with db_lock:
                conn = get_conn()
                code = generate_customer_code(conn)
                cur = conn.execute(
                    """
                    INSERT INTO customers (customer_code, name, phone, email, address, preferred_lang, notes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        name,
                        phone,
                        (body.get("email") or "").strip(),
                        (body.get("address") or "").strip(),
                        (body.get("preferred_lang") or "en-IN").strip(),
                        (body.get("notes") or "").strip(),
                        now_iso(),
                    ),
                )
                cid = cur.lastrowid
                conn.commit()
                row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
                conn.close()
            return self._send_json({"ok": True, "customer": row}, HTTPStatus.CREATED)

        if path == "/api/measurements":
            cid = body.get("customer_id")
            garment_type = (body.get("garment_type") or "").strip()
            if not cid or not garment_type:
                return self._send_json({"error": "customer_id and garment_type required"}, HTTPStatus.BAD_REQUEST)
            values = body.get("values") or {}
            with db_lock:
                conn = get_conn()
                cur = conn.execute(
                    """
                    INSERT INTO measurements (customer_id, garment_type, unit, values_json, notes, recorded_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(cid),
                        garment_type,
                        (body.get("unit") or "in").strip(),
                        json.dumps(values, ensure_ascii=False),
                        (body.get("notes") or "").strip(),
                        now_iso(),
                    ),
                )
                mid = cur.lastrowid
                conn.commit()
                conn.close()
            return self._send_json({"ok": True, "id": mid}, HTTPStatus.CREATED)

        if path == "/api/orders":
            return self._handle_create_order(body)

        if path == "/api/payments":
            oid = body.get("order_id")
            amount = float(body.get("amount") or 0)
            if not oid or amount <= 0:
                return self._send_json({"error": "Valid order_id and positive amount required"}, HTTPStatus.BAD_REQUEST)
            with db_lock:
                conn = get_conn()
                conn.execute(
                    "INSERT INTO payments (order_id, amount, mode, note, paid_at) VALUES (?, ?, ?, ?, ?)",
                    (int(oid), round(amount, 2), body.get("mode") or "Cash", (body.get("note") or "").strip(), now_iso()),
                )
                conn.commit()
                order = fetch_order_full(conn, int(oid))
                conn.close()
            return self._send_json({"ok": True, "order": order}, HTTPStatus.CREATED)

        if path == "/api/pieces/stage":
            return self._handle_piece_stage(body)

        if path == "/api/feedback":
            oid = body.get("order_id")
            rating = int(body.get("rating") or 5)
            if not oid or not (1 <= rating <= 5):
                return self._send_json({"error": "Valid order_id and rating (1-5) required"}, HTTPStatus.BAD_REQUEST)
            with db_lock:
                conn = get_conn()
                o = conn.execute("SELECT customer_id FROM orders WHERE id = ?", (int(oid),)).fetchone()
                if not o:
                    conn.close()
                    return self._send_json({"error": "Order not found"}, HTTPStatus.NOT_FOUND)
                cur = conn.execute(
                    """
                    INSERT INTO feedback (order_id, customer_id, rating, comment, fit_status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(oid),
                        o["customer_id"],
                        rating,
                        (body.get("comment") or "").strip(),
                        (body.get("fit_status") or "Good Fit").strip(),
                        now_iso(),
                    ),
                )
                fid = cur.lastrowid
                conn.commit()
                conn.close()
            return self._send_json({"ok": True, "id": fid}, HTTPStatus.CREATED)

        if path == "/api/queue/enqueue":
            return self._handle_enqueue_notification(body)

        if path == "/api/queue/process":
            return self._handle_process_queue()

        if path == "/api/queue/mark":
            qid = body.get("id")
            status = body.get("status", "sent")
            with db_lock:
                conn = get_conn()
                conn.execute(
                    "UPDATE notification_queue SET status = ?, sent_at = CASE WHEN ?='sent' THEN ? ELSE sent_at END WHERE id = ?",
                    (status, status, now_iso(), int(qid)),
                )
                conn.commit()
                conn.close()
            return self._send_json({"ok": True})



        if path == "/api/sync/cloud-push":
            with db_lock:
                conn = get_conn()
                s = load_settings(conn)
                sp = (s.get("sync_passkey") or "").strip().upper()
                curl = (s.get("cloud_sync_url") or "").strip().rstrip("/")
                ckey = (s.get("cloud_api_key") or "").strip()
                if not sp:
                    conn.close()
                    return self._send_json({"ok": False, "error": "Set Device Sync Passkey in Settings first."})
                if not curl:
                    conn.close()
                    return self._send_json({"ok": False, "error": "Add Cloud Sync URL (Firebase/Supabase) in Settings for different-network sync."})
                payload = {
                    "format": "tailorflow_shop_sync_v1",
                    "shop_id": s.get("shop_id", ""),
                    "sync_passkey": sp,
                    "exported_at": now_iso(),
                    "settings": s,
                    "customers": [dict(r) for r in conn.execute("SELECT * FROM customers ORDER BY id ASC").fetchall()],
                    "measurements": [{**dict(r), "values": json.loads(r["values_json"] or "{}")} for r in conn.execute("SELECT * FROM measurements ORDER BY id ASC").fetchall()],
                    "orders": [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id ASC").fetchall()],
                    "pieces": [dict(r) for r in conn.execute("SELECT * FROM garment_pieces ORDER BY id ASC").fetchall()],
                    "payments": [dict(r) for r in conn.execute("SELECT * FROM payments ORDER BY id ASC").fetchall()],
                    "feedback": [dict(r) for r in conn.execute("SELECT * FROM feedback ORDER BY id ASC").fetchall()],
                    "queue": [dict(r) for r in conn.execute("SELECT * FROM notification_queue ORDER BY id ASC").fetchall()],
                    "call_logs": [dict(r) for r in conn.execute("SELECT * FROM call_logs ORDER BY id ASC").fetchall()],
                }
                conn.close()
            slot = hashlib.sha256(sp.encode("utf-8")).hexdigest()[:24]
            target = f"{curl}/tailorflow_sync/{slot}.json" + (f"?auth={ckey}" if ckey else "")
            req = urllib.request.Request(target, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="PUT")
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return self._send_json({"ok": 200 <= resp.status < 300, "slot": slot})
            except Exception as e:
                return self._send_json({"ok": False, "error": f"Cloud push failed: {str(e)[:180]}"})

        if path == "/api/sync/cloud-pull":
            conn = get_conn()
            s = load_settings(conn)
            conn.close()
            sp = (s.get("sync_passkey") or "").strip().upper()
            curl = (s.get("cloud_sync_url") or "").strip().rstrip("/")
            ckey = (s.get("cloud_api_key") or "").strip()
            if not sp or not curl:
                return self._send_json({"ok": False, "error": "Set Device Sync Passkey and Cloud Sync URL in Settings first."})
            slot = hashlib.sha256(sp.encode("utf-8")).hexdigest()[:24]
            target = f"{curl}/tailorflow_sync/{slot}.json" + (f"?auth={ckey}" if ckey else "")
            try:
                with urllib.request.urlopen(target, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8") or "{}")
                if not data or data == "null":
                    return self._send_json({"ok": False, "error": "No cloud data found yet for this Device Sync Passkey."})
                return self._send_json({"ok": True, "data": data})
            except Exception as e:
                return self._send_json({"ok": False, "error": f"Cloud pull failed: {str(e)[:180]}"})

        if path == "/api/sync/import":
            incoming_sid = (body.get("shop_id") or (body.get("settings") or {}).get("shop_id") or "").strip().upper()
            incoming_sp = (body.get("sync_passkey") or (body.get("settings") or {}).get("sync_passkey") or "").strip().upper()
            with db_lock:
                conn = get_conn()
                cur_settings = load_settings(conn)
                local_sid = (cur_settings.get("shop_id") or "").strip().upper()
                local_sp = (cur_settings.get("sync_passkey") or "").strip().upper()
                if local_sp and incoming_sp and local_sp != incoming_sp:
                    conn.close()
                    return self._send_json({"ok": False, "error": "Device Sync Passkey mismatch! Both devices must use the same Sync Passkey."}, HTTPStatus.CONFLICT)
                if local_sid and incoming_sid and local_sid != incoming_sid:
                    conn.close()
                    return self._send_json(
                        {"ok": False, "error": f"Shop ID mismatch! This PC is locked to {local_sid}, but backup is from {incoming_sid}."},
                        HTTPStatus.CONFLICT,
                    )
                try:
                    cur = conn.cursor()
                    cur.execute("PRAGMA foreign_keys=OFF;")
                    for tbl in ("call_logs", "notification_queue", "feedback", "payments", "garment_pieces", "orders", "measurements", "customers"):
                        cur.execute(f"DELETE FROM {tbl}")
                    if body.get("settings"):
                        for k, v in body["settings"].items():
                            if k in DEFAULT_SETTINGS:
                                cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))
                    if incoming_sid:
                        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('shop_id', ?)", (incoming_sid,))
                    for c in body.get("customers") or []:
                        cur.execute(
                            "INSERT INTO customers (id, customer_code, name, phone, email, address, preferred_lang, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (c.get("id"), c.get("customer_code") or f"CUST-{int(c.get('id',1)):04d}", c.get("name",""), c.get("phone",""), c.get("email",""), c.get("address",""), c.get("preferred_lang","en-IN"), c.get("notes",""), c.get("created_at") or now_iso()),
                        )
                    for m in body.get("measurements") or []:
                        vj = m.get("values_json") if m.get("values_json") else json.dumps(m.get("values") or {}, ensure_ascii=False)
                        cur.execute(
                            "INSERT INTO measurements (id, customer_id, garment_type, unit, values_json, notes, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (m.get("id"), m.get("customer_id"), m.get("garment_type","Custom"), m.get("unit","in"), vj, m.get("notes",""), m.get("recorded_at") or now_iso()),
                        )
                    for o in body.get("orders") or []:
                        cur.execute(
                            "INSERT INTO orders (id, order_no, customer_id, order_date, trial_date, due_date, status, subtotal, discount, gst_rate, gst_amount, total_amount, advance_paid, payment_mode, notes, fabric_details, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (o.get("id"), o.get("order_no"), o.get("customer_id"), o.get("order_date") or today_str(), o.get("trial_date",""), o.get("due_date",""), o.get("status","Received"), o.get("subtotal",0), o.get("discount",0), o.get("gst_rate",0), o.get("gst_amount",0), o.get("total_amount",0), o.get("advance_paid",0), o.get("payment_mode","Cash"), o.get("notes",""), o.get("fabric_details",""), o.get("created_at") or now_iso()),
                        )
                    for p in body.get("pieces") or []:
                        cur.execute(
                            "INSERT INTO garment_pieces (id, order_id, barcode_id, garment_type, description, fabric_note, style_note, alteration_note, price, stage, stage_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (p.get("id"), p.get("order_id"), p.get("barcode_id"), p.get("garment_type","Custom"), p.get("description",""), p.get("fabric_note",""), p.get("style_note",""), p.get("alteration_note",""), p.get("price",0), p.get("stage","Received"), p.get("stage_updated_at") or now_iso()),
                        )
                    for pay in body.get("payments") or []:
                        cur.execute(
                            "INSERT INTO payments (id, order_id, amount, mode, note, paid_at) VALUES (?, ?, ?, ?, ?, ?)",
                            (pay.get("id"), pay.get("order_id"), pay.get("amount",0), pay.get("mode","Cash"), pay.get("note",""), pay.get("paid_at") or now_iso()),
                        )
                    for fb in body.get("feedback") or []:
                        cur.execute(
                            "INSERT INTO feedback (id, order_id, customer_id, rating, comment, fit_status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (fb.get("id"), fb.get("order_id"), fb.get("customer_id"), fb.get("rating",5), fb.get("comment",""), fb.get("fit_status","Good Fit"), fb.get("created_at") or now_iso()),
                        )
                    for q in body.get("queue") or []:
                        cur.execute(
                            "INSERT INTO notification_queue (id, channel, customer_id, order_id, recipient_phone, language, message_text, status, attempts, last_error, created_at, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (q.get("id"), q.get("channel","whatsapp"), q.get("customer_id"), q.get("order_id"), q.get("recipient_phone",""), q.get("language","en-IN"), q.get("message_text",""), q.get("status","pending"), q.get("attempts",0), q.get("last_error",""), q.get("created_at") or now_iso(), q.get("sent_at","")),
                        )
                    for cl in body.get("call_logs") or []:
                        cur.execute(
                            "INSERT INTO call_logs (id, customer_id, order_id, phone, language, script, provider, outcome, response_note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (cl.get("id"), cl.get("customer_id"), cl.get("order_id"), cl.get("phone",""), cl.get("language","en-IN"), cl.get("script",""), cl.get("provider","local"), cl.get("outcome","queued"), cl.get("response_note",""), cl.get("created_at") or now_iso()),
                        )
                    cur.execute("PRAGMA foreign_keys=ON;")
                    conn.commit()
                    conn.close()
                except Exception as e:
                    conn.rollback()
                    conn.close()
                    return self._send_json({"ok": False, "error": str(e)}, HTTPStatus.BAD_REQUEST)
            return self._send_json({"ok": True, "shop_id": incoming_sid or local_sid})

        if path == "/api/license/activate":
            code = (body.get("code") or "").strip().upper()
            with db_lock:
                conn = get_conn()
                s = load_settings(conn)
                target_year = int(s.get("amc_year") or "0") + 1
                expected = compute_amc_passkey(get_machine_code(), target_year)
                if code != expected:
                    conn.close()
                    return self._send_json({"ok": False, "error": "Invalid passkey for this PC."})
                now_ms = int(time.time() * 1000)
                base_ms = max(now_ms, int(s.get("amc_expiry_ms") or "0"))
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('amc_year', ?)", (str(target_year),))
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('amc_expiry_ms', ?)", (str(base_ms + AMC_DURATION_MS),))
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_seen_ms', ?)", (str(now_ms),))
                conn.commit()
                st = get_license_status(conn)
                conn.close()
            return self._send_json({"ok": True, "status": st})

        if path == "/api/backup":
            dest = create_backup_file("manual")
            return self._send_json({"ok": True, "backup_path": Path(dest).name})

        if path == "/api/demo/seed":
            return self._handle_seed_demo()

        # WhatsApp webhook receiver (POST) — handles simple FAQ auto-reply logic
        if path == "/api/webhooks/whatsapp":
            return self._handle_whatsapp_webhook(body)

        return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        parts = parsed.path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "api" and parts[1] in ("customers", "orders", "measurements", "feedback", "queue"):
            table = "notification_queue" if parts[1] == "queue" else parts[1]
            try:
                rec_id = int(parts[2])
            except ValueError:
                return self._send_json({"error": "Invalid ID"}, HTTPStatus.BAD_REQUEST)
            with db_lock:
                conn = get_conn()
                conn.execute(f"DELETE FROM {table} WHERE id = ?", (rec_id,))
                conn.commit()
                conn.close()
            return self._send_json({"ok": True})
        return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def _handle_dashboard(self):
        today = today_str()
        conn = get_conn()
        total_customers = conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"]
        total_orders = conn.execute("SELECT COUNT(*) AS c FROM orders").fetchone()["c"]
        due_today = conn.execute(
            "SELECT COUNT(*) AS c FROM orders WHERE due_date = ? AND status != 'Delivered'", (today,)
        ).fetchone()["c"]
        overdue = conn.execute(
            "SELECT COUNT(*) AS c FROM orders WHERE due_date != '' AND due_date < ? AND status != 'Delivered'",
            (today,),
        ).fetchone()["c"]
        trials_today = conn.execute(
            "SELECT COUNT(*) AS c FROM orders WHERE trial_date = ? AND status != 'Delivered'", (today,)
        ).fetchone()["c"]
        collected_today = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS s FROM payments WHERE substr(paid_at, 1, 10) = ?",
            (today,),
        ).fetchone()["s"]
        total_billed = conn.execute("SELECT COALESCE(SUM(total_amount), 0) AS s FROM orders").fetchone()["s"]
        total_paid = conn.execute("SELECT COALESCE(SUM(amount), 0) AS s FROM payments").fetchone()["s"]
        pending_balance = round(max(0.0, total_billed - total_paid), 2)
        pending_queue = conn.execute(
            "SELECT COUNT(*) AS c FROM notification_queue WHERE status = 'pending'"
        ).fetchone()["c"]
        avg_rating_row = conn.execute("SELECT AVG(rating) AS a, COUNT(*) AS c FROM feedback").fetchone()
        avg_rating = round(avg_rating_row["a"], 1) if avg_rating_row["a"] else 0.0

        stage_counts = {s: 0 for s in STAGES}
        for r in conn.execute("SELECT stage, COUNT(*) AS c FROM garment_pieces GROUP BY stage").fetchall():
            if r["stage"] in stage_counts:
                stage_counts[r["stage"]] = r["c"]

        urgent_orders = [
            dict(r)
            for r in conn.execute(
                """
                SELECT o.id, o.order_no, o.due_date, o.trial_date, o.status, o.total_amount,
                       c.name AS customer_name, c.phone AS customer_phone,
                       COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.order_id = o.id), 0) AS paid_total
                FROM orders o
                JOIN customers c ON c.id = o.customer_id
                WHERE o.status != 'Delivered'
                ORDER BY CASE WHEN o.due_date = '' THEN '9999-12-31' ELSE o.due_date END ASC, o.id DESC
                LIMIT 8
                """
            ).fetchall()
        ]
        recent_feedback = [
            dict(r)
            for r in conn.execute(
                """
                SELECT f.*, c.name AS customer_name, o.order_no
                FROM feedback f
                JOIN customers c ON c.id = f.customer_id
                JOIN orders o ON o.id = f.order_id
                ORDER BY f.id DESC LIMIT 5
                """
            ).fetchall()
        ]
        conn.close()
        return self._send_json(
            {
                "summary": {
                    "total_customers": total_customers,
                    "total_orders": total_orders,
                    "due_today": due_today,
                    "overdue": overdue,
                    "trials_today": trials_today,
                    "collected_today": round(collected_today, 2),
                    "pending_balance": pending_balance,
                    "pending_queue": pending_queue,
                    "avg_rating": avg_rating,
                    "feedback_count": avg_rating_row["c"],
                },
                "stage_counts": stage_counts,
                "urgent_orders": urgent_orders,
                "recent_feedback": recent_feedback,
            }
        )

    def _handle_create_order(self, body: dict):
        cid = body.get("customer_id")
        pieces = body.get("pieces") or []
        if not cid or not pieces:
            return self._send_json({"error": "Customer and at least one garment piece are required"}, HTTPStatus.BAD_REQUEST)
        with db_lock:
            conn = get_conn()
            settings = load_settings(conn)
            order_no = generate_order_no(conn, settings.get("barcode_prefix", "TF") or "TF")
            subtotal = round(sum(float(p.get("price") or 0) for p in pieces), 2)
            discount = round(float(body.get("discount") or 0), 2)
            taxable = max(0.0, subtotal - discount)
            gst_rate = float(body.get("gst_rate") if body.get("gst_rate") is not None else (settings.get("gst_rate") if settings.get("gst_enabled") == "1" else 0))
            gst_amount = round(taxable * gst_rate / 100.0, 2)
            total_amount = round(taxable + gst_amount, 2)
            advance_paid = round(float(body.get("advance_paid") or 0), 2)
            payment_mode = (body.get("payment_mode") or "Cash").strip()

            cur = conn.execute(
                """
                INSERT INTO orders (
                    order_no, customer_id, order_date, trial_date, due_date, status,
                    subtotal, discount, gst_rate, gst_amount, total_amount, advance_paid,
                    payment_mode, notes, fabric_details, created_at
                ) VALUES (?, ?, ?, ?, ?, 'Received', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_no,
                    int(cid),
                    body.get("order_date") or today_str(),
                    body.get("trial_date") or "",
                    body.get("due_date") or "",
                    subtotal,
                    discount,
                    gst_rate,
                    gst_amount,
                    total_amount,
                    advance_paid,
                    payment_mode,
                    (body.get("notes") or "").strip(),
                    (body.get("fabric_details") or "").strip(),
                    now_iso(),
                ),
            )
            oid = cur.lastrowid

            for idx, p in enumerate(pieces, start=1):
                barcode_id = f"{order_no}-{idx}"
                conn.execute(
                    """
                    INSERT INTO garment_pieces (
                        order_id, barcode_id, garment_type, description, fabric_note,
                        style_note, alteration_note, price, stage, stage_updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Received', ?)
                    """,
                    (
                        oid,
                        barcode_id,
                        (p.get("garment_type") or "Custom").strip(),
                        (p.get("description") or "").strip(),
                        (p.get("fabric_note") or "").strip(),
                        (p.get("style_note") or "").strip(),
                        (p.get("alteration_note") or "").strip(),
                        round(float(p.get("price") or 0), 2),
                        now_iso(),
                    ),
                )

            if advance_paid > 0:
                conn.execute(
                    "INSERT INTO payments (order_id, amount, mode, note, paid_at) VALUES (?, ?, ?, ?, ?)",
                    (oid, advance_paid, payment_mode, "Advance payment", now_iso()),
                )

            conn.commit()
            order = fetch_order_full(conn, oid)
            conn.close()
        return self._send_json({"ok": True, "order": order}, HTTPStatus.CREATED)

    def _handle_piece_stage(self, body: dict):
        barcode = (body.get("barcode_id") or "").strip()
        piece_id = body.get("piece_id")
        new_stage = (body.get("stage") or "").strip()
        alteration = body.get("alteration_note")

        if new_stage and new_stage not in STAGES:
            return self._send_json({"error": f"Invalid stage: {new_stage}"}, HTTPStatus.BAD_REQUEST)

        queued_notice = False
        with db_lock:
            conn = get_conn()
            if barcode:
                piece = conn.execute(
                    "SELECT * FROM garment_pieces WHERE UPPER(barcode_id) = UPPER(?)", (barcode,)
                ).fetchone()
            elif piece_id:
                piece = conn.execute(
                    "SELECT * FROM garment_pieces WHERE id = ?", (int(piece_id),)
                ).fetchone()
            else:
                conn.close()
                return self._send_json({"error": "barcode_id or piece_id required"}, HTTPStatus.BAD_REQUEST)

            if not piece:
                conn.close()
                return self._send_json({"error": "Garment piece not found"}, HTTPStatus.NOT_FOUND)

            if not new_stage:
                # Auto-advance to next stage
                idx = STAGES.index(piece["stage"]) if piece["stage"] in STAGES else 0
                new_stage = STAGES[min(idx + 1, len(STAGES) - 1)]

            if alteration is not None:
                conn.execute(
                    "UPDATE garment_pieces SET stage = ?, alteration_note = ?, stage_updated_at = ? WHERE id = ?",
                    (new_stage, str(alteration).strip(), now_iso(), piece["id"]),
                )
            else:
                conn.execute(
                    "UPDATE garment_pieces SET stage = ?, stage_updated_at = ? WHERE id = ?",
                    (new_stage, now_iso(), piece["id"]),
                )

            order_status = recompute_order_status(conn, piece["order_id"])
            settings = load_settings(conn)

            # Auto-queue WhatsApp + Voice call when the whole order becomes Ready
            if order_status == "Ready" and settings.get("auto_queue_on_ready") == "1":
                order = fetch_order_full(conn, piece["order_id"])
                if order:
                    exists = conn.execute(
                        "SELECT COUNT(*) AS c FROM notification_queue WHERE order_id = ? AND message_text LIKE '%ready%'",
                        (order["id"],),
                    ).fetchone()["c"]
                    if exists == 0:
                        msg = build_voice_script(
                            settings.get("shop_name", "Tailor Shop"),
                            order["customer_name"],
                            order["order_no"],
                            order["balance_due"],
                            settings.get("currency", "₹"),
                            order.get("customer_lang") or settings.get("default_language", "en-IN"),
                            kind="ready",
                        )
                        conn.execute(
                            """
                            INSERT INTO notification_queue (channel, customer_id, order_id, recipient_phone, language, message_text, status, created_at)
                            VALUES ('whatsapp', ?, ?, ?, ?, ?, 'pending', ?)
                            """,
                            (order["customer_id"], order["id"], order["customer_phone"], order.get("customer_lang") or "en-IN", msg, now_iso()),
                        )
                        conn.execute(
                            """
                            INSERT INTO notification_queue (channel, customer_id, order_id, recipient_phone, language, message_text, status, created_at)
                            VALUES ('voice', ?, ?, ?, ?, ?, 'pending', ?)
                            """,
                            (order["customer_id"], order["id"], order["customer_phone"], order.get("customer_lang") or "en-IN", msg, now_iso()),
                        )
                        queued_notice = True

            conn.commit()
            updated = dict(conn.execute("SELECT * FROM garment_pieces WHERE id = ?", (piece["id"],)).fetchone())
            conn.close()
        return self._send_json({"ok": True, "piece": updated, "order_status": order_status, "queued_ready_alert": queued_notice})

    def _handle_enqueue_notification(self, body: dict):
        channel = (body.get("channel") or "whatsapp").strip()
        oid = body.get("order_id")
        kind = (body.get("kind") or "ready").strip()
        custom_msg = (body.get("message_text") or "").strip()

        with db_lock:
            conn = get_conn()
            settings = load_settings(conn)
            order = fetch_order_full(conn, int(oid)) if oid else None
            if not order and not body.get("recipient_phone"):
                conn.close()
                return self._send_json({"error": "Order or recipient_phone required"}, HTTPStatus.BAD_REQUEST)

            phone = order["customer_phone"] if order else body.get("recipient_phone")
            cid = order["customer_id"] if order else body.get("customer_id")
            lang = (body.get("language") or (order.get("customer_lang") if order else None) or settings.get("default_language", "en-IN"))

            if custom_msg:
                msg = custom_msg
            else:
                msg = build_voice_script(
                    settings.get("shop_name", "Tailor Shop"),
                    order["customer_name"] if order else "Customer",
                    order["order_no"] if order else "",
                    order["balance_due"] if order else 0,
                    settings.get("currency", "₹"),
                    lang,
                    kind=kind,
                )

            cur = conn.execute(
                """
                INSERT INTO notification_queue (channel, customer_id, order_id, recipient_phone, language, message_text, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (channel, cid, int(oid) if oid else None, phone, lang, msg, now_iso()),
            )
            qid = cur.lastrowid
            if channel == "voice":
                conn.execute(
                    """
                    INSERT INTO call_logs (customer_id, order_id, phone, language, script, provider, outcome, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)
                    """,
                    (cid, int(oid) if oid else None, phone, lang, msg, settings.get("voice_provider", "exotel"), now_iso()),
                )
            conn.commit()
            conn.close()
        return self._send_json({"ok": True, "id": qid, "message_text": msg}, HTTPStatus.CREATED)

    def _handle_process_queue(self):
        results = {"sent": 0, "failed": 0, "errors": []}
        with db_lock:
            conn = get_conn()
            settings = load_settings(conn)
            items = conn.execute(
                "SELECT * FROM notification_queue WHERE status = 'pending' AND attempts < 3 ORDER BY id ASC LIMIT 25"
            ).fetchall()
            for item in items:
                if item["channel"] == "whatsapp":
                    ok, detail = dispatch_whatsapp(settings, item["recipient_phone"], item["message_text"])
                else:
                    ok, detail = dispatch_voice_call(settings, item["recipient_phone"], item["message_text"], item["language"])
                attempts = item["attempts"] + 1
                if ok:
                    conn.execute(
                        "UPDATE notification_queue SET status='sent', attempts=?, last_error='', sent_at=? WHERE id=?",
                        (attempts, now_iso(), item["id"]),
                    )
                    results["sent"] += 1
                else:
                    new_status = "failed" if attempts >= 3 else "pending"
                    conn.execute(
                        "UPDATE notification_queue SET status=?, attempts=?, last_error=? WHERE id=?",
                        (new_status, attempts, detail, item["id"]),
                    )
                    results["failed"] += 1
                    results["errors"].append({"id": item["id"], "channel": item["channel"], "detail": detail})
            conn.commit()
            conn.close()
        return self._send_json({"ok": True, "results": results})

    def _handle_whatsapp_webhook(self, body: dict):
        # Extracts incoming text from Meta Cloud API webhook payload and builds an auto-reply
        try:
            entries = body.get("entry") or []
            msg_obj = entries[0]["changes"][0]["value"]["messages"][0]
            sender = msg_obj.get("from", "")
            text = (msg_obj.get("text", {}).get("body") or "").strip()
        except Exception:
            return self._send_json({"ok": True, "note": "No message event"})

        conn = get_conn()
        settings = load_settings(conn)
        lower = text.lower()
        reply = f"Hello from {settings.get('shop_name')}. Reply with your Order No (e.g. TF-2612-0001) to check status, or send HOURS / ADDRESS."
        if "hour" in lower or "time" in lower or "open" in lower:
            reply = f"{settings.get('shop_name')} is open: {settings.get('shop_hours')}."
        elif "address" in lower or "location" in lower:
            reply = f"Shop Address: {settings.get('shop_address')}."
        else:
            for token in text.upper().replace(",", " ").split():
                row = conn.execute(
                    "SELECT id, order_no, status, due_date FROM orders WHERE UPPER(order_no) = ?", (token,)
                ).fetchone()
                if row:
                    full = fetch_order_full(conn, row["id"])
                    reply = f"Order {row['order_no']} status: {row['status']}. Due date: {row['due_date'] or 'TBD'}. Balance: {settings.get('currency', '₹')}{full['balance_due']:.0f}."
                    break
        conn.close()
        dispatch_whatsapp(settings, sender, reply)
        return self._send_json({"ok": True, "reply_preview": reply})

    def _handle_export_csv(self, target: str):
        conn = get_conn()
        buf = io.StringIO()
        writer = csv.writer(buf)
        if target == "customers":
            writer.writerow(["Customer ID", "Name", "Phone", "Email", "Address", "Language", "Notes", "Created At"])
            for r in conn.execute("SELECT customer_code, name, phone, email, address, preferred_lang, notes, created_at FROM customers ORDER BY id DESC"):
                writer.writerow(list(r))
        else:
            writer.writerow(["Order No", "Customer ID", "Customer", "Phone", "Order Date", "Trial Date", "Due Date", "Status", "Total", "Paid", "Fabric Details"])
            for r in conn.execute(
                """
                SELECT o.order_no, c.customer_code, c.name, c.phone, o.order_date, o.trial_date, o.due_date, o.status, o.total_amount,
                       COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.order_id = o.id), 0), o.fabric_details
                FROM orders o JOIN customers c ON c.id = o.customer_id ORDER BY o.id DESC
                """
            ):
                writer.writerow(list(r))
        conn.close()
        data = buf.getvalue().encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="tailorflow_{target}_{today_str()}.csv"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_seed_demo(self):
        with db_lock:
            conn = get_conn()
            if conn.execute("SELECT COUNT(*) AS c FROM customers").fetchone()["c"] > 0:
                conn.close()
                return self._send_json({"ok": False, "error": "Database already has records. Demo seed only runs on an empty database."})
            ts = now_iso()
            today = today_str()
            tmrw = (dt.date.today() + dt.timedelta(days=1)).isoformat()
            yest = (dt.date.today() - dt.timedelta(days=1)).isoformat()

            c1 = conn.execute(
                "INSERT INTO customers (customer_code, name, phone, address, preferred_lang, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("CUST-0001", "Rohan Kulkarni", "9876543210", "Station Road", "mr-IN", "Prefers slim fit cotton shirts", ts),
            ).lastrowid
            c2 = conn.execute(
                "INSERT INTO customers (customer_code, name, phone, address, preferred_lang, notes, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("CUST-0002", "Priya Deshmukh", "9822334455", "Laxmi Peth", "en-IN", "Likes boat-neck blouses", ts),
            ).lastrowid

            conn.execute(
                "INSERT INTO measurements (customer_id, garment_type, unit, values_json, notes, recorded_at) VALUES (?, ?, 'in', ?, ?, ?)",
                (c1, "Shirt", json.dumps({"Neck": "15.5", "Chest": "40", "Waist": "35", "Shoulder": "18", "Sleeve Length": "24.5", "Shirt Length": "29"}), "Cutaway collar", ts),
            )
            conn.execute(
                "INSERT INTO measurements (customer_id, garment_type, unit, values_json, notes, recorded_at) VALUES (?, ?, 'in', ?, ?, ?)",
                (c2, "Blouse", json.dumps({"Bust": "36", "Waist": "30", "Shoulder": "14.5", "Front Neck": "6.5", "Back Neck": "9", "Sleeve Length": "10", "Blouse Length": "14.5"}), "Side zip preferred", ts),
            )

            o1_no = generate_order_no(conn, "TF")
            o1 = conn.execute(
                """INSERT INTO orders (order_no, customer_id, order_date, trial_date, due_date, status, subtotal, total_amount, advance_paid, payment_mode, fabric_details, notes, created_at)
                   VALUES (?, ?, ?, ?, ?, 'Ready', 1400, 1400, 500, 'UPI', 'White linen + navy cotton', 'Urgent wedding wear', ?)""",
                (o1_no, c1, yest, today, today, ts),
            ).lastrowid
            conn.execute(
                "INSERT INTO garment_pieces (order_id, barcode_id, garment_type, description, fabric_note, style_note, price, stage, stage_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'Ready', ?)",
                (o1, f"{o1_no}-1", "Shirt", "White Linen Shirt", "Pure linen 2.2m", "French cuff", 700, ts),
            )
            conn.execute(
                "INSERT INTO garment_pieces (order_id, barcode_id, garment_type, description, fabric_note, style_note, price, stage, stage_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'Ready', ?)",
                (o1, f"{o1_no}-2", "Trouser", "Navy Chino Trouser", "Stretch twill 1.3m", "Slim ankle", 700, ts),
            )
            conn.execute("INSERT INTO payments (order_id, amount, mode, note, paid_at) VALUES (?, 500, 'UPI', 'Advance payment', ?)", (o1, ts))

            o2_no = generate_order_no(conn, "TF")
            o2 = conn.execute(
                """INSERT INTO orders (order_no, customer_id, order_date, trial_date, due_date, status, subtotal, total_amount, advance_paid, payment_mode, fabric_details, notes, created_at)
                   VALUES (?, ?, ?, ?, ?, 'Stitch', 950, 950, 400, 'Cash', 'Maroon silk with zari border', 'Add tassels on back dori', ?)""",
                (o2_no, c2, today, tmrw, tmrw, ts),
            ).lastrowid
            conn.execute(
                "INSERT INTO garment_pieces (order_id, barcode_id, garment_type, description, fabric_note, style_note, price, stage, stage_updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'Stitch', ?)",
                (o2, f"{o2_no}-1", "Blouse", "Maroon Zari Blouse", "Silk 1m", "Boat neck, elbow sleeve", 950, ts),
            )
            conn.execute("INSERT INTO payments (order_id, amount, mode, note, paid_at) VALUES (?, 400, 'Cash', 'Advance payment', ?)", (o2, ts))

            conn.execute(
                "INSERT INTO feedback (order_id, customer_id, rating, comment, fit_status, created_at) VALUES (?, ?, 5, 'Perfect shoulder fitting and crisp collar.', 'Exact Fit', ?)",
                (o1, c1, ts),
            )
            msg = build_voice_script("TailorFlow Studio", "Rohan Kulkarni", o1_no, 900, "₹", "mr-IN", "ready")
            conn.execute(
                "INSERT INTO notification_queue (channel, customer_id, order_id, recipient_phone, language, message_text, status, created_at) VALUES ('whatsapp', ?, ?, '9876543210', 'mr-IN', ?, 'pending', ?)",
                (c1, o1, msg, ts),
            )
            conn.execute(
                "INSERT INTO notification_queue (channel, customer_id, order_id, recipient_phone, language, message_text, status, created_at) VALUES ('voice', ?, ?, '9876543210', 'mr-IN', ?, 'pending', ?)",
                (c1, o1, msg, ts),
            )
            conn.commit()
            conn.close()
        return self._send_json({"ok": True})


def main(open_browser: bool = True):
    init_db()
    daily_backup_check()
    server = ReusableHTTPServer((HOST, PORT), TailorFlowHandler)
    if open_browser and getattr(sys, "frozen", False):
        threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}")).start()
    print(f"TailorFlow running locally at http://{HOST}:{PORT}")
    print(f"Local SQLite database: {DB_PATH}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping TailorFlow server...")
        server.server_close()


if __name__ == "__main__":
    main()
