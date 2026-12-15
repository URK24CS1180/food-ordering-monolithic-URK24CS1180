"""Monolithic Online Food Ordering Application (Flask + SQLite).

Implements all 8 core features inside a single Flask application sharing
one relational SQLite database (`database/food_ordering.db`):
1. User Management
2. Restaurant Management
3. Menu Management
4. Shopping Cart
5. Order Management
6. Payment Management
7. Order Tracking
8. Delivery Management
"""

from functools import wraps
import os
import uuid
from flask import (
    Flask,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from database.db import close_db, get_db, hash_password, init_db

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "fooddash-monolithic-secret-2026")
app.teardown_appcontext(close_db)

# Ensure database schema and seed data are ready on startup
init_db()

ORDER_STAGES = [
    "Order Placed",
    "Confirmed",
    "Preparing",
    "Out for Delivery",
    "Delivered",
]
DELIVERY_STATUSES = ["Unassigned", "Assigned", "Picked Up", "In Transit", "Delivered"]
PAYMENT_STATUSES = ["Pending", "Paid", "Failed", "Refunded"]
PAYMENT_METHODS = ["Card", "UPI", "Wallet", "Cash on Delivery"]


# ---------------------------------------------------------------------------
# Internal Helpers & Cross-Feature Communication
# ---------------------------------------------------------------------------


@app.before_request
def load_logged_in_user():
    """Load current user and cart item count into Flask global `g` for every request."""
    user_id = session.get("user_id")
    if user_id is None:
        g.user = None
        g.cart_count = 0
        return

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        session.clear()
        g.user = None
        g.cart_count = 0
        return

    g.user = user
    count_row = db.execute(
        "SELECT COALESCE(SUM(quantity), 0) AS total_qty FROM cart_items WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    g.cart_count = count_row["total_qty"] if count_row else 0


@app.context_processor
def inject_globals():
    """Expose global variables to all Jinja2 templates."""
    return {
        "current_user": g.get("user"),
        "cart_count": g.get("cart_count", 0),
        "order_stages": ORDER_STAGES,
    }


def login_required(view):
    """Decorator requiring an authenticated user session."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Please sign in to access that page.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)

    return wrapped_view


def admin_required(view):
    """Decorator requiring an authenticated admin user."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            flash("Please sign in as an administrator.", "warning")
            return redirect(url_for("login", next=request.path))
        if g.user["role"] != "admin":
            flash("Administrator access is required for the operations console.", "danger")
            return redirect(url_for("index"))
        return view(*args, **kwargs)

    return wrapped_view


def get_cart_summary(db, user_id: int) -> dict:
    """Internal service: calculate cart items, restaurant context, tax, delivery fee, and totals."""
    rows = db.execute(
        """
        SELECT
            c.id AS cart_id,
            c.quantity,
            m.id AS menu_item_id,
            m.name AS item_name,
            m.description,
            m.price,
            m.is_veg,
            m.is_available,
            r.id AS restaurant_id,
            r.name AS restaurant_name,
            r.delivery_time_mins,
            r.is_open AS restaurant_open
        FROM cart_items c
        JOIN menu_items m ON c.menu_item_id = m.id
        JOIN restaurants r ON m.restaurant_id = r.id
        WHERE c.user_id = ?
        ORDER BY c.created_at ASC
        """,
        (user_id,),
    ).fetchall()

    items = []
    subtotal = 0.0
    restaurant = None
    for row in rows:
        line_total = round(row["price"] * row["quantity"], 2)
        subtotal += line_total
        item = dict(row)
        item["line_total"] = line_total
        items.append(item)
        if restaurant is None:
            restaurant = {
                "id": row["restaurant_id"],
                "name": row["restaurant_name"],
                "delivery_time_mins": row["delivery_time_mins"],
                "is_open": row["restaurant_open"],
            }

    subtotal = round(subtotal, 2)
    tax = round(subtotal * 0.05, 2) if items else 0.0
    delivery_fee = 30.0 if items else 0.0
    total = round(subtotal + tax + delivery_fee, 2)

    return {
        "items": items,
        "restaurant": restaurant,
        "subtotal": subtotal,
        "tax": tax,
        "delivery_fee": delivery_fee,
        "total": total,
        "item_count": sum(i["quantity"] for i in items),
    }


def process_simulated_payment(
    db,
    order_id: int,
    user_id: int,
    amount: float,
    payment_method: str,
    simulate_outcome: str = "success",
) -> dict:
    """Internal Payment Management handler called by Order Management at checkout."""
    txn_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"

    if payment_method == "Cash on Delivery":
        payment_status = "Pending"
        paid_at = None
    elif simulate_outcome == "fail":
        payment_status = "Failed"
        paid_at = None
    else:
        payment_status = "Paid"
        paid_at = "CURRENT_TIMESTAMP"

    if paid_at:
        db.execute(
            """
            INSERT INTO payments (order_id, user_id, amount, payment_method, payment_status, transaction_id, paid_at)
            VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (order_id, user_id, amount, payment_method, payment_status, txn_id),
        )
    else:
        db.execute(
            """
            INSERT INTO payments (order_id, user_id, amount, payment_method, payment_status, transaction_id, paid_at)
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            (order_id, user_id, amount, payment_method, payment_status, txn_id),
        )

    return {"transaction_id": txn_id, "payment_status": payment_status}


def create_initial_delivery(db, order_id: int, eta_mins: int) -> None:
    """Internal Delivery Management handler invoked automatically when an order is created."""
    db.execute(
        """
        INSERT INTO deliveries (order_id, driver_name, delivery_status, estimated_minutes, notes)
        VALUES (?, 'Pending Dispatch', 'Unassigned', ?, 'Awaiting rider assignment by operations.')
        """,
        (order_id, eta_mins),
    )


def sync_order_from_delivery(db, order_id: int, delivery_status: str) -> None:
    """Internal communication: synchronize Order Tracking and COD Payment from Delivery status."""
    order = db.execute("SELECT status FROM orders WHERE id = ?", (order_id,)).fetchone()
    if not order or order["status"] == "Cancelled":
        return

    new_order_status = None
    if delivery_status == "Assigned" and order["status"] in ("Order Placed", "Confirmed"):
        new_order_status = "Preparing"
    elif delivery_status in ("Picked Up", "In Transit"):
        new_order_status = "Out for Delivery"
    elif delivery_status == "Delivered":
        new_order_status = "Delivered"

    if new_order_status:
        db.execute(
            "UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_order_status, order_id),
        )

    # Mark Cash on Delivery payments as Paid automatically when delivered
    if delivery_status == "Delivered":
        db.execute(
            """
            UPDATE payments
            SET payment_status = 'Paid', paid_at = COALESCE(paid_at, CURRENT_TIMESTAMP)
            WHERE order_id = ? AND payment_method = 'Cash on Delivery' AND payment_status = 'Pending'
            """,
            (order_id,),
        )


# ---------------------------------------------------------------------------
# Feature 1: User Management (Register, Login, Logout, Profile)
# ---------------------------------------------------------------------------


@app.route("/register", methods=["GET", "POST"])
def register():
    if g.user is not None:
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors = []
        if len(username) < 3 or not username.isalnum():
            errors.append("Username must be at least 3 alphanumeric characters.")
        if len(full_name) < 2:
            errors.append("Full name is required.")
        if "@" not in email or "." not in email:
            errors.append("Please enter a valid email address.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        db = get_db()
        if not errors:
            existing = db.execute(
                "SELECT id FROM users WHERE username = ? OR email = ?",
                (username, email),
            ).fetchone()
            if existing:
                errors.append("An account with that username or email already exists.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template("register.html", form=request.form)

        cursor = db.execute(
            """
            INSERT INTO users (username, full_name, email, password_hash, phone, address, role)
            VALUES (?, ?, ?, ?, ?, ?, 'customer')
            """,
            (username, full_name, email, hash_password(password), phone, address),
        )
        db.commit()

        session["user_id"] = cursor.lastrowid
        flash(f"Welcome to FoodDash, {full_name}! Your account is ready.", "success")
        return redirect(url_for("index"))

    return render_template("register.html", form={})


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("index"))

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip().lower()
        password = request.form.get("password", "")
        next_url = request.args.get("next") or request.form.get("next")

        db = get_db()
        user = db.execute(
            "SELECT * FROM users WHERE LOWER(username) = ? OR LOWER(email) = ?",
            (identifier, identifier),
        ).fetchone()

        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Invalid username/email or password.", "danger")
            return render_template("login.html", identifier=identifier)

        session.clear()
        session["user_id"] = user["id"]
        flash(f"Signed in as {user['full_name']}.", "success")

        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect(url_for("admin_dashboard" if user["role"] == "admin" else "index"))

    return render_template("login.html", identifier="")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        new_password = request.form.get("new_password", "")

        if len(full_name) < 2 or "@" not in email:
            flash("Please provide a valid full name and email.", "danger")
            return redirect(url_for("profile"))

        conflict = db.execute(
            "SELECT id FROM users WHERE email = ? AND id != ?",
            (email, g.user["id"]),
        ).fetchone()
        if conflict:
            flash("That email address is already linked to another account.", "danger")
            return redirect(url_for("profile"))

        if new_password:
            if len(new_password) < 6:
                flash("New password must be at least 6 characters.", "danger")
                return redirect(url_for("profile"))
            db.execute(
                """
                UPDATE users
                SET full_name = ?, email = ?, phone = ?, address = ?, password_hash = ?
                WHERE id = ?
                """,
                (full_name, email, phone, address, hash_password(new_password), g.user["id"]),
            )
        else:
            db.execute(
                """
                UPDATE users
                SET full_name = ?, email = ?, phone = ?, address = ?
                WHERE id = ?
                """,
                (full_name, email, phone, address, g.user["id"]),
            )
        db.commit()
        flash("Profile details updated successfully.", "success")
        return redirect(url_for("profile"))

    recent_orders = db.execute(
        """
        SELECT o.*, r.name AS restaurant_name, p.payment_status
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        LEFT JOIN payments p ON p.order_id = o.id
        WHERE o.user_id = ?
        ORDER BY o.created_at DESC
        LIMIT 5
        """,
        (g.user["id"],),
    ).fetchall()

    return render_template("profile.html", recent_orders=recent_orders)


# ---------------------------------------------------------------------------
# Feature 2 & 3: Restaurant Discovery & Menu Viewing
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    db = get_db()
    search = request.args.get("search", "").strip()
    cuisine = request.args.get("cuisine", "ALL").strip()

    query = "SELECT * FROM restaurants WHERE 1=1"
    params = []

    if search:
        query += " AND (LOWER(name) LIKE ? OR LOWER(cuisine) LIKE ? OR LOWER(description) LIKE ?)"
        pattern = f"%{search.lower()}%"
        params.extend([pattern, pattern, pattern])

    if cuisine and cuisine != "ALL":
        query += " AND cuisine = ?"
        params.append(cuisine)

    query += " ORDER BY is_open DESC, rating DESC, name ASC"
    restaurants = db.execute(query, params).fetchall()

    cuisines = [
        row["cuisine"]
        for row in db.execute("SELECT DISTINCT cuisine FROM restaurants ORDER BY cuisine ASC").fetchall()
    ]

    # Menu item counts per restaurant
    counts_rows = db.execute(
        "SELECT restaurant_id, COUNT(*) AS dish_count FROM menu_items WHERE is_available = 1 GROUP BY restaurant_id"
    ).fetchall()
    dish_counts = {row["restaurant_id"]: row["dish_count"] for row in counts_rows}

    return render_template(
        "index.html",
        restaurants=restaurants,
        cuisines=cuisines,
        dish_counts=dish_counts,
        search=search,
        selected_cuisine=cuisine,
    )


@app.route("/restaurant/<int:restaurant_id>")
def restaurant_detail(restaurant_id: int):
    db = get_db()
    restaurant = db.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
    if restaurant is None:
        flash("Restaurant not found.", "warning")
        return redirect(url_for("index"))

    veg_only = request.args.get("veg_only") == "1"
    search = request.args.get("search", "").strip()

    query = "SELECT * FROM menu_items WHERE restaurant_id = ?"
    params = [restaurant_id]
    if veg_only:
        query += " AND is_veg = 1"
    if search:
        query += " AND (LOWER(name) LIKE ? OR LOWER(description) LIKE ? OR LOWER(category) LIKE ?)"
        pattern = f"%{search.lower()}%"
        params.extend([pattern, pattern, pattern])
    query += " ORDER BY category ASC, name ASC"

    items = db.execute(query, params).fetchall()

    # Group items by category
    grouped_menu = {}
    for item in items:
        grouped_menu.setdefault(item["category"], []).append(item)

    cart_restaurant_id = None
    if g.user is not None:
        cart_row = db.execute(
            """
            SELECT m.restaurant_id
            FROM cart_items c
            JOIN menu_items m ON c.menu_item_id = m.id
            WHERE c.user_id = ?
            LIMIT 1
            """,
            (g.user["id"],),
        ).fetchone()
        if cart_row:
            cart_restaurant_id = cart_row["restaurant_id"]

    return render_template(
        "restaurant_detail.html",
        restaurant=restaurant,
        grouped_menu=grouped_menu,
        veg_only=veg_only,
        search=search,
        cart_restaurant_id=cart_restaurant_id,
    )


# ---------------------------------------------------------------------------
# Feature 4: Shopping Cart
# ---------------------------------------------------------------------------


@app.route("/cart")
@login_required
def view_cart():
    db = get_db()
    cart = get_cart_summary(db, g.user["id"])
    return render_template("cart.html", cart=cart)


@app.route("/cart/add", methods=["POST"])
@login_required
def add_to_cart():
    db = get_db()
    menu_item_id = request.form.get("menu_item_id", type=int)
    quantity = request.form.get("quantity", default=1, type=int)
    replace_cart = request.form.get("replace_cart") == "1"

    if not menu_item_id or quantity < 1:
        flash("Invalid menu item or quantity.", "danger")
        return redirect(request.referrer or url_for("index"))

    item = db.execute(
        """
        SELECT m.*, r.name AS restaurant_name, r.is_open
        FROM menu_items m
        JOIN restaurants r ON m.restaurant_id = r.id
        WHERE m.id = ?
        """,
        (menu_item_id,),
    ).fetchone()

    if item is None:
        flash("Food item not found.", "danger")
        return redirect(url_for("index"))
    if not item["is_open"] or not item["is_available"]:
        flash("This item or restaurant is currently unavailable.", "warning")
        return redirect(url_for("restaurant_detail", restaurant_id=item["restaurant_id"]))

    # Check if user already has items from a different restaurant
    existing_rest = db.execute(
        """
        SELECT DISTINCT m.restaurant_id, r.name AS restaurant_name
        FROM cart_items c
        JOIN menu_items m ON c.menu_item_id = m.id
        JOIN restaurants r ON m.restaurant_id = r.id
        WHERE c.user_id = ?
        """,
        (g.user["id"],),
    ).fetchone()

    if existing_rest and existing_rest["restaurant_id"] != item["restaurant_id"]:
        if replace_cart:
            db.execute("DELETE FROM cart_items WHERE user_id = ?", (g.user["id"],))
        else:
            flash(
                f"Your cart currently contains items from {existing_rest['restaurant_name']}. "
                "Clear your cart first or use 'Switch Restaurant' to start a new order.",
                "warning",
            )
            return redirect(url_for("view_cart"))

    existing_item = db.execute(
        "SELECT id, quantity FROM cart_items WHERE user_id = ? AND menu_item_id = ?",
        (g.user["id"], menu_item_id),
    ).fetchone()

    if existing_item:
        db.execute(
            "UPDATE cart_items SET quantity = quantity + ? WHERE id = ?",
            (quantity, existing_item["id"]),
        )
    else:
        db.execute(
            "INSERT INTO cart_items (user_id, menu_item_id, quantity) VALUES (?, ?, ?)",
            (g.user["id"], menu_item_id, quantity),
        )
    db.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        cart = get_cart_summary(db, g.user["id"])
        return jsonify({"success": True, "cart_count": cart["item_count"], "message": f"Added {item['name']} to cart"})

    flash(f"Added {item['name']} to your cart.", "success")
    return redirect(request.referrer or url_for("restaurant_detail", restaurant_id=item["restaurant_id"]))


@app.route("/cart/update/<int:cart_id>", methods=["POST"])
@login_required
def update_cart_item(cart_id: int):
    db = get_db()
    action = request.form.get("action")
    quantity = request.form.get("quantity", type=int)

    row = db.execute(
        "SELECT * FROM cart_items WHERE id = ? AND user_id = ?",
        (cart_id, g.user["id"]),
    ).fetchone()

    if row is None:
        flash("Cart item not found.", "warning")
        return redirect(url_for("view_cart"))

    new_qty = row["quantity"]
    if action == "inc":
        new_qty += 1
    elif action == "dec":
        new_qty -= 1
    elif quantity is not None:
        new_qty = quantity

    if new_qty <= 0:
        db.execute("DELETE FROM cart_items WHERE id = ?", (cart_id,))
        flash("Item removed from cart.", "info")
    else:
        db.execute("UPDATE cart_items SET quantity = ? WHERE id = ?", (new_qty, cart_id))
        flash("Cart quantity updated.", "success")

    db.commit()
    return redirect(url_for("view_cart"))


@app.route("/cart/remove/<int:cart_id>", methods=["POST"])
@login_required
def remove_cart_item(cart_id: int):
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE id = ? AND user_id = ?", (cart_id, g.user["id"]))
    db.commit()
    flash("Item removed from cart.", "info")
    return redirect(url_for("view_cart"))


@app.route("/cart/clear", methods=["POST"])
@login_required
def clear_cart():
    db = get_db()
    db.execute("DELETE FROM cart_items WHERE user_id = ?", (g.user["id"],))
    db.commit()
    flash("Shopping cart cleared.", "info")
    return redirect(url_for("view_cart"))


# ---------------------------------------------------------------------------
# Feature 5 & 6: Order Management + Simulated Payment Processing
# ---------------------------------------------------------------------------


@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    db = get_db()
    cart = get_cart_summary(db, g.user["id"])

    if not cart["items"]:
        flash("Your cart is empty. Add items from a restaurant before checking out.", "warning")
        return redirect(url_for("index"))

    if request.method == "POST":
        delivery_address = request.form.get("delivery_address", "").strip()
        contact_phone = request.form.get("contact_phone", "").strip()
        special_instructions = request.form.get("special_instructions", "").strip()
        payment_method = request.form.get("payment_method", "UPI")
        simulate_outcome = request.form.get("simulate_outcome", "success")

        if len(delivery_address) < 6:
            flash("Please provide a complete delivery address.", "danger")
            return render_template("checkout.html", cart=cart, payment_methods=PAYMENT_METHODS)
        if len(contact_phone) < 7:
            flash("Please provide a valid contact phone number.", "danger")
            return render_template("checkout.html", cart=cart, payment_methods=PAYMENT_METHODS)
        if payment_method not in PAYMENT_METHODS:
            flash("Please select a valid payment method.", "danger")
            return render_template("checkout.html", cart=cart, payment_methods=PAYMENT_METHODS)

        # Generate unique order number
        max_id_row = db.execute("SELECT COALESCE(MAX(id), 0) AS max_id FROM orders").fetchone()
        next_num = 1001 + max_id_row["max_id"]
        order_number = f"ORD-{next_num}"

        initial_status = (
            "Confirmed"
            if (payment_method != "Cash on Delivery" and simulate_outcome != "fail")
            else "Order Placed"
        )

        # 1. Create Order (Order Management)
        cursor = db.execute(
            """
            INSERT INTO orders (
                order_number, user_id, restaurant_id, delivery_address, contact_phone,
                special_instructions, subtotal, tax, delivery_fee, total_amount, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_number,
                g.user["id"],
                cart["restaurant"]["id"],
                delivery_address,
                contact_phone,
                special_instructions,
                cart["subtotal"],
                cart["tax"],
                cart["delivery_fee"],
                cart["total"],
                initial_status,
            ),
        )
        order_id = cursor.lastrowid

        # 2. Persist Order Line Items
        for item in cart["items"]:
            db.execute(
                """
                INSERT INTO order_items (order_id, menu_item_id, item_name, unit_price, quantity, line_total)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    item["menu_item_id"],
                    item["item_name"],
                    item["price"],
                    item["quantity"],
                    item["line_total"],
                ),
            )

        # 3. Simulated Payment Processing (Payment Management)
        payment_result = process_simulated_payment(
            db,
            order_id=order_id,
            user_id=g.user["id"],
            amount=cart["total"],
            payment_method=payment_method,
            simulate_outcome=simulate_outcome,
        )

        # 4. Initialize Delivery Record (Delivery Management)
        create_initial_delivery(db, order_id, cart["restaurant"]["delivery_time_mins"])

        # 5. Clear Shopping Cart (Shopping Cart)
        db.execute("DELETE FROM cart_items WHERE user_id = ?", (g.user["id"],))
        db.commit()

        if payment_result["payment_status"] == "Failed":
            flash(
                f"Order {order_number} was created, but payment failed ({payment_result['transaction_id']}). "
                "You can retry payment on the order page.",
                "warning",
            )
        else:
            flash(
                f"Order {order_number} placed successfully! Payment status: {payment_result['payment_status']}.",
                "success",
            )

        return redirect(url_for("order_detail", order_id=order_id))

    return render_template("checkout.html", cart=cart, payment_methods=PAYMENT_METHODS)


@app.route("/orders")
@login_required
def list_orders():
    db = get_db()
    orders = db.execute(
        """
        SELECT
            o.*,
            r.name AS restaurant_name,
            r.cuisine,
            p.payment_method,
            p.payment_status,
            p.transaction_id,
            d.delivery_status,
            d.driver_name,
            d.estimated_minutes
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        LEFT JOIN payments p ON p.order_id = o.id
        LEFT JOIN deliveries d ON d.order_id = o.id
        WHERE o.user_id = ?
        ORDER BY o.created_at DESC
        """,
        (g.user["id"],),
    ).fetchall()

    return render_template("orders.html", orders=orders)


@app.route("/orders/<int:order_id>")
@login_required
def order_detail(order_id: int):
    db = get_db()
    order = db.execute(
        """
        SELECT
            o.*,
            r.name AS restaurant_name,
            r.address AS restaurant_address,
            r.phone AS restaurant_phone,
            u.full_name AS customer_name,
            u.email AS customer_email
        FROM orders o
        JOIN restaurants r ON o.restaurant_id = r.id
        JOIN users u ON o.user_id = u.id
        WHERE o.id = ?
        """,
        (order_id,),
    ).fetchone()

    if order is None:
        flash("Order not found.", "warning")
        return redirect(url_for("list_orders"))

    if order["user_id"] != g.user["id"] and g.user["role"] != "admin":
        flash("You do not have permission to view this order.", "danger")
        return redirect(url_for("list_orders"))

    items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order_id,)).fetchall()
    payment = db.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
    delivery = db.execute("SELECT * FROM deliveries WHERE order_id = ?", (order_id,)).fetchone()

    current_stage_idx = ORDER_STAGES.index(order["status"]) if order["status"] in ORDER_STAGES else -1

    return render_template(
        "order_detail.html",
        order=order,
        items=items,
        payment=payment,
        delivery=delivery,
        current_stage_idx=current_stage_idx,
        payment_methods=PAYMENT_METHODS,
    )


@app.route("/payments/<int:order_id>/retry", methods=["POST"])
@login_required
def retry_payment(order_id: int):
    """Simulated Payment retry endpoint updating Payment and Order Tracking status."""
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None or (order["user_id"] != g.user["id"] and g.user["role"] != "admin"):
        flash("Order not found.", "danger")
        return redirect(url_for("list_orders"))

    method = request.form.get("payment_method", "UPI")
    if method not in PAYMENT_METHODS:
        method = "UPI"

    new_txn = f"TXN-{uuid.uuid4().hex[:8].upper()}"
    db.execute(
        """
        UPDATE payments
        SET payment_method = ?, payment_status = 'Paid', transaction_id = ?, paid_at = CURRENT_TIMESTAMP
        WHERE order_id = ?
        """,
        (method, new_txn, order_id),
    )

    if order["status"] == "Order Placed":
        db.execute(
            "UPDATE orders SET status = 'Confirmed', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (order_id,),
        )
    db.commit()

    flash(f"Payment completed via {method} ({new_txn}). Order confirmed!", "success")
    return redirect(url_for("order_detail", order_id=order_id))


@app.route("/orders/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel_order(order_id: int):
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None or (order["user_id"] != g.user["id"] and g.user["role"] != "admin"):
        flash("Order not found.", "danger")
        return redirect(url_for("list_orders"))

    if order["status"] not in ("Order Placed", "Confirmed"):
        flash("Orders already in preparation or out for delivery cannot be cancelled.", "warning")
        return redirect(url_for("order_detail", order_id=order_id))

    db.execute(
        "UPDATE orders SET status = 'Cancelled', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (order_id,),
    )
    # Automatically refund paid orders
    db.execute(
        """
        UPDATE payments
        SET payment_status = 'Refunded'
        WHERE order_id = ? AND payment_status = 'Paid'
        """,
        (order_id,),
    )
    db.execute(
        """
        UPDATE deliveries
        SET notes = 'Order cancelled prior to dispatch.', updated_at = CURRENT_TIMESTAMP
        WHERE order_id = ?
        """,
        (order_id,),
    )
    db.commit()
    flash(f"Order {order['order_number']} has been cancelled.", "info")
    return redirect(url_for("order_detail", order_id=order_id))


# ---------------------------------------------------------------------------
# Feature 7: Order Tracking Lookup & Live Status API
# ---------------------------------------------------------------------------


@app.route("/track", methods=["GET", "POST"])
def track_order():
    order_number = (
        request.form.get("order_number") or request.args.get("order_number") or ""
    ).strip().upper()
    tracked_order = None
    items = []
    payment = None
    delivery = None
    stage_idx = -1

    if order_number:
        db = get_db()
        tracked_order = db.execute(
            """
            SELECT o.*, r.name AS restaurant_name, r.address AS restaurant_address
            FROM orders o
            JOIN restaurants r ON o.restaurant_id = r.id
            WHERE UPPER(o.order_number) = ?
            """,
            (order_number,),
        ).fetchone()

        if tracked_order:
            items = db.execute(
                "SELECT * FROM order_items WHERE order_id = ?", (tracked_order["id"],)
            ).fetchall()
            payment = db.execute(
                "SELECT * FROM payments WHERE order_id = ?", (tracked_order["id"],)
            ).fetchone()
            delivery = db.execute(
                "SELECT * FROM deliveries WHERE order_id = ?", (tracked_order["id"],)
            ).fetchone()
            if tracked_order["status"] in ORDER_STAGES:
                stage_idx = ORDER_STAGES.index(tracked_order["status"])
        else:
            flash(f"No order found with number {order_number}. Try ORD-1001 or ORD-1002.", "warning")

    return render_template(
        "track.html",
        order_number=order_number,
        order=tracked_order,
        items=items,
        payment=payment,
        delivery=delivery,
        current_stage_idx=stage_idx,
    )


@app.route("/api/orders/<string:order_number>/status")
def api_order_status(order_number: str):
    """JSON endpoint for live order tracking checks."""
    db = get_db()
    row = db.execute(
        """
        SELECT o.order_number, o.status, o.updated_at, p.payment_status, d.delivery_status, d.driver_name, d.estimated_minutes
        FROM orders o
        LEFT JOIN payments p ON p.order_id = o.id
        LEFT JOIN deliveries d ON d.order_id = o.id
        WHERE UPPER(o.order_number) = ?
        """,
        (order_number.upper(),),
    ).fetchone()

    if row is None:
        return jsonify({"error": "Order not found"}), 404
    return jsonify(dict(row))


# ---------------------------------------------------------------------------
# Feature 2, 3, 5, 6, 7, 8: Monolithic Admin & Operations Console
# ---------------------------------------------------------------------------


@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    restaurants = db.execute("SELECT * FROM restaurants ORDER BY id DESC").fetchall()
    menu_items = db.execute(
        """
        SELECT m.*, r.name AS restaurant_name
        FROM menu_items m
        JOIN restaurants r ON m.restaurant_id = r.id
        ORDER BY r.name ASC, m.category ASC, m.name ASC
        """
    ).fetchall()
    orders = db.execute(
        """
        SELECT
            o.*,
            u.full_name AS customer_name,
            u.username AS customer_username,
            r.name AS restaurant_name,
            p.id AS payment_id,
            p.payment_method,
            p.payment_status,
            p.transaction_id,
            d.driver_name,
            d.driver_phone,
            d.vehicle_number,
            d.estimated_minutes,
            d.delivery_status,
            d.notes AS delivery_notes
        FROM orders o
        JOIN users u ON o.user_id = u.id
        JOIN restaurants r ON o.restaurant_id = r.id
        LEFT JOIN payments p ON p.order_id = o.id
        LEFT JOIN deliveries d ON d.order_id = o.id
        ORDER BY o.created_at DESC
        """
    ).fetchall()
    users = db.execute(
        "SELECT id, username, full_name, email, phone, role, created_at FROM users ORDER BY created_at DESC"
    ).fetchall()

    metrics = {
        "total_users": len(users),
        "total_restaurants": len(restaurants),
        "total_menu_items": len(menu_items),
        "total_orders": len(orders),
        "revenue": round(
            sum(o["total_amount"] for o in orders if o["payment_status"] == "Paid"), 2
        ),
        "active_deliveries": sum(
            1 for o in orders if o["delivery_status"] in ("Assigned", "Picked Up", "In Transit")
        ),
    }

    return render_template(
        "admin.html",
        restaurants=restaurants,
        menu_items=menu_items,
        orders=orders,
        users=users,
        metrics=metrics,
        order_statuses=ORDER_STAGES + ["Cancelled"],
        delivery_statuses=DELIVERY_STATUSES,
        payment_statuses=PAYMENT_STATUSES,
    )


@app.route("/admin/restaurants/add", methods=["POST"])
@admin_required
def admin_add_restaurant():
    name = request.form.get("name", "").strip()
    cuisine = request.form.get("cuisine", "").strip()
    description = request.form.get("description", "").strip()
    address = request.form.get("address", "").strip()
    phone = request.form.get("phone", "").strip()
    delivery_time_mins = request.form.get("delivery_time_mins", default=30, type=int)
    rating = request.form.get("rating", default=4.5, type=float)
    badge_color = request.form.get("badge_color", "#ea580c").strip() or "#ea580c"

    if not name or not cuisine or not address:
        flash("Restaurant name, cuisine, and address are required.", "danger")
        return redirect(url_for("admin_dashboard") + "#restaurants")

    db = get_db()
    db.execute(
        """
        INSERT INTO restaurants (name, cuisine, description, address, phone, rating, delivery_time_mins, badge_color, is_open)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (name, cuisine, description or "Freshly prepared meals.", address, phone or "N/A", rating, delivery_time_mins, badge_color),
    )
    db.commit()
    flash(f"Restaurant '{name}' added.", "success")
    return redirect(url_for("admin_dashboard") + "#restaurants")


@app.route("/admin/restaurants/<int:restaurant_id>/toggle", methods=["POST"])
@admin_required
def admin_toggle_restaurant(restaurant_id: int):
    db = get_db()
    db.execute(
        "UPDATE restaurants SET is_open = CASE WHEN is_open = 1 THEN 0 ELSE 1 END WHERE id = ?",
        (restaurant_id,),
    )
    db.commit()
    flash("Restaurant availability updated.", "info")
    return redirect(url_for("admin_dashboard") + "#restaurants")


@app.route("/admin/restaurants/<int:restaurant_id>/delete", methods=["POST"])
@admin_required
def admin_delete_restaurant(restaurant_id: int):
    db = get_db()
    db.execute("DELETE FROM restaurants WHERE id = ?", (restaurant_id,))
    db.commit()
    flash("Restaurant removed.", "info")
    return redirect(url_for("admin_dashboard") + "#restaurants")


@app.route("/admin/menu/add", methods=["POST"])
@admin_required
def admin_add_menu_item():
    restaurant_id = request.form.get("restaurant_id", type=int)
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    category = request.form.get("category", "").strip() or "Mains"
    price = request.form.get("price", type=float)
    is_veg = 1 if request.form.get("is_veg") == "1" else 0

    if not restaurant_id or not name or price is None or price <= 0:
        flash("Valid restaurant, item name, and positive price are required.", "danger")
        return redirect(url_for("admin_dashboard") + "#menu")

    db = get_db()
    db.execute(
        """
        INSERT INTO menu_items (restaurant_id, name, description, category, price, is_veg, is_available)
        VALUES (?, ?, ?, ?, ?, ?, 1)
        """,
        (restaurant_id, name, description or "Chef special.", category, round(price, 2), is_veg),
    )
    db.commit()
    flash(f"Menu item '{name}' added.", "success")
    return redirect(url_for("admin_dashboard") + "#menu")


@app.route("/admin/menu/<int:item_id>/toggle", methods=["POST"])
@admin_required
def admin_toggle_menu_item(item_id: int):
    db = get_db()
    db.execute(
        "UPDATE menu_items SET is_available = CASE WHEN is_available = 1 THEN 0 ELSE 1 END WHERE id = ?",
        (item_id,),
    )
    db.commit()
    flash("Menu item availability updated.", "info")
    return redirect(url_for("admin_dashboard") + "#menu")


@app.route("/admin/menu/<int:item_id>/delete", methods=["POST"])
@admin_required
def admin_delete_menu_item(item_id: int):
    db = get_db()
    db.execute("DELETE FROM menu_items WHERE id = ?", (item_id,))
    db.commit()
    flash("Menu item removed.", "info")
    return redirect(url_for("admin_dashboard") + "#menu")


@app.route("/admin/orders/<int:order_id>/status", methods=["POST"])
@admin_required
def admin_update_order_status(order_id: int):
    status = request.form.get("status", "")
    if status not in ORDER_STAGES + ["Cancelled"]:
        flash("Invalid order status.", "danger")
        return redirect(url_for("admin_dashboard") + "#orders")

    db = get_db()
    db.execute(
        "UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (status, order_id),
    )
    if status == "Delivered":
        db.execute(
            "UPDATE deliveries SET delivery_status = 'Delivered', updated_at = CURRENT_TIMESTAMP WHERE order_id = ?",
            (order_id,),
        )
        db.execute(
            """
            UPDATE payments SET payment_status = 'Paid', paid_at = COALESCE(paid_at, CURRENT_TIMESTAMP)
            WHERE order_id = ? AND payment_method = 'Cash on Delivery' AND payment_status = 'Pending'
            """,
            (order_id,),
        )
    db.commit()
    flash(f"Order status updated to '{status}'.", "success")
    return redirect(url_for("admin_dashboard") + "#orders")


@app.route("/admin/payments/<int:order_id>/update", methods=["POST"])
@admin_required
def admin_update_payment(order_id: int):
    payment_status = request.form.get("payment_status", "")
    if payment_status not in PAYMENT_STATUSES:
        flash("Invalid payment status.", "danger")
        return redirect(url_for("admin_dashboard") + "#orders")

    db = get_db()
    if payment_status == "Paid":
        db.execute(
            "UPDATE payments SET payment_status = 'Paid', paid_at = COALESCE(paid_at, CURRENT_TIMESTAMP) WHERE order_id = ?",
            (order_id,),
        )
        db.execute(
            "UPDATE orders SET status = 'Confirmed', updated_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'Order Placed'",
            (order_id,),
        )
    else:
        db.execute(
            "UPDATE payments SET payment_status = ? WHERE order_id = ?",
            (payment_status, order_id),
        )
    db.commit()
    flash(f"Payment status updated to '{payment_status}'.", "success")
    return redirect(url_for("admin_dashboard") + "#orders")


@app.route("/admin/deliveries/<int:order_id>/update", methods=["POST"])
@admin_required
def admin_update_delivery(order_id: int):
    driver_name = request.form.get("driver_name", "").strip() or "Unassigned"
    driver_phone = request.form.get("driver_phone", "").strip()
    vehicle_number = request.form.get("vehicle_number", "").strip()
    estimated_minutes = request.form.get("estimated_minutes", default=30, type=int)
    delivery_status = request.form.get("delivery_status", "Unassigned")
    notes = request.form.get("notes", "").strip()

    if delivery_status not in DELIVERY_STATUSES:
        flash("Invalid delivery status.", "danger")
        return redirect(url_for("admin_dashboard") + "#deliveries")

    db = get_db()
    db.execute(
        """
        UPDATE deliveries
        SET driver_name = ?,
            driver_phone = ?,
            vehicle_number = ?,
            estimated_minutes = ?,
            delivery_status = ?,
            notes = ?,
            assigned_at = COALESCE(assigned_at, CURRENT_TIMESTAMP),
            updated_at = CURRENT_TIMESTAMP
        WHERE order_id = ?
        """,
        (
            driver_name,
            driver_phone,
            vehicle_number,
            estimated_minutes,
            delivery_status,
            notes,
            order_id,
        ),
    )
    # Trigger internal communication between Delivery Management and Order Tracking + Payment
    sync_order_from_delivery(db, order_id, delivery_status)
    db.commit()

    flash(f"Delivery updated ({delivery_status}) and order tracking synced.", "success")
    return redirect(url_for("admin_dashboard") + "#deliveries")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    app.run(host="127.0.0.1", port=port, debug=True)
