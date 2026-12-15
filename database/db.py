"""Shared SQLite database helper and initial seed logic."""

import sqlite3
from pathlib import Path
from flask import g
from werkzeug.security import generate_password_hash


def hash_password(password: str) -> str:
    """Hash password using PBKDF2-SHA256 for broad Python/OpenSSL compatibility."""
    return generate_password_hash(password, method="pbkdf2:sha256")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "food_ordering.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"


def create_connection(db_path: Path = None) -> sqlite3.Connection:
    """Create a SQLite connection with row dictionary access and foreign keys enabled."""
    target_path = db_path if db_path is not None else DB_PATH
    conn = sqlite3.connect(str(target_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_db() -> sqlite3.Connection:
    """Return per-request SQLite connection stored on Flask global `g`."""
    if "db" not in g:
        g.db = create_connection()
    return g.db


def close_db(e=None) -> None:
    """Close per-request database connection."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path: Path = None) -> None:
    """Initialize database schema and seed initial data if database is empty."""
    conn = create_connection(db_path)
    try:
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        conn.executescript(schema_sql)

        user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if user_count == 0:
            _seed_data(conn)
        conn.commit()
    finally:
        conn.close()


def _seed_data(conn: sqlite3.Connection) -> None:
    """Insert initial users, restaurants, menu items, and sample orders."""
    users = [
        (
            "admin",
            "System Administrator",
            "admin@fooddash.local",
            hash_password("admin123"),
            "+91 90000 00001",
            "FoodDash Operations Hub, Block A",
            "admin",
        ),
        (
            "joel",
            "Joel S (URK24CS1180)",
            "joel@student.edu",
            hash_password("student123"),
            "+91 98765 43210",
            "Hostel Block B, Room 204, Karunya Nagar",
            "customer",
        ),
    ]
    conn.executemany(
        """
        INSERT INTO users (username, full_name, email, password_hash, phone, address, role)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        users,
    )

    restaurants = [
        (
            "Spice Garden Bistro",
            "South & North Indian",
            "Authentic tandoori platters, rich curries, and crispy dosas prepared fresh to order.",
            "14 MG Road, RS Puram",
            "+91 422 254 1101",
            4.7,
            25,
            "#ea580c",
            1,
        ),
        (
            "Napoli Woodfire Kitchen",
            "Italian & Artisan Pizza",
            "Hand-stretched sourdough crusts baked in a 450°C stone oven with San Marzano tomatoes.",
            "88 Race Course Avenue",
            "+91 422 222 4480",
            4.6,
            30,
            "#dc2626",
            1,
        ),
        (
            "Sakura Noodle Bar",
            "Japanese & Pan-Asian",
            "Slow-simmered ramen broths, wok-tossed dim sum, and crispy teriyaki bowls.",
            "22 Avinashi Plaza, Peelamedu",
            "+91 422 259 8832",
            4.8,
            35,
            "#be123c",
            1,
        ),
        (
            "Green Bowl Express",
            "Healthy Bowls & Salads",
            "Protein-packed grain bowls, cold-pressed smoothies, and grilled wraps.",
            "5 Brookefields Lane",
            "+91 422 247 3390",
            4.5,
            20,
            "#15803d",
            1,
        ),
    ]
    conn.executemany(
        """
        INSERT INTO restaurants (
            name, cuisine, description, address, phone, rating, delivery_time_mins, badge_color, is_open
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        restaurants,
    )

    menu_items = [
        # Restaurant 1: Spice Garden Bistro
        (1, "Paneer Butter Masala", "Cottage cheese simmered in creamy spiced tomato makhani gravy.", "Main Course", 240.0, 1, 1),
        (1, "Hyderabad Chicken Biryani", "Fragrant basmati rice slow-cooked with saffron and marinated chicken.", "Rice & Biryani", 290.0, 0, 1),
        (1, "Garlic Butter Naan (2 pcs)", "Tandoor-baked leavened flatbread brushed with roasted garlic butter.", "Breads", 90.0, 1, 1),
        (1, "Ghee Roast Masala Dosa", "Crisp golden crepe filled with spiced potato masala and chutneys.", "South Indian", 130.0, 1, 1),

        # Restaurant 2: Napoli Woodfire Kitchen
        (2, "Margherita Classica", "Fresh mozzarella, crushed plum tomatoes, sweet basil, and olive oil.", "Woodfire Pizza", 320.0, 1, 1),
        (2, "Pepperoni Diavola", "Crispy smoky pepperoni, mozzarella fior di latte, and chili honey.", "Woodfire Pizza", 390.0, 0, 1),
        (2, "Truffle Mushroom Alfredo", "Fettuccine tossed in roasted garlic cream, parmesan, and wild mushrooms.", "Pasta", 310.0, 1, 1),
        (2, "Cheesy Garlic Focaccia", "Warm rosemary focaccia topped with melted herb mozzarella.", "Sides", 160.0, 1, 1),

        # Restaurant 3: Sakura Noodle Bar
        (3, "Spicy Miso Ramen", "Rich fermented miso broth with noodles, soft egg, corn, and nori.", "Ramen", 340.0, 1, 1),
        (3, "Chicken Teriyaki Donburi", "Glazed grilled chicken over steamed sushi rice with sesame greens.", "Rice Bowls", 320.0, 0, 1),
        (3, "Crispy Veg Gyoza (6 pcs)", "Pan-seared dumplings served with soy-ginger dipping sauce.", "Starters", 190.0, 1, 1),
        (3, "Pad Thai Noodles", "Tamarind stir-fried rice noodles with crushed peanuts and lime.", "Noodles", 270.0, 1, 1),

        # Restaurant 4: Green Bowl Express
        (4, "Mediterranean Quinoa Bowl", "Tri-color quinoa, roasted chickpeas, feta, olives, and lemon tahini.", "Power Bowls", 260.0, 1, 1),
        (4, "Grilled Herb Chicken Salad", "Char-grilled chicken breast, baby spinach, avocado, and vinaigrette.", "Salads", 285.0, 0, 1),
        (4, "Falafel Hummus Wrap", "Crispy herb falafel wrapped with creamy hummus and pickled slaw.", "Wraps", 210.0, 1, 1),
        (4, "Mango Berry Smoothie", "Fresh mango, Greek yogurt, chia seeds, and honey blend.", "Beverages", 150.0, 1, 1),
    ]
    conn.executemany(
        """
        INSERT INTO menu_items (restaurant_id, name, description, category, price, is_veg, is_available)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        menu_items,
    )

    # Sample Order 1: Completed order for Joel (user_id=2)
    conn.execute(
        """
        INSERT INTO orders (
            order_number, user_id, restaurant_id, delivery_address, contact_phone,
            special_instructions, subtotal, tax, delivery_fee, total_amount, status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "ORD-1001",
            2,
            1,
            "Hostel Block B, Room 204, Karunya Nagar",
            "+91 98765 43210",
            "Include extra mint chutney.",
            330.0,
            16.5,
            30.0,
            376.5,
            "Delivered",
        ),
    )
    conn.executemany(
        """
        INSERT INTO order_items (order_id, menu_item_id, item_name, unit_price, quantity, line_total)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (1, 1, "Paneer Butter Masala", 240.0, 1, 240.0),
            (1, 3, "Garlic Butter Naan (2 pcs)", 90.0, 1, 90.0),
        ],
    )
    conn.execute(
        """
        INSERT INTO payments (order_id, user_id, amount, payment_method, payment_status, transaction_id, paid_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (1, 2, 376.5, "UPI", "Paid", "TXN-8841201"),
    )
    conn.execute(
        """
        INSERT INTO deliveries (
            order_id, driver_name, driver_phone, vehicle_number, estimated_minutes,
            delivery_status, notes, assigned_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (1, "Arjun Kumar", "+91 98400 11223", "TN 38 BQ 4512", 25, "Delivered", "Handed over at Hostel Gate B."),
    )

    # Sample Order 2: Active order Out for Delivery for Joel (user_id=2)
    conn.execute(
        """
        INSERT INTO orders (
            order_number, user_id, restaurant_id, delivery_address, contact_phone,
            special_instructions, subtotal, tax, delivery_fee, total_amount, status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "ORD-1002",
            2,
            2,
            "Hostel Block B, Room 204, Karunya Nagar",
            "+91 98765 43210",
            "Call upon arrival at main gate.",
            480.0,
            24.0,
            30.0,
            534.0,
            "Out for Delivery",
        ),
    )
    conn.executemany(
        """
        INSERT INTO order_items (order_id, menu_item_id, item_name, unit_price, quantity, line_total)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            (2, 5, "Margherita Classica", 320.0, 1, 320.0),
            (2, 8, "Cheesy Garlic Focaccia", 160.0, 1, 160.0),
        ],
    )
    conn.execute(
        """
        INSERT INTO payments (order_id, user_id, amount, payment_method, payment_status, transaction_id, paid_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (2, 2, 534.0, "Card", "Paid", "TXN-8841299"),
    )
    conn.execute(
        """
        INSERT INTO deliveries (
            order_id, driver_name, driver_phone, vehicle_number, estimated_minutes,
            delivery_status, notes, assigned_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (2, "Karthik Raja", "+91 97890 55441", "TN 38 CR 9087", 15, "In Transit", "Picked up hot from Napoli Woodfire Kitchen."),
    )
