from flask import Flask, render_template, request, redirect, session, flash, url_for
import os
import re
import requests
import mysql.connector
import razorpay
from decimal import Decimal

# ---------------- Flask Setup ----------------
app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "supersecretkey")  # change in production

# ---------------- Razorpay Setup ----------------
RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "rzp_test_R6sazOYZ3r6p66")
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "5X1TEAf9fsFEoxR2HkFIlz3z")
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# ---------------- DB connection ----------------
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", "admin@7259"),  # change in production
        database=os.getenv("DB_NAME", "mydb"),
        port=int(os.getenv("DB_PORT", "3306")),
    )

# ---------- Create tables if not exist ----------
def init_db():
    conn = get_db_connection()
    cur = conn.cursor()

    # users table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            email VARCHAR(100) UNIQUE NOT NULL,
            password VARCHAR(100) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
    """)

    # customers table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100),
            phone VARCHAR(15),
            hotel_name VARCHAR(100),
            email VARCHAR(100),
            address TEXT,
            id_number VARCHAR(50),
            city VARCHAR(50),
            latitude DECIMAL(10,8),
            longitude DECIMAL(11,8),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
    """)

    # payments table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id INT AUTO_INCREMENT PRIMARY KEY,
            user_id INT,
            amount DECIMAL(10,2),           -- store in INR (rupees)
            order_id VARCHAR(100),
            payment_id VARCHAR(100),
            status VARCHAR(20),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        ) ENGINE=InnoDB
    """)

    conn.commit()
    cur.close()
    conn.close()

# ---------- Helpers ----------
def is_valid_email(email: str) -> bool:
    return "@" in email and "." in email

def validate_aadhaar_or_pan(id_number: str):
    """
    Returns (ok, error_message).
    Aadhaar = 12 digits, PAN = 5 letters + 4 digits + 1 letter.
    """
    id_number = id_number.strip()
    if not id_number:
        return False, "ID number is required."

    if id_number.isdigit():
        if len(id_number) != 12:
            return False, "Aadhaar number must be exactly 12 digits."
        return True, ""
    # PAN format
    pan_pattern = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
    if not pan_pattern.match(id_number.upper()):
        return False, "PAN must be 10 characters (e.g., ABCDE1234F)."
    return True, ""

# ---------- Location Helper ----------
def get_coordinates(city_name: str):
    url = "https://nominatim.openstreetmap.org/search"
    params = {"q": city_name, "format": "json", "limit": 1, "addressdetails": 0}
    # Nominatim requires a descriptive User-Agent and ideally an email param
    headers = {"User-Agent": "hotel-app/1.0 (contact: youremail@example.com)"}
    response = requests.get(url, params=params, headers=headers, timeout=10)
    response.raise_for_status()
    data = response.json()
    if data:
        return float(data[0]["lat"]), float(data[0]["lon"])
    return None, None

# ---------- Routes ----------
@app.route("/")
def index():
    return redirect(url_for("login"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()
        confirm = request.form.get("confirm", "").strip()

        if not name or not email or not password or not confirm:
            flash("All fields are required", "error")
            return redirect(url_for("register"))

        if password != confirm:
            flash("Passwords do not match", "error")
            return redirect(url_for("register"))

        if not is_valid_email(email):
            flash("Invalid email address", "error")
            return redirect(url_for("register"))

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users (name, email, password) VALUES (%s, %s, %s)",
                (name, email, password),
            )
            conn.commit()
            cur.close()
            conn.close()
            flash("Registration successful! Please login.", "success")
            return redirect(url_for("login"))
        except mysql.connector.Error as err:
            flash(f"Database error: {err}", "error")
            return redirect(url_for("register"))

    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()

        if not email or not password:
            flash("Please enter email and password", "error")
            return redirect(url_for("login"))

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                "SELECT id, name FROM users WHERE email=%s AND password=%s",
                (email, password),
            )
            user = cur.fetchone()
            cur.close()
            conn.close()

            if user:
                session["user_id"] = user[0]
                session["user_name"] = user[1]
                return redirect(url_for("home"))
            else:
                flash("Invalid email or password", "error")
                return redirect(url_for("login"))
        except mysql.connector.Error as err:
            flash(f"Database error: {err}", "error")
            return redirect(url_for("login"))

    return render_template("login.html")

@app.route("/forgot", methods=["GET", "POST"])
def forgot():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        new_password = request.form.get("password", "").strip()

        if not email or not new_password:
            flash("Please fill all fields", "error")
            return redirect(url_for("forgot"))

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("UPDATE users SET password=%s WHERE email=%s", (new_password, email))
            conn.commit()
            updated = cur.rowcount
            cur.close()
            conn.close()
            if updated > 0:
                flash("Password updated successfully! Please login.", "success")
                return redirect(url_for("login"))
            else:
                flash("Email not found", "error")
                return redirect(url_for("forgot"))
        except mysql.connector.Error as err:
            flash(f"Database error: {err}", "error")
            return redirect(url_for("forgot"))

    return render_template("forgot.html")

@app.route("/home")
def home():
    if "user_id" not in session:
        return redirect(url_for("login"))
    return render_template("home.html", name=session.get("user_name", "User"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ---- Hotel / Customer Details Form ----
@app.route("/customer/new", methods=["GET", "POST"])
def customer_new():
    if "user_id" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        name = request.form.get("customer_name", "").strip()
        phone = request.form.get("phone", "").strip()
        hotel = request.form.get("hotel_name", "").strip()
        email = request.form.get("email", "").strip()
        address = request.form.get("address", "").strip()
        id_number = request.form.get("id_number", "").strip()
        city = request.form.get("city", "").strip()

        # Basic validations
        if not all([name, phone, hotel, email, address, id_number, city]):
            flash("All fields are required!", "error")
            return redirect(url_for("customer_new"))
        if len(phone) != 10 or not phone.isdigit():
            flash("Phone number must be 10 digits!", "error")
            return redirect(url_for("customer_new"))
        if not is_valid_email(email):
            flash("Invalid email address!", "error")
            return redirect(url_for("customer_new"))

        ok, msg = validate_aadhaar_or_pan(id_number)
        if not ok:
            flash(msg, "error")
            return redirect(url_for("customer_new"))

        try:
            lat, lon = get_coordinates(city)
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO customers
                (name, phone, hotel_name, email, address, id_number, city, latitude, longitude)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (name, phone, hotel, email, address, id_number, city, lat, lon),
            )
            conn.commit()
            cur.close()
            conn.close()

            flash("Customer details saved successfully! Proceed to payment.", "success")
            return redirect(url_for("pay"))
        except mysql.connector.Error as err:
            flash(f"Database error: {err}", "error")
            return redirect(url_for("customer_new"))

    return render_template("customer_form.html")

# ---------- Payment Routes ----------
@app.route("/pay", methods=["GET", "POST"])
def pay():
    if "user_id" not in session:
        return redirect(url_for("login"))

    # Example: fixed amount (₹500)
    amount_rupees = Decimal("500.00")
    amount_paise = int(amount_rupees * 100)  # Razorpay needs paise

    # Create Razorpay order
    order = razorpay_client.order.create(dict(
        amount=amount_paise,
        currency="INR",
        payment_capture="1"
    ))

    # Save a pending record (optional but helpful)
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO payments (user_id, amount, order_id, status)
               VALUES (%s, %s, %s, %s)""",
            (session["user_id"], amount_rupees, order.get("id"), "CREATED"),
        )
        conn.commit()
        cur.close()
        conn.close()
    except Exception as e:
        print("DB error creating payment row:", e)

    return render_template(
        "pay.html",
        order=order,
        razorpay_key=RAZORPAY_KEY_ID,
        amount_paise=amount_paise,
        amount_rupees=str(amount_rupees),
    )

@app.route("/payment/success", methods=["POST"])
def payment_success():
    """
    Razorpay will post razorpay_payment_id, razorpay_order_id, razorpay_signature.
    We MUST verify signature to ensure payment authenticity.
    """
    if "user_id" not in session:
        flash("Login required", "error")
        return redirect(url_for("login"))

    payment_id = request.form.get("razorpay_payment_id")
    order_id = request.form.get("razorpay_order_id")
    signature = request.form.get("razorpay_signature")

    if not (payment_id and order_id and signature):
        flash("Missing payment details.", "error")
        return redirect(url_for("home"))

    try:
        # Verify signature
        params_dict = {
            "razorpay_order_id": order_id,
            "razorpay_payment_id": payment_id,
            "razorpay_signature": signature,
        }
        razorpay_client.utility.verify_payment_signature(params_dict)

        # Update DB
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """UPDATE payments SET payment_id=%s, status=%s
               WHERE order_id=%s AND user_id=%s""",
            (payment_id, "SUCCESS", order_id, session["user_id"]),
        )
        conn.commit()
        cur.close()
        conn.close()

        flash("Payment Successful!", "success")
        return redirect(url_for("home"))
    except razorpay.errors.SignatureVerificationError:
        # Mark failed
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            """UPDATE payments SET payment_id=%s, status=%s
               WHERE order_id=%s AND user_id=%s""",
            (payment_id, "FAILED", order_id, session["user_id"]),
        )
        conn.commit()
        cur.close()
        conn.close()

        flash("Payment verification failed.", "error")
        return redirect(url_for("home"))
    except Exception as e:
        print("Payment handling error:", e)
        flash("Something went wrong while processing payment.", "error")
        return redirect(url_for("home"))

# ------ Hotel Search + Map ------
@app.route("/search", methods=["GET", "POST"])
def search():
    if "user_id" not in session:
        return redirect(url_for("login"))

    results = []
    keyword = ""
    if request.method == "POST":
        keyword = request.form.get("keyword", "").strip()

        conn = get_db_connection()
        cur = conn.cursor(dictionary=True)
        query = """
            SELECT name, phone, hotel_name, email, address, city, latitude, longitude
            FROM customers
            WHERE hotel_name LIKE %s OR city LIKE %s
        """
        cur.execute(query, (f"%{keyword}%", f"%{keyword}%"))
        results = cur.fetchall()
        cur.close()
        conn.close()

    return render_template("search.html", results=results, keyword=keyword)

# ---------- Run ----------
if __name__ == "__main__":
    init_db()  # ensure tables exist
    app.run(debug=True)
