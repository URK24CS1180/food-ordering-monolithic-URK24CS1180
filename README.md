# FoodDash — Online Food Ordering Application (Monolithic Flask Architecture)

- **Repository Name:** `food-ordering-monolithic-URK24CS1180`
- **Architecture:** Monolithic Web Application (Single Flask Process + Shared SQLite Database + Server-Rendered Jinja2 Templates)

---

## 1. Eight Implemented Application Features

1. **User Management:** Customer registration, login, logout, PBKDF2 password hashing, role-based access (`customer` / `admin`), and profile/address management.
2. **Restaurant Management:** Browse kitchens with ratings, cuisine filters, search, and delivery ETAs; admin can add restaurants, toggle Open/Closed status, and delete restaurants.
3. **Menu Management:** Categorized menus per restaurant with descriptions, veg/non-veg indicators, prices, and availability toggles; admin can add, toggle, and delete dishes.
4. **Shopping Cart:** Add food items, increment/decrement/remove quantities, enforce single-restaurant cart rules (with Switch & Add), and compute subtotal + 5% GST + ₹30 delivery fee.
5. **Order Management:** Checkout workflow generating unique order numbers (`ORD-XXXX`), itemized receipts (`order_items`), order history, and eligible order cancellation.
6. **Payment Management:** Simulated payment processing (`Card`, `UPI`, `Wallet`, `Cash on Delivery`) with outcome simulation (`Paid` / `Failed`), unique transaction IDs (`TXN-...`), retry payment flow, and automatic refunds on cancellation.
7. **Order Tracking:** Real-time 5-stage visual progress stepper (`Order Placed` → `Confirmed` → `Preparing` → `Out for Delivery` → `Delivered`), public order lookup (`/track`), and live JSON status API (`/api/orders/<order_number>/status`).
8. **Delivery Management:** Operations dispatch console to assign rider details (name, phone, vehicle, ETA) and update delivery status (`Unassigned` → `Assigned` → `Picked Up` → `In Transit` → `Delivered`), automatically synchronizing order tracking and COD payment status.

---

## 2. Project Structure

```text
food-ordering-monolithic-URK24CS1180/
├── README.md
├── app.py
├── requirements.txt
├── database/
│   ├── db.py
│   ├── schema.sql
│   └── food_ordering.db
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── restaurant_detail.html
│   ├── login.html
│   ├── register.html
│   ├── profile.html
│   ├── cart.html
│   ├── checkout.html
│   ├── orders.html
│   ├── order_detail.html
│   ├── track.html
│   └── admin.html
├── static/
│   ├── css/style.css
│   └── js/app.js
├── documentation/
│   └── architecture-explanation.md
├── diagrams/
│   └── monolithic-architecture.png
└── screenshots/
    ├── 01_home_restaurants.png
    ├── 02_restaurant_menu.png
    ├── 03_login_page.png
    ├── 04_shopping_cart.png
    ├── 05_checkout_payment.png
    ├── 06_order_tracking_details.png
    └── 07_admin_operations_console.png
```

---

## 3. Architecture Diagram & Documentation

- **Monolithic Architecture Diagram:** [`diagrams/monolithic-architecture.png`](diagrams/monolithic-architecture.png)
- **Architecture & Internal Communication Docs:** [`documentation/architecture-explanation.md`](documentation/architecture-explanation.md)

---

## 4. Setup & Local Execution

### Step 1: Create Virtual Environment & Install Dependencies
```bash
cd food-ordering-monolithic-URK24CS1180
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Step 2: Run the Monolithic Flask Application
```bash
python3 app.py
```
On first launch, `app.py` automatically creates `database/food_ordering.db` from `database/schema.sql` and seeds initial restaurants, menu items, users, and sample orders.

Open your browser at: **http://127.0.0.1:5050**

---

## 5. Demo Accounts (Pre-Seeded)

| Role | Username | Password | Capabilities |
| :--- | :--- | :--- | :--- |
| **Customer** | `joel` | `student123` | Browse, cart, checkout, simulated payment, track orders, profile |
| **Administrator** | `admin` | `admin123` | Manage restaurants, menu items, orders, payments, and delivery dispatch |

---

## 6. Pushing to GitHub (`food-ordering-monolithic-URK24CS1180`)

1. Create a public GitHub repository named **`food-ordering-monolithic-URK24CS1180`** at `https://github.com/new`.
2. Push from inside the `food-ordering-monolithic-URK24CS1180` folder:
```bash
git remote add origin https://github.com/URK24CS1180/food-ordering-monolithic-URK24CS1180.git
git branch -M main
git push -u origin main
```
