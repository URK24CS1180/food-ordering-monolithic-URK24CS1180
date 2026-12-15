# Monolithic Architecture Explanation — FoodDash

**Student Register Number:** `URK24CS1180`  
**Repository:** `food-ordering-monolithic-URK24CS1180`  
**Architecture Diagram:** [`../diagrams/monolithic-architecture.png`](../diagrams/monolithic-architecture.png)

---

## 1. Overview of Monolithic Architecture

**FoodDash** is implemented as a **single-process Monolithic Web Application** built with **Python Flask**, **Jinja2 templates**, **HTML5 / CSS3 / JavaScript**, and a **shared SQLite relational database** (`database/food_ordering.db`).

In a monolithic architecture, all user-facing presentation templates, business workflows, authentication rules, and data-access queries reside within **one deployable codebase** (`app.py`) and execute inside a **single operating-system process** backed by a **single shared database**.

---

## 2. Architectural Layers

### 2.1 Customer / Admin Browser (Client Layer)
- Renders HTML5 pages returned by Flask (`templates/`), applies layout styling (`static/css/style.css`), and executes lightweight DOM/AJAX enhancements (`static/js/app.js`).
- Maintains a signed HTTP-only session cookie so Flask identifies the authenticated customer or administrator across requests.
- Issues `fetch('/api/orders/<order_number>/status')` calls for live order-tracking refreshes.

### 2.2 Frontend Presentation Layer (`templates/` & `static/`)
- **Server-Side Rendered Views (Jinja2):** `base.html`, `index.html`, `restaurant_detail.html`, `login.html`, `register.html`, `profile.html`, `cart.html`, `checkout.html`, `orders.html`, `order_detail.html`, `track.html`, and `admin.html`.
- **Responsive Design:** CSS Grid and Flexbox rules adapt seamlessly across desktop and mobile viewports without external CDN dependencies.

### 2.3 Single Flask Application (`app.py`) — All 8 Features
All eight core application modules live inside `app.py` and share Flask's request lifecycle (`@app.before_request`, `g.db`, `g.user`, `g.cart_count`):

1. **User Management (`/register`, `/login`, `/logout`, `/profile`):**
   - Registers new customers with PBKDF2-SHA256 hashed passwords (`werkzeug.security`), authenticates login credentials, manages session state, and lets users update contact phone and delivery address.
2. **Restaurant Management (`/`, `/admin/restaurants/*`):**
   - Displays restaurants with cuisine tags, ratings, delivery estimates, and open/closed indicators; allows administrators to add, toggle open/closed status, and delete restaurants.
3. **Menu Management (`/restaurant/<id>`, `/admin/menu/*`):**
   - Displays categorized dishes, descriptions, vegetarian/non-vegetarian markers, prices, and availability; allows administrators to add, toggle availability, and remove items.
4. **Shopping Cart (`/cart`, `/cart/add`, `/cart/update/<id>`, `/cart/remove/<id>`, `/cart/clear`):**
   - Persists cart items in the shared `cart_items` table, enforces single-restaurant order integrity (with one-click restaurant switching), increments/decrements item quantities, and calculates subtotal, 5% GST tax, and delivery fee.
5. **Order Management (`/checkout`, `/orders`, `/orders/<id>`, `/orders/<id>/cancel`):**
   - Converts the active shopping cart into a persistent `orders` record (`ORD-XXXX`) with itemized `order_items` rows and handles cancellation.
6. **Payment Management (`/checkout`, `/payments/<id>/retry`, `/admin/payments/<id>/update`):**
   - Runs a simulated payment processor (`process_simulated_payment`) supporting Card, UPI, Wallet, and Cash on Delivery, recording `Paid`, `Pending`, `Failed`, or `Refunded` status and unique `TXN-...` references.
7. **Order Tracking (`/orders/<id>`, `/track`, `/api/orders/<order_number>/status`, `/admin/orders/<id>/status`):**
   - Visualizes real-time progress across five stages (`Order Placed` -> `Confirmed` -> `Preparing` -> `Out for Delivery` -> `Delivered`) and exposes a JSON status polling endpoint.
8. **Delivery Management (`/admin/deliveries/<id>/update`):**
   - Assigns rider name, phone, vehicle number, ETA, and delivery status (`Unassigned`, `Assigned`, `Picked Up`, `In Transit`, `Delivered`).

---

## 3. Internal Communication Between Application Features

Because all eight features execute inside the same Python/Flask process and share one SQLite connection (`get_db()`), inter-feature communication happens through **direct in-process function calls** and **ACID database transactions** (no network calls or message brokers required):

1. **User Management -> Order Management:**  
   During `/checkout`, the form pre-fills the customer's saved `address` and `phone` directly from `g.user` (loaded from the `users` table).
2. **Restaurant/Menu Management -> Shopping Cart:**  
   `/cart/add` validates item availability (`menu_items.is_available`) and restaurant open state (`restaurants.is_open`), and checks single-restaurant cart constraints via a SQL `JOIN`.
3. **Shopping Cart -> Order Management -> Payment Management -> Delivery Management (Checkout Pipeline):**  
   Submitting `/checkout` executes a single coordinated workflow inside Flask:
   - Reads itemized totals from `get_cart_summary(db, user_id)` (**Shopping Cart**).
   - Inserts `orders` and `order_items` (**Order Management**).
   - Calls `process_simulated_payment(...)` (**Payment Management**) to generate a `payments` row and set `Confirmed` if paid immediately.
   - Calls `create_initial_delivery(...)` (**Delivery Management**) to create a `deliveries` record.
   - Deletes the user's rows from `cart_items` (**Shopping Cart**) and commits the SQLite transaction atomically.
4. **Payment Management -> Order Tracking:**  
   When a user retries a `Failed` or `Pending` payment via `/payments/<order_id>/retry`, updating `payments.payment_status` to `'Paid'` automatically advances `orders.status` from `'Order Placed'` to `'Confirmed'`.
5. **Order Cancellation -> Payment & Delivery:**  
   Cancelling an order via `/orders/<order_id>/cancel` updates `orders.status` to `'Cancelled'`, automatically updates paid rows in `payments` to `'Refunded'`, and annotates `deliveries.notes`.
6. **Delivery Management -> Order Tracking & Payment Management:**  
   When an administrator updates delivery dispatch via `/admin/deliveries/<order_id>/update`, `sync_order_from_delivery()` automatically syncs `orders.status` (`Assigned` -> `Preparing`, `Picked Up` / `In Transit` -> `Out for Delivery`, `Delivered` -> `Delivered`) and marks Cash-on-Delivery payments as `'Paid'` upon delivery.

---

## 4. Shared Database Design (`database/schema.sql`)

All eight modules read from and write to **`database/food_ordering.db`** with `PRAGMA foreign_keys = ON`:

| Table | Owning Feature | Key Relationships |
| :--- | :--- | :--- |
| `users` | User Management | Referenced by `cart_items`, `orders`, `payments` |
| `restaurants` | Restaurant Management | Parent of `menu_items`, referenced by `orders` |
| `menu_items` | Menu Management | FK -> `restaurants(id)`, referenced by `cart_items`, `order_items` |
| `cart_items` | Shopping Cart | FK -> `users(id)`, `menu_items(id)` |
| `orders` | Order Management & Tracking | FK -> `users(id)`, `restaurants(id)` |
| `order_items` | Order Management | FK -> `orders(id)`, `menu_items(id)` |
| `payments` | Payment Management | 1-to-1 FK -> `orders(id)`, FK -> `users(id)` |
| `deliveries` | Delivery Management | 1-to-1 FK -> `orders(id)` |

---

## 5. Monolithic Trade-offs (Why Monolithic Fits This Scope)

- **Strengths:** Simple local execution (`python app.py`), zero inter-service network latency, unified ACID transactions across Cart/Order/Payment/Delivery, and straightforward debugging.
- **Limitations at Scale:** All 8 modules share one process and database; scaling only the Delivery or Menu module independently would eventually motivate modularizing or extracting high-load services later.
