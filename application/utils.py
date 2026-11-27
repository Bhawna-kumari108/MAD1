"""Small helpers shared by the controllers: access control, form parsing
and the Jinja filters used to display dates, times and marks."""
import re
from datetime import datetime

from flask import abort, flash, redirect, url_for
from flask_login import current_user, logout_user

from .extensions import login_manager

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
PHONE_RE = re.compile(r"^[0-9+\- ]{7,15}$")
ROLL_RE = re.compile(r"^[A-Za-z0-9\-/]{3,30}$")


# ---------------------------------------------------------------- access control
def ensure_role(role):
    """Role-based access control.

    Each blueprint calls this from ``before_request`` so that every route in
    the blueprint is protected. Returns a response when access is refused,
    or None when the request may continue.
    """
    # An account deactivated while it was logged in. (Flask-Login already
    # treats such a user as "not authenticated"; this only gives a clearer
    # message. Anonymous visitors have no "active" attribute.)
    if getattr(current_user, "active", True) is False:
        logout_user()
        flash("Your account has been deactivated. Please contact the administrator.", "danger")
        return redirect(url_for("auth.login"))
    if not current_user.is_authenticated:
        return login_manager.unauthorized()
    if current_user.role != role:
        abort(403)
    return None


def dashboard_url(user):
    """The landing page for a logged-in user, based on the role."""
    return url_for(f"{user.role}.dashboard")


# ---------------------------------------------------------------- form parsing
def parse_date(value):
    """Convert 'YYYY-MM-DD' (the value of <input type="date">) to a date."""
    try:
        return datetime.strptime((value or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_time(value):
    """Convert 'HH:MM' (the value of <input type="time">) to a time."""
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime((value or "").strip(), fmt).time()
        except ValueError:
            continue
    return None


def parse_int(value):
    try:
        return int((value or "").strip())
    except (ValueError, AttributeError):
        return None


def parse_float(value):
    try:
        number = float((value or "").strip())
    except (ValueError, AttributeError):
        return None
    # Reject "nan" and "inf", which float() accepts.
    return number if number == number and abs(number) != float("inf") else None


# ---------------------------------------------------------------- Jinja filters
def fmt_date(value):
    return f"{value.day:02d} {value.strftime('%b %Y')}" if value else "—"


def fmt_time(value):
    return value.strftime("%I:%M %p").lstrip("0") if value else "—"


def fmt_datetime(value):
    return f"{fmt_date(value)}, {fmt_time(value)}" if value else "—"


def fmt_num(value):
    """Show 40.0 as '40' and 37.50 as '37.5'."""
    if value is None:
        return "—"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def register_filters(app):
    app.add_template_filter(fmt_date, "fmt_date")
    app.add_template_filter(fmt_time, "fmt_time")
    app.add_template_filter(fmt_datetime, "fmt_datetime")
    app.add_template_filter(fmt_num, "fmt_num")
