from __future__ import annotations

import json
import math
import random
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
DB_PATH = ROOT / "pricepulse.db"
IST = timezone(timedelta(hours=5, minutes=30))

PLATFORMS = [
    {"name": "Amazon", "domain": "amazon.in", "accent": "#ff9900"},
    {"name": "Flipkart", "domain": "flipkart.com", "accent": "#2874f0"},
    {"name": "Croma", "domain": "croma.com", "accent": "#00a86b"},
    {"name": "Reliance Digital", "domain": "reliancedigital.in", "accent": "#d71920"},
]

CATALOG = [
    {
        "name": "Samsung Galaxy S24 5G",
        "brand": "Samsung",
        "category": "Smartphone",
        "model": "Galaxy S24",
        "specs": "8GB RAM, 128GB storage, AMOLED display",
        "base_price": 65999,
        "image": "https://images.unsplash.com/photo-1598327105666-5b89351aff97?auto=format&fit=crop&w=900&q=80",
    },
    {
        "name": "Apple iPhone 15",
        "brand": "Apple",
        "category": "Smartphone",
        "model": "iPhone 15",
        "specs": "128GB storage, A16 Bionic, Super Retina display",
        "base_price": 69900,
        "image": "https://images.unsplash.com/photo-1695048133142-1a20484d2569?auto=format&fit=crop&w=900&q=80",
    },
    {
        "name": "Sony WH-1000XM5",
        "brand": "Sony",
        "category": "Headphones",
        "model": "WH-1000XM5",
        "specs": "Wireless ANC headphones, 30-hour battery",
        "base_price": 34990,
        "image": "https://images.unsplash.com/photo-1618366712010-f4ae9c647dcb?auto=format&fit=crop&w=900&q=80",
    },
    {
        "name": "Dell Inspiron 14 Laptop",
        "brand": "Dell",
        "category": "Laptop",
        "model": "Inspiron 14",
        "specs": "Intel i5, 16GB RAM, 512GB SSD",
        "base_price": 58990,
        "image": "https://images.unsplash.com/photo-1496181133206-80ce9b88a853?auto=format&fit=crop&w=900&q=80",
    },
]


@dataclass
class Recommendation:
    label: str
    score: int
    predicted_price: int
    drop_probability: float
    reason: str
    model_name: str
    confidence: float
    features: dict[str, float | int | str | bool]
    signals: list[str]


def now_iso() -> str:
    return datetime.now(IST).replace(microsecond=0).isoformat()


def rupees(value: float | int) -> str:
    return f"Rs {int(round(value)):,}"


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def execute_schema() -> None:
    with connect() as con:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                brand TEXT NOT NULL,
                category TEXT NOT NULL,
                model TEXT NOT NULL,
                specs TEXT NOT NULL,
                image_url TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS product_listings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id),
                platform TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                match_score REAL NOT NULL,
                availability TEXT NOT NULL,
                current_price INTEGER NOT NULL,
                last_checked_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS price_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                listing_id INTEGER NOT NULL REFERENCES product_listings(id),
                price INTEGER NOT NULL,
                checked_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS watchlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id),
                target_price INTEGER NOT NULL,
                alert_enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES products(id),
                listing_id INTEGER NOT NULL REFERENCES product_listings(id),
                alert_type TEXT NOT NULL,
                message TEXT NOT NULL,
                sent_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id INTEGER REFERENCES alerts(id),
                channel TEXT NOT NULL,
                recipient TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


def db_count(table: str) -> int:
    with connect() as con:
        return con.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"]


def seed_database() -> None:
    if db_count("products"):
        return

    with connect() as con:
        for product in CATALOG[:3]:
            product_id = insert_product(con, product)
            target = int(product["base_price"] * random.choice([0.78, 0.82, 0.86]))
            con.execute(
                "INSERT INTO watchlist (product_id, target_price, alert_enabled, created_at) VALUES (?, ?, 1, ?)",
                (product_id, target, now_iso()),
            )
            listings = generate_listings(product)
            for listing in listings:
                listing_id = insert_listing(con, product_id, listing)
                seed_price_history(con, listing_id, int(product["base_price"]), listing["platform"])


def insert_product(con: sqlite3.Connection, product: dict[str, Any]) -> int:
    cur = con.execute(
        """
        INSERT INTO products (name, brand, category, model, specs, image_url, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            product["name"],
            product["brand"],
            product["category"],
            product["model"],
            product["specs"],
            product["image"],
            now_iso(),
        ),
    )
    return int(cur.lastrowid)


def insert_listing(con: sqlite3.Connection, product_id: int, listing: dict[str, Any]) -> int:
    cur = con.execute(
        """
        INSERT INTO product_listings
        (product_id, platform, title, url, match_score, availability, current_price, last_checked_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            product_id,
            listing["platform"],
            listing["title"],
            listing["url"],
            listing["match_score"],
            listing["availability"],
            listing["current_price"],
            now_iso(),
        ),
    )
    return int(cur.lastrowid)


def seed_price_history(con: sqlite3.Connection, listing_id: int, base_price: int, platform: str) -> None:
    platform_bias = {"Amazon": 0.98, "Flipkart": 0.96, "Croma": 1.01, "Reliance Digital": 1.0}.get(platform, 1)
    today = datetime.now(IST).replace(hour=10, minute=0, second=0, microsecond=0)
    price = base_price * platform_bias

    for day in range(59, -1, -1):
        sale_wave = math.sin(day / 6.0) * 0.035
        weekend_drop = -0.025 if (today - timedelta(days=day)).weekday() in (5, 6) else 0
        noise = random.uniform(-0.025, 0.025)
        if day in (45, 20, 6):
            noise -= random.uniform(0.05, 0.11)
        final = int(price * (1 + sale_wave + weekend_drop + noise))
        checked_at = (today - timedelta(days=day)).isoformat()
        con.execute(
            "INSERT INTO price_history (listing_id, price, checked_at) VALUES (?, ?, ?)",
            (listing_id, max(final, int(base_price * 0.55)), checked_at),
        )
    latest = con.execute(
        "SELECT price FROM price_history WHERE listing_id = ? ORDER BY checked_at DESC LIMIT 1",
        (listing_id,),
    ).fetchone()["price"]
    con.execute(
        "UPDATE product_listings SET current_price = ?, last_checked_at = ? WHERE id = ?",
        (latest, now_iso(), listing_id),
    )


def normalize(text: str) -> list[str]:
    return [part for part in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split() if part]


def similarity(left: str, right: str) -> float:
    a, b = set(normalize(left)), set(normalize(right))
    if not a or not b:
        return 0
    return len(a & b) / len(a | b)


def product_from_query(query: str, target_price: int | None = None) -> dict[str, Any]:
    query_tokens = normalize(query)
    best = max(CATALOG, key=lambda item: similarity(query, item["name"] + " " + item["specs"]))
    score = similarity(query, best["name"] + " " + best["specs"])
    if score < 0.22:
        name = query.strip().title() or "Custom Product"
        brand = query_tokens[0].title() if query_tokens else "Generic"
        base = target_price * 1.25 if target_price else random.randint(15999, 89999)
        return {
            "name": name,
            "brand": brand,
            "category": "General",
            "model": "Detected Model",
            "specs": "Auto-created product profile from user input",
            "base_price": int(base),
            "image": "https://images.unsplash.com/photo-1556742049-0cfed4f6a45d?auto=format&fit=crop&w=900&q=80",
        }
    return dict(best)


def generate_listings(product: dict[str, Any]) -> list[dict[str, Any]]:
    listings = []
    base = int(product["base_price"])
    title_variants = [
        "{name} ({specs})",
        "{brand} {model} with bank offer",
        "{name} official listing",
        "{brand} {model} best deal",
    ]
    for index, platform in enumerate(PLATFORMS):
        price_factor = random.uniform(0.78, 1.04)
        price = int(base * price_factor)
        title = title_variants[index].format(**product)
        listings.append(
            {
                "platform": platform["name"],
                "title": title,
                "url": f"https://www.{platform['domain']}/search?q={product['name'].replace(' ', '+')}",
                "match_score": round(max(0.78, similarity(product["name"], title)), 2),
                "availability": random.choice(["In stock", "In stock", "Few left"]),
                "current_price": price,
            }
        )
    return listings


def match_explanation(product: sqlite3.Row, listing: sqlite3.Row) -> dict[str, Any]:
    product_terms = set(normalize(f"{product['brand']} {product['model']} {product['specs']}"))
    listing_terms = set(normalize(listing["title"]))
    shared_terms = sorted(product_terms & listing_terms)
    missing_terms = sorted(product_terms - listing_terms)
    confidence = "High" if listing["match_score"] >= 0.82 else "Medium"
    return {
        "confidence": confidence,
        "sharedTerms": shared_terms[:8],
        "missingTerms": missing_terms[:5],
        "summary": (
            f"{listing['platform']} matched by brand/model tokens and product-title similarity. "
            f"Match score is {round(listing['match_score'] * 100)}%."
        ),
    }


def refresh_listing_prices(product_id: int) -> None:
    with connect() as con:
        rows = con.execute(
            "SELECT id, current_price, platform FROM product_listings WHERE product_id = ?",
            (product_id,),
        ).fetchall()
        for row in rows:
            movement = random.uniform(-0.045, 0.025)
            if random.random() < 0.18:
                movement -= random.uniform(0.04, 0.12)
            new_price = max(999, int(row["current_price"] * (1 + movement)))
            con.execute(
                "UPDATE product_listings SET current_price = ?, last_checked_at = ? WHERE id = ?",
                (new_price, now_iso(), row["id"]),
            )
            con.execute(
                "INSERT INTO price_history (listing_id, price, checked_at) VALUES (?, ?, ?)",
                (row["id"], new_price, now_iso()),
            )
    create_alerts(product_id)


def create_alerts(product_id: int) -> None:
    with connect() as con:
        target_row = con.execute(
            "SELECT target_price, alert_enabled FROM watchlist WHERE product_id = ? ORDER BY id DESC LIMIT 1",
            (product_id,),
        ).fetchone()
        if not target_row or not target_row["alert_enabled"]:
            return

        listings = con.execute(
            "SELECT * FROM product_listings WHERE product_id = ? ORDER BY current_price ASC",
            (product_id,),
        ).fetchall()
        if not listings:
            return
        best = listings[0]
        historical_low = con.execute(
            """
            SELECT MIN(price) AS low
            FROM price_history
            WHERE listing_id IN (SELECT id FROM product_listings WHERE product_id = ?)
            """,
            (product_id,),
        ).fetchone()["low"]
        product = con.execute("SELECT name FROM products WHERE id = ?", (product_id,)).fetchone()
        should_alert = best["current_price"] <= target_row["target_price"] or best["current_price"] <= historical_low
        if not should_alert:
            return

        duplicate = con.execute(
            """
            SELECT id FROM alerts
            WHERE product_id = ? AND listing_id = ? AND date(sent_at) = date(?)
            LIMIT 1
            """,
            (product_id, best["id"], now_iso()),
        ).fetchone()
        if duplicate:
            return

        message = (
            f"{product['name']} is {rupees(best['current_price'])} on {best['platform']}. "
            f"Target: {rupees(target_row['target_price'])}. Historical low: {rupees(historical_low)}."
        )
        cur = con.execute(
            "INSERT INTO alerts (product_id, listing_id, alert_type, message, sent_at) VALUES (?, ?, ?, ?, ?)",
            (product_id, best["id"], "PRICE_DROP", message, now_iso()),
        )
        create_notification(
            con,
            int(cur.lastrowid),
            "In-app",
            "demo-user",
            message,
        )


def create_notification(
    con: sqlite3.Connection,
    alert_id: int | None,
    channel: str,
    recipient: str,
    message: str,
) -> None:
    con.execute(
        """
        INSERT INTO notifications (alert_id, channel, recipient, status, message, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (alert_id, channel, recipient, "QUEUED", message, now_iso()),
    )


def recommendation_for_product(product_id: int) -> Recommendation:
    with connect() as con:
        prices = con.execute(
            """
            SELECT ph.price, ph.checked_at
            FROM price_history ph
            JOIN product_listings pl ON ph.listing_id = pl.id
            WHERE pl.product_id = ?
            ORDER BY ph.checked_at ASC
            """,
            (product_id,),
        ).fetchall()
        listings = con.execute(
            "SELECT * FROM product_listings WHERE product_id = ? ORDER BY current_price ASC",
            (product_id,),
        ).fetchall()

    values = [row["price"] for row in prices]
    best_current = min([row["current_price"] for row in listings], default=0)
    if not values or not best_current:
        return Recommendation(
            "Track More Data",
            50,
            best_current,
            0.5,
            "More price history is needed.",
            "Explainable moving-average baseline",
            0.4,
            {},
            ["Insufficient historical samples"],
        )

    avg = sum(values[-30:]) / min(30, len(values))
    low = min(values)
    high = max(values)
    volatility = (high - low) / avg
    last_7 = values[-7:]
    first_7 = values[:7]
    slope = (sum(last_7) / len(last_7) - sum(first_7) / len(first_7)) / max(len(values), 1)
    predicted = int(max(low * 0.96, best_current + slope * 7))
    discount_from_avg = (avg - best_current) / avg
    near_low = best_current <= low * 1.03
    drop_probability = max(0.05, min(0.95, 0.45 - discount_from_avg + (0.18 if slope < 0 else -0.08)))

    score = int(max(10, min(98, 55 + discount_from_avg * 140 + (18 if near_low else 0) - drop_probability * 18)))
    if score >= 76:
        label = "Buy Now"
    elif predicted < best_current * 0.97:
        label = "Wait"
    else:
        label = "Watch Closely"

    reason = (
        f"Current best price is {rupees(best_current)}, average is {rupees(avg)}, "
        f"and predicted 7-day price is {rupees(predicted)}."
    )
    signals = []
    if near_low:
        signals.append("Current price is within 3% of historical low")
    if discount_from_avg > 0.05:
        signals.append("Current price is meaningfully below the 30-sample average")
    if predicted < best_current * 0.97:
        signals.append("Trend model expects another price drop")
    if volatility > 0.12:
        signals.append("Product has high price volatility")
    if not signals:
        signals.append("Price is stable; continue monitoring")

    features: dict[str, float | int | str | bool] = {
        "current_best_price": best_current,
        "historical_low": low,
        "recent_average": round(avg, 2),
        "discount_from_average_percent": round(discount_from_avg * 100, 2),
        "trend_slope": round(slope, 2),
        "volatility_percent": round(volatility * 100, 2),
        "near_historical_low": near_low,
    }
    confidence = max(0.45, min(0.94, 0.72 + min(len(values), 120) / 1000 - drop_probability / 5))
    return Recommendation(
        label,
        score,
        predicted,
        round(drop_probability, 2),
        reason,
        "Explainable moving-average + trend classifier",
        round(confidence, 2),
        features,
        signals,
    )


def product_payload(product_id: int) -> dict[str, Any]:
    with connect() as con:
        product = con.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        listings = con.execute(
            "SELECT * FROM product_listings WHERE product_id = ? ORDER BY current_price ASC",
            (product_id,),
        ).fetchall()
        history = con.execute(
            """
            SELECT ph.price, ph.checked_at, pl.platform
            FROM price_history ph
            JOIN product_listings pl ON ph.listing_id = pl.id
            WHERE pl.product_id = ?
            ORDER BY ph.checked_at ASC
            """,
            (product_id,),
        ).fetchall()
        watch = con.execute(
            "SELECT * FROM watchlist WHERE product_id = ? ORDER BY id DESC LIMIT 1",
            (product_id,),
        ).fetchone()

    rec = recommendation_for_product(product_id)
    low = min([row["price"] for row in history], default=0)
    best = listings[0] if listings else None
    listing_payload = []
    for row in listings:
        listing_data = dict(row)
        listing_data["matchExplanation"] = match_explanation(product, row)
        listing_payload.append(listing_data)
    return {
        "id": product["id"],
        "name": product["name"],
        "brand": product["brand"],
        "category": product["category"],
        "model": product["model"],
        "specs": product["specs"],
        "imageUrl": product["image_url"],
        "targetPrice": watch["target_price"] if watch else None,
        "bestPlatform": best["platform"] if best else None,
        "bestPrice": best["current_price"] if best else None,
        "historicalLow": low,
        "listings": listing_payload,
        "history": [dict(row) for row in history[-90:]],
        "recommendation": rec.__dict__,
    }


def all_products_payload() -> list[dict[str, Any]]:
    with connect() as con:
        ids = [row["id"] for row in con.execute("SELECT id FROM products ORDER BY created_at DESC").fetchall()]
    return [product_payload(product_id) for product_id in ids]


def create_product_watch(query: str, target_price: int | None) -> dict[str, Any]:
    product = product_from_query(query, target_price)
    with connect() as con:
        product_id = insert_product(con, product)
        target = target_price or int(product["base_price"] * 0.82)
        con.execute(
            "INSERT INTO watchlist (product_id, target_price, alert_enabled, created_at) VALUES (?, ?, 1, ?)",
            (product_id, target, now_iso()),
        )
        for listing in generate_listings(product):
            listing_id = insert_listing(con, product_id, listing)
            seed_price_history(con, listing_id, int(product["base_price"]), listing["platform"])
    create_alerts(product_id)
    return product_payload(product_id)


def alerts_payload() -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            """
            SELECT a.*, p.name AS product_name, pl.platform, pl.current_price
            FROM alerts a
            JOIN products p ON a.product_id = p.id
            JOIN product_listings pl ON a.listing_id = pl.id
            ORDER BY a.sent_at DESC
            LIMIT 20
            """
        ).fetchall()
    return [dict(row) for row in rows]


def notifications_payload() -> list[dict[str, Any]]:
    with connect() as con:
        rows = con.execute(
            """
            SELECT *
            FROM notifications
            ORDER BY created_at DESC
            LIMIT 30
            """
        ).fetchall()
    return [dict(row) for row in rows]


def model_insights_payload() -> dict[str, Any]:
    with connect() as con:
        product_count = con.execute("SELECT COUNT(*) AS total FROM products").fetchone()["total"]
        listing_count = con.execute("SELECT COUNT(*) AS total FROM product_listings").fetchone()["total"]
        sample_count = con.execute("SELECT COUNT(*) AS total FROM price_history").fetchone()["total"]
        alert_count = con.execute("SELECT COUNT(*) AS total FROM alerts").fetchone()["total"]
        avg_match = con.execute("SELECT AVG(match_score) AS value FROM product_listings").fetchone()["value"] or 0
    return {
        "modelName": "Explainable moving-average + trend classifier",
        "status": "Demo trained from generated price history",
        "trainingSamples": sample_count,
        "trackedProducts": product_count,
        "verifiedListings": listing_count,
        "alertsGenerated": alert_count,
        "averageMatchScore": round(avg_match, 2),
        "productionUpgrade": [
            "RandomForestRegressor or XGBoost for 7-day price prediction",
            "Classifier for BUY_NOW, WAIT, WATCH_CLOSELY",
            "IsolationForest for sudden price-crash detection",
            "LLM product-title parser for brand, model, storage, color, and variant extraction",
        ],
    }


def json_response(handler: BaseHTTPRequestHandler, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def static_response(handler: BaseHTTPRequestHandler, path: str) -> None:
    target = STATIC_DIR / ("index.html" if path in ("/", "/index.html") else path.lstrip("/"))
    if not target.exists() or not target.is_file() or STATIC_DIR not in target.resolve().parents:
        handler.send_error(HTTPStatus.NOT_FOUND)
        return
    content_types = {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".svg": "image/svg+xml",
    }
    body = target.read_bytes()
    handler.send_response(HTTPStatus.OK)
    handler.send_header("Content-Type", content_types.get(target.suffix, "application/octet-stream"))
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class PricePulseHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/products":
            json_response(self, {"products": all_products_payload(), "alerts": alerts_payload()})
            return
        if parsed.path == "/api/alerts":
            json_response(self, {"alerts": alerts_payload()})
            return
        if parsed.path == "/api/notifications":
            json_response(self, {"notifications": notifications_payload()})
            return
        if parsed.path == "/api/model-insights":
            json_response(self, model_insights_payload())
            return
        if parsed.path == "/api/refresh":
            query = parse_qs(parsed.query)
            product_id = int(query.get("product_id", ["0"])[0])
            if product_id:
                refresh_listing_prices(product_id)
            json_response(self, {"product": product_payload(product_id), "alerts": alerts_payload()})
            return
        static_response(self, parsed.path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw or "{}")
        if parsed.path == "/api/products":
            query = data.get("query", "").strip()
            if not query:
                json_response(self, {"error": "Product name or URL is required."}, HTTPStatus.BAD_REQUEST)
                return
            target = data.get("targetPrice")
            product = create_product_watch(query, int(target) if target else None)
            json_response(self, {"product": product, "alerts": alerts_payload()}, HTTPStatus.CREATED)
            return
        if parsed.path == "/api/test-notification":
            message = data.get("message") or "Demo notification: price alert pipeline is working."
            with connect() as con:
                create_notification(con, None, data.get("channel", "In-app"), data.get("recipient", "demo-user"), message)
            json_response(self, {"notifications": notifications_payload()}, HTTPStatus.CREATED)
            return
        json_response(self, {"error": "Unknown endpoint."}, HTTPStatus.NOT_FOUND)

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    execute_schema()
    seed_database()
    server = ThreadingHTTPServer(("127.0.0.1", 8000), PricePulseHandler)
    print("PricePulse running at http://127.0.0.1:8000")
    server.serve_forever()


if __name__ == "__main__":
    main()
