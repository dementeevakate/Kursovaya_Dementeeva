import os
import sqlite3
import secrets
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)

from logic import ItemInput, calculate_week, money_to_text, parse_money_to_cents

load_dotenv()
MOSCOW = ZoneInfo("Europe/Moscow")
WEEK_COUNT = 8

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    current_week INTEGER NOT NULL DEFAULT 1 CHECK(current_week BETWEEN 1 AND 9),
    cash_cents INTEGER NOT NULL CHECK(cash_cents >= 0),
    initial_cash_cents INTEGER NOT NULL CHECK(initial_cash_cents >= 0),
    fixed_expenses_cents INTEGER NOT NULL CHECK(fixed_expenses_cents >= 0),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','finished')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    cost_cents INTEGER NOT NULL CHECK(cost_cents >= 0),
    base_price_cents INTEGER NOT NULL CHECK(base_price_cents > 0),
    base_demand INTEGER NOT NULL CHECK(base_demand >= 0),
    stock INTEGER NOT NULL CHECK(stock >= 0),
    sort_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE(game_id, name)
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    week_no INTEGER NOT NULL CHECK(week_no BETWEEN 1 AND 8),
    product_id INTEGER NOT NULL REFERENCES products(id),
    purchase_qty INTEGER NOT NULL CHECK(purchase_qty >= 0),
    price_cents INTEGER NOT NULL CHECK(price_cents > 0),
    marketing_cents INTEGER NOT NULL CHECK(marketing_cents >= 0),
    UNIQUE(game_id, week_no, product_id)
);
CREATE TABLE IF NOT EXISTS weekly_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    week_no INTEGER NOT NULL,
    product_id INTEGER NOT NULL REFERENCES products(id),
    decision_id INTEGER NOT NULL REFERENCES decisions(id),
    demand INTEGER NOT NULL,
    sales INTEGER NOT NULL,
    lost_demand INTEGER NOT NULL,
    revenue_cents INTEGER NOT NULL,
    product_profit_cents INTEGER NOT NULL,
    ending_stock INTEGER NOT NULL,
    UNIQUE(game_id, week_no, product_id)
);
CREATE TABLE IF NOT EXISTS weekly_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    week_no INTEGER NOT NULL CHECK(week_no BETWEEN 1 AND 8),
    start_cash_cents INTEGER NOT NULL,
    purchase_total_cents INTEGER NOT NULL,
    marketing_total_cents INTEGER NOT NULL,
    fixed_expenses_cents INTEGER NOT NULL,
    revenue_total_cents INTEGER NOT NULL,
    profit_total_cents INTEGER NOT NULL,
    ending_cash_cents INTEGER NOT NULL,
    inventory_value_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(game_id, week_no)
);
"""

STARTER_PRODUCTS = [
    ("Термокружка", 5000, 10000, 10, 35),
    ("Настольная лампа", 8000, 15000, 7, 25),
    ("Блокнот", 3000, 7000, 12, 45),
]
SHORTAGE_PRODUCTS = [
    ("Термокружка", 5000, 10000, 10, 2),
    ("Настольная лампа", 8000, 15000, 7, 25),
    ("Блокнот", 3000, 7000, 12, 45),
]


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY", "local-only-change-this-secret"),
        DATABASE=os.getenv("DATABASE", str(Path(app.instance_path) / "simulator.db")),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    def get_db():
        if "db" not in g:
            db_path = app.config["DATABASE"]
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            g.db = sqlite3.connect(db_path, timeout=10, isolation_level=None)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
            g.db.execute("PRAGMA busy_timeout = 10000")
        return g.db

    @app.teardown_appcontext
    def close_db(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db():
        db = get_db()
        db.executescript(SCHEMA)

    def get_game(game_id):
        game = get_db().execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
        if game is None:
            abort(404)
        return game

    def get_inventory(game_id):
        return get_db().execute(
            "SELECT * FROM products WHERE game_id=? ORDER BY sort_order,id", (game_id,)
        ).fetchall()

    def create_game_record(name, initial_cash_cents, fixed_expenses_cents, scenario="starter"):
        db = get_db()
        products = SHORTAGE_PRODUCTS if scenario == "shortage" else STARTER_PRODUCTS
        now = datetime.now(MOSCOW).isoformat(timespec="seconds")
        cursor = db.execute(
            "INSERT INTO games(name,current_week,cash_cents,initial_cash_cents,fixed_expenses_cents,status,created_at) "
            "VALUES(?,1,?,?,?,'active',?)",
            (name, initial_cash_cents, initial_cash_cents, fixed_expenses_cents, now),
        )
        game_id = cursor.lastrowid
        db.executemany(
            "INSERT INTO products(game_id,name,cost_cents,base_price_cents,base_demand,stock,sort_order) "
            "VALUES(?,?,?,?,?,?,?)",
            [(game_id, *product, index) for index, product in enumerate(products)],
        )
        return game_id

    @app.before_request
    def ensure_csrf():
        session.setdefault("csrf_token", secrets.token_urlsafe(32))
        if request.method == "POST":
            submitted = request.form.get("csrf_token", "")
            if not submitted or not secrets.compare_digest(submitted, session["csrf_token"]):
                abort(400, description="Проверка безопасности формы не пройдена. Обновите страницу.")

    @app.context_processor
    def template_globals():
        return {"csrf_token": session.get("csrf_token", ""), "week_count": WEEK_COUNT}

    @app.template_filter("money")
    def money_filter(cents):
        return money_to_text(cents or 0)

    @app.template_filter("rubles_input")
    def rubles_input_filter(cents):
        cents = int(cents or 0)
        return f"{cents // 100}.{cents % 100:02d}"

    @app.template_filter("moscow_time")
    def moscow_time(value):
        if not value:
            return "—"
        try:
            return datetime.fromisoformat(value).astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M")
        except (ValueError, TypeError):
            return value

    @app.route("/")
    def index():
        db = get_db()
        games = db.execute("""
            SELECT g.*,
              (SELECT COUNT(*) FROM weekly_reports wr WHERE wr.game_id=g.id) AS completed_weeks,
              COALESCE((SELECT SUM(revenue_total_cents) FROM weekly_reports wr WHERE wr.game_id=g.id),0) AS revenue_cents,
              COALESCE((SELECT SUM(profit_total_cents) FROM weekly_reports wr WHERE wr.game_id=g.id),0) AS profit_cents,
              COALESCE((SELECT SUM(stock*cost_cents) FROM products p WHERE p.game_id=g.id),0) AS inventory_value_cents
            FROM games g ORDER BY g.id DESC
        """).fetchall()
        return render_template("index.html", games=games)

    @app.route("/rules")
    def rules():
        return render_template("rules.html")

    @app.route("/games/new", methods=["GET", "POST"])
    def new_game():
        errors = {}
        values = {"name": "Мой магазин", "scenario": "starter", "money": "100000,00", "fixed": "500,00"}
        if request.method == "POST":
            values = {key: request.form.get(key, "") for key in values}
            name = values["name"].strip()
            if not name:
                errors["name"] = "Введите название игры"
            elif len(name) > 60:
                errors["name"] = "Название должно быть не длиннее 60 символов"
            try:
                initial_cash = parse_money_to_cents(values["money"], "Стартовые деньги")
                if initial_cash <= 0:
                    errors["money"] = "Стартовый капитал должен быть больше нуля"
            except ValueError as exc:
                errors["money"] = str(exc)
                initial_cash = 0
            try:
                fixed = parse_money_to_cents(values["fixed"], "Общие расходы")
            except ValueError as exc:
                errors["fixed"] = str(exc)
                fixed = 0
            scenario = values["scenario"] if values["scenario"] in ("starter", "shortage") else "starter"
            if not errors:
                game_id = create_game_record(name, initial_cash, fixed, scenario)
                get_db().commit()
                flash("Новая игра создана. Можно принимать решения на первой неделе.", "success")
                return redirect(url_for("game", game_id=game_id))
        return render_template("new_game.html", errors=errors, values=values)

    @app.route("/game/<int:game_id>")
    def game(game_id):
        game_row = get_game(game_id)
        if game_row["status"] == "finished":
            return redirect(url_for("summary", game_id=game_id))
        products = get_inventory(game_id)
        db = get_db()
        totals = db.execute("""
            SELECT COALESCE(SUM(revenue_total_cents),0) revenue,
                   COALESCE(SUM(profit_total_cents),0) profit,
                   COUNT(*) completed
            FROM weekly_reports WHERE game_id=?
        """, (game_id,)).fetchone()
        inventory_value = sum(p["stock"] * p["cost_cents"] for p in products)
        reports = db.execute("SELECT * FROM weekly_reports WHERE game_id=? ORDER BY week_no DESC", (game_id,)).fetchall()
        return render_template("game.html", game=game_row, products=products, totals=totals,
                               inventory_value=inventory_value, reports=reports,
                               errors={}, values={})

    @app.route("/game/<int:game_id>/play", methods=["POST"])
    def play_week(game_id):
        db = get_db()
        game_row = get_game(game_id)
        if game_row["status"] != "active" or game_row["current_week"] > WEEK_COUNT:
            flash("Эта игра уже завершена", "error")
            return redirect(url_for("summary", game_id=game_id))
        products = get_inventory(game_id)
        errors = {}
        values = dict(request.form)
        try:
            submitted_week = int(request.form.get("week_no", "0"))
        except ValueError:
            submitted_week = 0
        if submitted_week != game_row["current_week"]:
            errors["global"] = "Неделя уже изменилась. Обновите страницу и проверьте состояние игры."

        inputs = []
        for product in products:
            pid = product["id"]
            try:
                qty_raw = request.form.get(f"purchase_{pid}", "0").strip()
                if not qty_raw or not qty_raw.isdigit():
                    raise ValueError("Укажите целое число не меньше нуля")
                qty = int(qty_raw)
                if qty < 0:
                    raise ValueError("Количество не может быть отрицательным")
            except ValueError as exc:
                errors[f"purchase_{pid}"] = str(exc)
                qty = 0
            try:
                price = parse_money_to_cents(request.form.get(f"price_{pid}", ""), "Цена")
                if price <= 0:
                    raise ValueError("Цена должна быть больше нуля")
            except ValueError as exc:
                errors[f"price_{pid}"] = str(exc)
                price = product["base_price_cents"]
            try:
                marketing = parse_money_to_cents(request.form.get(f"marketing_{pid}", "0"), "Маркетинг")
            except ValueError as exc:
                errors[f"marketing_{pid}"] = str(exc)
                marketing = 0
            inputs.append(ItemInput(pid, product["name"], product["cost_cents"],
                                    product["base_price_cents"], product["base_demand"],
                                    product["stock"], qty, price, marketing))

        result = None
        if not errors:
            try:
                result = calculate_week(game_row["cash_cents"], game_row["fixed_expenses_cents"], inputs)
            except ValueError as exc:
                errors["global"] = str(exc)
        if errors:
            totals = db.execute("""
                SELECT COALESCE(SUM(revenue_total_cents),0) revenue,
                       COALESCE(SUM(profit_total_cents),0) profit, COUNT(*) completed
                FROM weekly_reports WHERE game_id=?
            """, (game_id,)).fetchone()
            inventory_value = sum(p["stock"] * p["cost_cents"] for p in products)
            reports = db.execute("SELECT * FROM weekly_reports WHERE game_id=? ORDER BY week_no DESC", (game_id,)).fetchall()
            return render_template("game.html", game=game_row, products=products, totals=totals,
                                   inventory_value=inventory_value, reports=reports,
                                   errors=errors, values=values), 400

        try:
            db.execute("BEGIN IMMEDIATE")
            # Повторный запрос с тем же номером недели не сможет создать второй отчёт.
            current = db.execute("SELECT current_week,status,cash_cents FROM games WHERE id=?", (game_id,)).fetchone()
            if current["status"] != "active" or current["current_week"] != submitted_week:
                raise ValueError("Этот ход уже проведён или игра изменилась. Обновите страницу.")
            if db.execute("SELECT 1 FROM weekly_reports WHERE game_id=? AND week_no=?", (game_id, submitted_week)).fetchone():
                raise ValueError("Отчёт за эту неделю уже существует. Повторный ход запрещён.")
            now = datetime.now(MOSCOW).isoformat(timespec="seconds")
            for row, item in zip(result["items"], inputs):
                cursor = db.execute("""
                    INSERT INTO decisions(game_id,week_no,product_id,purchase_qty,price_cents,marketing_cents)
                    VALUES(?,?,?,?,?,?)
                """, (game_id, submitted_week, item.product_id, item.purchase_qty,
                      item.price_cents, item.marketing_cents))
                db.execute("""
                    INSERT INTO weekly_results(game_id,week_no,product_id,decision_id,demand,sales,lost_demand,
                        revenue_cents,product_profit_cents,ending_stock)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                """, (game_id, submitted_week, item.product_id, cursor.lastrowid, row["demand"],
                      row["sales"], row["lost_demand"], row["revenue_cents"],
                      row["product_profit_cents"], row["ending_stock"]))
                db.execute("UPDATE products SET stock=? WHERE id=? AND game_id=?",
                           (row["ending_stock"], item.product_id, game_id))
            db.execute("""
                INSERT INTO weekly_reports(game_id,week_no,start_cash_cents,purchase_total_cents,
                    marketing_total_cents,fixed_expenses_cents,revenue_total_cents,profit_total_cents,
                    ending_cash_cents,inventory_value_cents,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
            """, (game_id, submitted_week, game_row["cash_cents"], result["purchase_total_cents"],
                  result["marketing_total_cents"], result["fixed_expenses_cents"],
                  result["revenue_total_cents"], result["profit_total_cents"],
                  result["ending_cash_cents"], result["inventory_value_cents"], now))
            next_week = submitted_week + 1
            status = "finished" if next_week > WEEK_COUNT else "active"
            db.execute("UPDATE games SET cash_cents=?,current_week=?,status=? WHERE id=?",
                       (result["ending_cash_cents"], next_week, status, game_id))
            db.commit()
        except (sqlite3.Error, ValueError) as exc:
            db.rollback()
            flash(str(exc), "error")
            return redirect(url_for("game", game_id=game_id))
        return redirect(url_for("weekly_report", game_id=game_id, week_no=submitted_week))

    @app.route("/game/<int:game_id>/report/<int:week_no>")
    def weekly_report(game_id, week_no):
        game_row = get_game(game_id)
        db = get_db()
        report = db.execute("SELECT * FROM weekly_reports WHERE game_id=? AND week_no=?", (game_id, week_no)).fetchone()
        if report is None:
            abort(404)
        rows = db.execute("""
            SELECT p.name,p.cost_cents,p.base_price_cents,p.base_demand,
                   d.purchase_qty,d.price_cents,d.marketing_cents,
                   r.demand,r.sales,r.lost_demand,r.revenue_cents,r.product_profit_cents,r.ending_stock
            FROM weekly_results r JOIN products p ON p.id=r.product_id
            JOIN decisions d ON d.id=r.decision_id
            WHERE r.game_id=? AND r.week_no=? ORDER BY p.sort_order,p.id
        """, (game_id, week_no)).fetchall()
        return render_template("report.html", game=game_row, report=report, rows=rows)

    @app.route("/game/<int:game_id>/summary")
    def summary(game_id):
        game_row = get_game(game_id)
        db = get_db()
        reports = db.execute("SELECT * FROM weekly_reports WHERE game_id=? ORDER BY week_no", (game_id,)).fetchall()
        products = get_inventory(game_id)
        total_revenue = sum(r["revenue_total_cents"] for r in reports)
        total_profit = sum(r["profit_total_cents"] for r in reports)
        inventory_value = sum(p["stock"] * p["cost_cents"] for p in products)
        return render_template("summary.html", game=game_row, reports=reports, products=products,
                               total_revenue=total_revenue, total_profit=total_profit,
                               inventory_value=inventory_value)

    @app.cli.command("init-db")
    def init_db_command():
        init_db()
        print("База симулятора создана.")

    @app.cli.command("seed-demo")
    def seed_demo_command():
        seed_demo_data()
        print("Демонстрационные игры проверены/созданы.")

    def seed_demo_data():
        db = get_db()
        init_db()
        presets = [
            ("Демо · Стартовый сценарий", 10_000_000, 50_000, "starter"),
            ("Демо · Дефицит товара", 1_000_000, 0, "shortage"),
        ]
        for name, cash, fixed, scenario in presets:
            exists = db.execute("SELECT id FROM games WHERE name=?", (name,)).fetchone()
            if not exists:
                create_game_record(name, cash, fixed, scenario)
        db.commit()

    app.seed_demo_data = seed_demo_data
    app.init_db = init_db
    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
