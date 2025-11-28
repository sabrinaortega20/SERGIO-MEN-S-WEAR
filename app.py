from flask import Flask, jsonify, request, render_template, session, redirect, url_for
import json
import os
import sqlite3
from typing import List
import hashlib
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "data", "products.json")
DB_FILE = os.path.join(BASE_DIR, "sergio.db")

app = Flask(__name__, static_folder="static", template_folder="templates")
app.secret_key = 'sergio_secret_key_2024'


def get_db_conn():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db():
    """Create database and tables if missing, and populate products from JSON if empty."""
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY,
        name TEXT,
        category TEXT,
        price REAL,
        image TEXT,
        brand TEXT,
        sizes TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS favorites (
        id INTEGER PRIMARY KEY
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        email TEXT UNIQUE,
        password TEXT
    )
    """)
    cur.execute("""
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        product_id INTEGER,
        quantity INTEGER,
        size TEXT,
        total_price REAL,
        status TEXT DEFAULT 'pending',
        order_date DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users (id),
        FOREIGN KEY (product_id) REFERENCES products (id)
    )
    """)
    conn.commit()

    # populate or upsert products table from JSON (sync on startup)
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for p in data:
            cur.execute(
                "INSERT OR REPLACE INTO products (id, name, category, price, image, brand, sizes) VALUES (?,?,?,?,?,?,?)",
                (p.get("id"), p.get("name"), p.get("category"), p.get("price"), p.get("image"), p.get("brand"), ','.join(p.get("sizes", []))),
            )
        conn.commit()
    conn.close()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/products")
def api_products():
    q = request.args.get("q", "").strip().lower()
    cat = request.args.get("category", "").strip().lower()
    offers = request.args.get("offers", "").strip()
    conn = get_db_conn()
    cur = conn.cursor()
    sql = "SELECT id, name, category, price, image, brand, sizes FROM products"
    params: List = []
    clauses: List[str] = []
    if q:
        clauses.append("(lower(name) LIKE ? OR lower(category) LIKE ?)")
        likeq = f"%{q}%"
        params.extend([likeq, likeq])
    if cat and cat != "all":
        clauses.append("lower(category) = ?")
        params.append(cat)
    # server-side offers filter (price threshold). If ?offers=1 is passed, return cheaper items.
    if offers and offers not in ("0", "false"):
        try:
            # allow optional custom threshold: ?offers=1000
            threshold = float(offers) if offers.isdigit() or offers.replace('.','',1).isdigit() else 1000.0
        except Exception:
            threshold = 1000.0
        clauses.append("price <= ?")
        params.append(threshold)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    cur.execute(sql, params)
    rows = cur.fetchall()
    products = [dict(r) for r in rows]
    conn.close()
    return jsonify(products)


# slider images endpoint removed — slider functionality disabled
@app.route('/api/slider-images')
def api_slider_images():
    """Return exactly 5 fixed banner images."""
    fixed_banners = [
        "banner 1.jpg",
        "banner 2.jpg",
        "banner3.jpg",
        "banner4.webp",
        "banner5.webp"
    ]
    return jsonify(fixed_banners)



@app.route("/api/favorites", methods=["GET", "POST", "DELETE"])
def api_favorites():
    conn = get_db_conn()
    cur = conn.cursor()
    if request.method == "GET":
        cur.execute("SELECT id FROM favorites")
        rows = cur.fetchall()
        favs = [r[0] for r in rows]
        conn.close()
        return jsonify(favs)
    data = request.get_json()
    if not data or "id" not in data:
        conn.close()
        return jsonify({"error": "no id provided"}), 400
    pid = int(data["id"])
    if request.method == "POST":
        cur.execute("INSERT OR IGNORE INTO favorites (id) VALUES (?)", (pid,))
        conn.commit()
        cur.execute("SELECT id FROM favorites")
        rows = cur.fetchall()
        favs = [r[0] for r in rows]
        conn.close()
        return jsonify(favs)
    else:  # DELETE
        cur.execute("DELETE FROM favorites WHERE id = ?", (pid,))
        conn.commit()
        cur.execute("SELECT id FROM favorites")
        rows = cur.fetchall()
        favs = [r[0] for r in rows]
        conn.close()
        return jsonify(favs)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        data = request.get_json()
        username = data.get("username")
        password = data.get("password")
        
        conn = get_db_conn()
        cur = conn.cursor()
        cur.execute("SELECT id, username, password FROM users WHERE username = ?", (username,))
        user = cur.fetchone()
        conn.close()
        
        if user and user[2] == hashlib.md5(password.encode()).hexdigest():
            session["user_id"] = user[0]
            session["username"] = user[1]
            return jsonify({"success": True, "username": user[1]})
        return jsonify({"success": False, "message": "Invalid credentials"})
    return render_template("login.html")

@app.route("/register", methods=["POST"])
def register():
    data = request.get_json()
    username = data.get("username")
    email = data.get("email")
    password = data.get("password")
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        hashed_password = hashlib.md5(password.encode()).hexdigest()
        cur.execute("INSERT INTO users (username, email, password) VALUES (?, ?, ?)", 
                   (username, email, hashed_password))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except sqlite3.IntegrityError:
        conn.close()
        return jsonify({"success": False, "message": "Username or email already exists"})

@app.route("/api/buy", methods=["POST"])
def buy_product():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Please login first"})
    
    data = request.get_json()
    product_id = data.get("product_id")
    quantity = data.get("quantity", 1)
    size = data.get("size")
    
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("SELECT price FROM products WHERE id = ?", (product_id,))
    product = cur.fetchone()
    
    if product:
        total_price = product[0] * quantity
        cur.execute(
            "INSERT INTO orders (user_id, product_id, quantity, size, total_price) VALUES (?, ?, ?, ?, ?)",
            (session["user_id"], product_id, quantity, size, total_price)
        )
        conn.commit()
        order_id = cur.lastrowid
        conn.close()
        return jsonify({"success": True, "order_id": order_id})
    
    conn.close()
    return jsonify({"success": False, "message": "Product not found"})

@app.route("/api/orders")
def get_orders():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Please login first"})
    
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("""
        SELECT o.id, p.name, o.quantity, o.size, o.total_price, o.status, o.order_date
        FROM orders o
        JOIN products p ON o.product_id = p.id
        WHERE o.user_id = ?
        ORDER BY o.order_date DESC
    """, (session["user_id"],))
    orders = [dict(zip([col[0] for col in cur.description], row)) for row in cur.fetchall()]
    conn.close()
    return jsonify(orders)

@app.route("/api/cancel-order", methods=["POST"])
def cancel_order():
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Please login first"})
    
    data = request.get_json()
    order_id = data.get("order_id")
    
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("UPDATE orders SET status = 'cancelled' WHERE id = ? AND user_id = ? AND status = 'pending'", 
                (order_id, session["user_id"]))
    
    if cur.rowcount > 0:
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    
    conn.close()
    return jsonify({"success": False, "message": "Cannot cancel this order"})

@app.route("/api/track-order/<int:order_id>")
def track_order(order_id):
    if "user_id" not in session:
        return jsonify({"success": False, "message": "Please login first"})
    
    # Simulate tracking stages
    tracking_stages = [
        {"stage": "Order Placed", "status": "completed", "date": "2024-01-15 10:00"},
        {"stage": "Processing", "status": "completed", "date": "2024-01-15 14:30"},
        {"stage": "Shipped", "status": "current", "date": "2024-01-16 09:15"},
        {"stage": "Out for Delivery", "status": "pending", "date": ""},
        {"stage": "Delivered", "status": "pending", "date": ""}
    ]
    
    return jsonify({"success": True, "tracking": tracking_stages})

@app.route("/api/user-status")
def user_status():
    if "user_id" in session:
        return jsonify({"logged_in": True, "username": session.get("username")})
    return jsonify({"logged_in": False})

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/admin", methods=["GET", "POST"])
def admin_page():
    if request.method == "POST":
        data = request.get_json()
        password = data.get("password")
        if password == "sergio123":
            session["admin"] = True
            return jsonify({"success": True})
        return jsonify({"success": False, "message": "Wrong password"})
    
    if session.get("admin"):
        return render_template("admin.html")
    return render_template("admin_login.html")

@app.route("/api/add-product", methods=["POST"])
def add_product():
    data = request.get_json()
    conn = get_db_conn()
    cur = conn.cursor()
    
    try:
        cur.execute(
            "INSERT INTO products (name, category, price, image, brand, sizes) VALUES (?, ?, ?, ?, ?, ?)",
            (data['name'], data['category'], data['price'], data['image'], data['brand'], ','.join(data['sizes']))
        )
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        conn.close()
        return jsonify({"success": False, "error": str(e)})

@app.route("/api/delete-product", methods=["POST"])
def delete_product():
    data = request.get_json()
    product_id = data.get("product_id")
    
    conn = get_db_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM products WHERE id = ?", (product_id,))
    
    if cur.rowcount > 0:
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    
    conn.close()
    return jsonify({"success": False})

@app.route("/orders")
def orders_page():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("orders.html")

if __name__ == "__main__":
    ensure_db()
    app.run(debug=True)