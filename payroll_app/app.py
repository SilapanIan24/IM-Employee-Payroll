from datetime import datetime
from functools import wraps
import os
import pymysql
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash
)
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-dev-key")

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "Employee Payroll and Attendance",
    "cursorclass": pymysql.cursors.DictCursor,
}


def get_db():
    return pymysql.connect(**DB_CONFIG)


def login_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in first.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapped


def admin_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            flash("Admin access required.", "danger")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return wrapped


@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or not password:
            flash("Username and password required.", "danger")
            return render_template("login.html")

        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, username, full_name, role, password_hash, is_active "
                    "FROM users WHERE username = %s",
                    (username,),
                )
                user = cur.fetchone()
        finally:
            conn.close()

        if user and user["is_active"] == 1 and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]
            return redirect(url_for("dashboard"))

        flash("Invalid username or password.", "danger")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "info")
    return redirect(url_for("landing"))


@app.route("/dashboard")
@login_required
def dashboard():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT
                    COUNT(*) AS total_employees,
                    SUM(CASE WHEN employment_status = 'Active' THEN 1 ELSE 0 END) AS active_employees,
                    SUM(CASE WHEN employment_status = 'On Leave' THEN 1 ELSE 0 END) AS on_leave_employees
                FROM employees
            """)
            emp_kpi = cur.fetchone()

            cur.execute("SELECT COUNT(*) AS total_departments FROM departments")
            dept_kpi = cur.fetchone()

            cur.execute("""
                SELECT
                    COALESCE(SUM(basic_pay + overtime_pay + allowances - deductions), 0) AS total_net,
                    COALESCE(SUM(basic_pay + overtime_pay + allowances), 0) AS total_gross,
                    COALESCE(SUM(deductions), 0) AS total_deductions,
                    COUNT(*) AS total_records
                FROM payroll_records
            """)
            pay_kpi = cur.fetchone()

            cur.execute("""
                SELECT
                    SUM(CASE WHEN attendance_status = 'Present' THEN 1 ELSE 0 END) AS present_cnt,
                    SUM(CASE WHEN attendance_status = 'Absent' THEN 1 ELSE 0 END) AS absent_cnt,
                    SUM(CASE WHEN attendance_status = 'Leave' THEN 1 ELSE 0 END) AS leave_cnt,
                    COALESCE(SUM(overtime_hours), 0) AS ot_hours
                FROM attendance
            """)
            att_kpi = cur.fetchone()

            # Bar chart: Payroll cost by department
            cur.execute("""
                SELECT d.department_name AS label,
                       COALESCE(SUM(pr.basic_pay + pr.overtime_pay + pr.allowances - pr.deductions), 0) AS total
                FROM departments d
                LEFT JOIN employees e ON e.department_id = d.department_id
                LEFT JOIN payroll_records pr ON pr.employee_id = e.employee_id
                GROUP BY d.department_id, d.department_name
                ORDER BY total DESC
            """)
            dept_chart = cur.fetchall()

            # Histogram: Net pay distribution (2k buckets fit sample 18k-24k range)
            cur.execute("""
                SELECT
                    CONCAT(FLOOR(net_pay / 2000) * 2000, '-', FLOOR(net_pay / 2000) * 2000 + 1999) AS bucket,
                    COUNT(*) AS cnt
                FROM v_payroll_net
                GROUP BY FLOOR(net_pay / 2000)
                ORDER BY FLOOR(net_pay / 2000)
            """)
            net_hist = cur.fetchall()

            # Pie chart: Attendance status counts
            cur.execute("""
                SELECT attendance_status AS status, COUNT(*) AS cnt
                FROM attendance
                GROUP BY attendance_status
            """)
            att_chart = cur.fetchall()

            # Line chart: Payroll cost by pay period
            cur.execute("""
                SELECT pp.period_label AS label,
                       COALESCE(SUM(pr.basic_pay + pr.overtime_pay + pr.allowances - pr.deductions), 0) AS total
                FROM payroll_periods pp
                LEFT JOIN payroll_records pr ON pr.period_id = pp.period_id
                GROUP BY pp.period_id, pp.period_label, pp.period_start
                ORDER BY pp.period_start
            """)
            period_chart = cur.fetchall()
    finally:
        conn.close()

    return render_template(
        "dashboard.html",
        emp_kpi=emp_kpi,
        dept_kpi=dept_kpi,
        pay_kpi=pay_kpi,
        att_kpi=att_kpi,
        dept_chart=dept_chart,
        net_hist=net_hist,
        att_chart=att_chart,
        period_chart=period_chart,
    )


# --- DEPARTMENTS CRUD ---
@app.route("/departments")
@login_required
def departments():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM departments ORDER BY department_name")
            rows = cur.fetchall()
    finally:
        conn.close()
    return render_template("departments.html", departments=rows)


@app.route("/departments/add", methods=["POST"])
@login_required
@admin_required
def add_department():
    name = request.form.get("department_name", "").strip()
    if not name:
        flash("Department name required.", "danger")
        return redirect(url_for("departments"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO departments (department_name) VALUES (%s)", (name,))
        conn.commit()
        flash("Department added.", "success")
    except pymysql.IntegrityError:
        flash("Department already exists.", "danger")
    finally:
        conn.close()
    return redirect(url_for("departments"))


@app.route("/departments/update/<int:dept_id>", methods=["POST"])
@login_required
@admin_required
def update_department(dept_id):
    name = request.form.get("department_name", "").strip()
    if not name:
        flash("Department name required.", "danger")
        return redirect(url_for("departments"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE departments SET department_name = %s WHERE department_id = %s",
                (name, dept_id),
            )
        conn.commit()
        flash("Department updated.", "success")
    except pymysql.IntegrityError:
        flash("Duplicate department name.", "danger")
    finally:
        conn.close()
    return redirect(url_for("departments"))


@app.route("/departments/delete/<int:dept_id>", methods=["POST"])
@login_required
@admin_required
def delete_department(dept_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM departments WHERE department_id = %s", (dept_id,))
        conn.commit()
        flash("Department deleted.", "success")
    except pymysql.IntegrityError:
        flash("Cannot delete: employees still assigned.", "danger")
    finally:
        conn.close()
    return redirect(url_for("departments"))


# --- EMPLOYEES CRUD ---
@app.route("/employees")
@login_required
def employees():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT e.*, d.department_name
                FROM employees e
                JOIN departments d ON e.department_id = d.department_id
                ORDER BY e.employee_id DESC
            """)
            rows = cur.fetchall()
            cur.execute("SELECT * FROM departments ORDER BY department_name")
            depts = cur.fetchall()
    finally:
        conn.close()
    return render_template("employees.html", employees=rows, departments=depts)


@app.route("/employees/add", methods=["POST"])
@login_required
@admin_required
def add_employee():
    emp_no = request.form.get("employee_no", "").strip()
    name = request.form.get("employee_name", "").strip()
    dept_id = request.form.get("department_id", "").strip()
    pos = request.form.get("position_title", "").strip() or None
    status = request.form.get("employment_status", "Active")
    hired = request.form.get("date_hired", "").strip() or None

    if not all([emp_no, name, dept_id]):
        flash("Employee #, name, and department required.", "danger")
        return redirect(url_for("employees"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO employees
                (employee_no, employee_name, department_id, position_title, employment_status, date_hired)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (emp_no, name, dept_id, pos, status, hired))
        conn.commit()
        flash("Employee added.", "success")
    except pymysql.IntegrityError:
        flash("Duplicate employee number or invalid department.", "danger")
    finally:
        conn.close()
    return redirect(url_for("employees"))


@app.route("/employees/update/<int:emp_id>", methods=["POST"])
@login_required
@admin_required
def update_employee(emp_id):
    emp_no = request.form.get("employee_no", "").strip()
    name = request.form.get("employee_name", "").strip()
    dept_id = request.form.get("department_id", "").strip()
    pos = request.form.get("position_title", "").strip() or None
    status = request.form.get("employment_status", "Active")
    hired = request.form.get("date_hired", "").strip() or None

    if not all([emp_no, name, dept_id]):
        flash("Employee #, name, and department required.", "danger")
        return redirect(url_for("employees"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE employees
                SET employee_no = %s, employee_name = %s, department_id = %s,
                    position_title = %s, employment_status = %s, date_hired = %s
                WHERE employee_id = %s
            """, (emp_no, name, dept_id, pos, status, hired, emp_id))
        conn.commit()
        flash("Employee updated.", "success")
    except pymysql.IntegrityError:
        flash("Duplicate employee number or invalid department.", "danger")
    finally:
        conn.close()
    return redirect(url_for("employees"))


@app.route("/employees/delete/<int:emp_id>", methods=["POST"])
@login_required
@admin_required
def delete_employee(emp_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM employees WHERE employee_id = %s", (emp_id,))
        conn.commit()
        flash("Employee deleted.", "success")
    except pymysql.IntegrityError:
        flash("Cannot delete: linked payroll or attendance records exist.", "danger")
    finally:
        conn.close()
    return redirect(url_for("employees"))


# --- FILTER / SEARCH ---
@app.route("/search")
@login_required
def search():
    q = request.args.get("q", "").strip()
    dept_id = request.args.get("department_id", "").strip()
    status = request.args.get("employment_status", "").strip()
    period_id = request.args.get("period_id", "").strip()
    att_date = request.args.get("work_date", "").strip()

    sql = """
        SELECT e.employee_no, e.employee_name, d.department_name,
               e.employment_status, pp.period_label,
               (pr.basic_pay + pr.overtime_pay + pr.allowances - pr.deductions) AS net_pay,
               a.work_date, a.attendance_status
        FROM employees e
        JOIN departments d ON e.department_id = d.department_id
        LEFT JOIN payroll_records pr ON pr.employee_id = e.employee_id
        LEFT JOIN payroll_periods pp ON pp.period_id = pr.period_id
        LEFT JOIN attendance a ON a.employee_id = e.employee_id
        WHERE 1=1
    """
    params = []
    if q:
        sql += " AND (e.employee_no LIKE %s OR e.employee_name LIKE %s)"
        like_q = f"%{q}%"
        params.extend([like_q, like_q])
    if dept_id:
        sql += " AND e.department_id = %s"
        params.append(dept_id)
    if status:
        sql += " AND e.employment_status = %s"
        params.append(status)
    if period_id:
        sql += " AND pr.period_id = %s"
        params.append(period_id)
    if att_date:
        sql += " AND a.work_date = %s"
        params.append(att_date)

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            results = cur.fetchall()
            cur.execute("SELECT * FROM departments ORDER BY department_name")
            depts = cur.fetchall()
            cur.execute("SELECT * FROM payroll_periods ORDER BY period_start DESC")
            periods = cur.fetchall()
    finally:
        conn.close()

    return render_template("search.html", results=results, departments=depts, periods=periods)


# --- REPORTS ---
@app.route("/reports")
@login_required
def reports():
    report_type = request.args.get("report_type", "register")
    emp_no = request.args.get("employee_no", "").strip()
    start_date = request.args.get("start_date", "").strip()
    end_date = request.args.get("end_date", "").strip()

    conn = get_db()
    rows = []
    try:
        with conn.cursor() as cur:
            params = []
            if report_type in ("register", "payslip"):
                sql = """
                    SELECT e.employee_no, e.employee_name, d.department_name,
                           pp.period_label, pp.period_start, pp.period_end,
                           pr.basic_pay, pr.overtime_pay, pr.allowances,
                           (pr.basic_pay + pr.overtime_pay + pr.allowances) AS gross_pay,
                           pr.deductions,
                           (pr.basic_pay + pr.overtime_pay + pr.allowances - pr.deductions) AS net_pay
                    FROM payroll_records pr
                    JOIN employees e ON e.employee_id = pr.employee_id
                    JOIN departments d ON d.department_id = e.department_id
                    JOIN payroll_periods pp ON pp.period_id = pr.period_id
                    WHERE 1=1
                """
                if emp_no:
                    sql += " AND e.employee_no = %s"
                    params.append(emp_no)
                if start_date:
                    sql += " AND pp.period_start >= %s"
                    params.append(start_date)
                if end_date:
                    sql += " AND pp.period_end <= %s"
                    params.append(end_date)
                sql += " ORDER BY pp.period_start DESC, e.employee_no"
            else:
                sql = """
                    SELECT e.employee_no, e.employee_name, d.department_name,
                           a.work_date, a.hours_worked, a.overtime_hours, a.attendance_status
                    FROM attendance a
                    JOIN employees e ON e.employee_id = a.employee_id
                    JOIN departments d ON d.department_id = e.department_id
                    WHERE 1=1
                """
                if emp_no:
                    sql += " AND e.employee_no = %s"
                    params.append(emp_no)
                if start_date:
                    sql += " AND a.work_date >= %s"
                    params.append(start_date)
                if end_date:
                    sql += " AND a.work_date <= %s"
                    params.append(end_date)
                sql += " ORDER BY a.work_date DESC, e.employee_no"

            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
    finally:
        conn.close()

    return render_template(
        "reports.html",
        report_type=report_type,
        rows=rows,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )




# --- USERS CRUD (ADMIN ONLY) ---
@app.route("/users")
@login_required
@admin_required
def users():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username, full_name, role, is_active, created_at FROM users ORDER BY id")
            rows = cur.fetchall()
    finally:
        conn.close()
    return render_template("users.html", users=rows)


@app.route("/users/add", methods=["POST"])
@login_required
@admin_required
def add_user():
    username = request.form.get("username", "").strip()
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "staff")
    password = request.form.get("password", "")
    is_active = 1 if request.form.get("is_active") == "1" else 0

    if not all([username, full_name, password]):
        flash("Username, full name, and password required.", "danger")
        return redirect(url_for("users"))
    if role not in ("admin", "staff"):
        flash("Invalid role.", "danger")
        return redirect(url_for("users"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, password_hash, full_name, role, is_active) VALUES (%s, %s, %s, %s, %s)",
                (username, generate_password_hash(password), full_name, role, is_active),
            )
        conn.commit()
        flash("User added.", "success")
    except pymysql.IntegrityError:
        flash("Username already exists.", "danger")
    finally:
        conn.close()
    return redirect(url_for("users"))


@app.route("/users/update/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def update_user(user_id):
    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", "staff")
    is_active = 1 if request.form.get("is_active") == "1" else 0
    new_password = request.form.get("password", "")

    if not full_name:
        flash("Full name required.", "danger")
        return redirect(url_for("users"))
    if role not in ("admin", "staff"):
        flash("Invalid role.", "danger")
        return redirect(url_for("users"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            if new_password:
                cur.execute(
                    "UPDATE users SET full_name = %s, role = %s, is_active = %s, password_hash = %s WHERE id = %s",
                    (full_name, role, is_active, generate_password_hash(new_password), user_id),
                )
            else:
                cur.execute(
                    "UPDATE users SET full_name = %s, role = %s, is_active = %s WHERE id = %s",
                    (full_name, role, is_active, user_id),
                )
        conn.commit()
        flash("User updated.", "success")
    finally:
        conn.close()
    return redirect(url_for("users"))


@app.route("/users/delete/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def delete_user(user_id):
    if user_id == session.get("user_id"):
        flash("Cannot delete your own active account.", "danger")
        return redirect(url_for("users"))

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
        conn.commit()
        flash("User deleted.", "success")
    finally:
        conn.close()
    return redirect(url_for("users"))


if __name__ == "__main__":
    app.run(debug=True)
