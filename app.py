import os, sqlite3
from datetime import date
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")
DB = os.path.join(os.path.dirname(__file__), "capturemoments.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, password TEXT, is_admin INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS photographers(id INTEGER PRIMARY KEY, name TEXT, specialty TEXT, city TEXT, price INTEGER, bio TEXT);
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, user_id INTEGER, photographer_id INTEGER, event_type TEXT,
  event_date TEXT, notes TEXT, status TEXT DEFAULT 'Pending', created TEXT DEFAULT CURRENT_TIMESTAMP);
"""
SEED = [
    ("Aarav Mehta", "Wedding", "Hyderabad", 45000, "Candid, story-driven wedding coverage with a small, quiet crew."),
    ("Nisha Rao", "Portrait", "Bengaluru", 8000, "Natural-light portraits and personal branding sessions."),
    ("Kabir Singh", "Events", "Mumbai", 15000, "Corporate events, concerts and launches, delivered within 48 hours."),
    ("Meera Iyer", "Newborn & Family", "Chennai", 12000, "Gentle, patient sessions at home or in studio."),
    ("Rohan Das", "Travel", "Delhi", 20000, "Destination shoots and editorial travel stories."),
    ("Ishita Verma", "Fashion", "Pune", 25000, "Lookbooks and campaigns for independent labels."),
]
EVENT_TYPES = ["Wedding", "Portrait", "Event", "Family", "Travel", "Fashion", "Other"]

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()

def init_db():
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    if not con.execute("SELECT 1 FROM photographers").fetchone():
        con.executemany("INSERT INTO photographers(name,specialty,city,price,bio) VALUES(?,?,?,?,?)", SEED)
    if not con.execute("SELECT 1 FROM users WHERE is_admin=1").fetchone():
        con.execute("INSERT INTO users(name,email,password,is_admin) VALUES(?,?,?,1)",
                    ("Admin", "admin@capturemoments.com", generate_password_hash("admin123")))
    con.commit(); con.close()

@app.before_request
def load_user():
    g.user = None
    if "uid" in session:
        g.user = db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if not g.user:
            flash("Log in to continue.", "error")
            return redirect(url_for("login", next=request.path))
        return f(*a, **k)
    return w

def admin_required(f):
    @wraps(f)
    @login_required
    def w(*a, **k):
        if not g.user["is_admin"]:
            flash("Admins only.", "error")
            return redirect(url_for("home"))
        return f(*a, **k)
    return w

@app.route("/")
def home():
    feat = db().execute("SELECT * FROM photographers LIMIT 3").fetchall()
    return render_template("home.html", featured=feat)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name, email = request.form["name"].strip(), request.form["email"].strip().lower()
        pw = request.form["password"]
        if not name or "@" not in email:
            flash("Enter your name and a valid email address.", "error")
        elif len(pw) < 6:
            flash("Use a password with at least 6 characters.", "error")
        elif pw != request.form["confirm"]:
            flash("The passwords don't match.", "error")
        else:
            try:
                db().execute("INSERT INTO users(name,email,password) VALUES(?,?,?)",
                             (name, email, generate_password_hash(pw)))
                db().commit()
                flash("Account created. Log in to book a photographer.", "ok")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("That email is already registered. Try logging in.", "error")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db().execute("SELECT * FROM users WHERE email=?", (request.form["email"].strip().lower(),)).fetchone()
        if u and check_password_hash(u["password"], request.form["password"]):
            session["uid"] = u["id"]
            nxt = request.args.get("next", "")
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = url_for("admin") if u["is_admin"] else url_for("photographers")
            return redirect(nxt)
        flash("Email or password is incorrect.", "error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/photographers")
def photographers():
    sp = request.args.get("specialty", "")
    q = "SELECT * FROM photographers" + (" WHERE specialty=?" if sp else "") + " ORDER BY name"
    rows = db().execute(q, (sp,) if sp else ()).fetchall()
    specs = [r[0] for r in db().execute("SELECT DISTINCT specialty FROM photographers ORDER BY 1")]
    return render_template("photographers.html", photographers=rows, specs=specs, current=sp)

@app.route("/book", methods=["GET", "POST"])
@app.route("/book/<int:pid>", methods=["GET", "POST"])
@login_required
def book(pid=None):
    plist = db().execute("SELECT * FROM photographers ORDER BY name").fetchall()
    if request.method == "POST":
        pid = request.form.get("photographer_id", type=int)
        d = request.form.get("event_date", "")
        if not pid or not d:
            flash("Choose a photographer and a date.", "error")
        elif d < date.today().isoformat():
            flash("Pick a date that hasn't passed.", "error")
        else:
            db().execute("INSERT INTO bookings(user_id,photographer_id,event_type,event_date,notes) VALUES(?,?,?,?,?)",
                         (g.user["id"], pid, request.form["event_type"], d, request.form.get("notes", "").strip()))
            db().commit()
            flash("Request sent. The photographer will confirm your booking.", "ok")
            return redirect(url_for("book"))
    mine = db().execute("""SELECT b.*, p.name AS pname FROM bookings b JOIN photographers p ON p.id=b.photographer_id
                           WHERE b.user_id=? ORDER BY b.event_date""", (g.user["id"],)).fetchall()
    return render_template("book.html", plist=plist, selected=pid, types=EVENT_TYPES,
                           mine=mine, today=date.today().isoformat())

@app.route("/admin")
@admin_required
def admin():
    c = db()
    stats = {
        "users": c.execute("SELECT COUNT(*) FROM users WHERE is_admin=0").fetchone()[0],
        "photographers": c.execute("SELECT COUNT(*) FROM photographers").fetchone()[0],
        "bookings": c.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],
        "pending": c.execute("SELECT COUNT(*) FROM bookings WHERE status='Pending'").fetchone()[0],
    }
    bookings = c.execute("""SELECT b.*, u.name AS uname, p.name AS pname FROM bookings b
        JOIN users u ON u.id=b.user_id JOIN photographers p ON p.id=b.photographer_id ORDER BY b.created DESC""").fetchall()
    return render_template("admin.html", stats=stats, bookings=bookings,
                           photographers=c.execute("SELECT * FROM photographers ORDER BY name").fetchall(),
                           users=c.execute("SELECT * FROM users WHERE is_admin=0 ORDER BY id DESC").fetchall())

@app.post("/admin/booking/<int:bid>")
@admin_required
def booking_status(bid):
    s = request.form["status"]
    if s in ("Pending", "Confirmed", "Completed", "Cancelled"):
        db().execute("UPDATE bookings SET status=? WHERE id=?", (s, bid)); db().commit()
    return redirect(url_for("admin"))

@app.post("/admin/photographer/add")
@admin_required
def add_photographer():
    f = request.form
    db().execute("INSERT INTO photographers(name,specialty,city,price,bio) VALUES(?,?,?,?,?)",
                 (f["name"].strip(), f["specialty"].strip(), f["city"].strip(), f.get("price", 0, type=int), f["bio"].strip()))
    db().commit(); flash("Photographer added.", "ok")
    return redirect(url_for("admin"))

@app.post("/admin/photographer/<int:pid>/delete")
@admin_required
def delete_photographer(pid):
    db().execute("DELETE FROM bookings WHERE photographer_id=?", (pid,))
    db().execute("DELETE FROM photographers WHERE id=?", (pid,)); db().commit()
    flash("Photographer removed.", "ok")
    return redirect(url_for("admin"))

init_db()
if __name__ == "__main__":
    app.run(debug=True)
