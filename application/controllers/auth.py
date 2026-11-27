"""Authentication: landing page, login, logout and self-registration."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import or_

from .. import services
from ..models import User
from ..utils import dashboard_url

bp = Blueprint("auth", __name__)


@bp.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(dashboard_url(current_user))
    return render_template("auth/index.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(dashboard_url(current_user))

    if request.method == "POST":
        identifier = request.form.get("identifier", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter(
            or_(User.username == identifier, User.email == identifier)
        ).first()

        if user is None or not user.check_password(password):
            flash("Invalid username/email or password.", "danger")
        elif not user.active:
            flash("Your account has been deactivated. Please contact the administrator.", "danger")
        else:
            login_user(user)
            flash(f"Welcome, {user.full_name}!", "success")
            return redirect(dashboard_url(user))

    return render_template("auth/login.html", identifier=request.form.get("identifier", ""))


@bp.route("/register/<role>", methods=["GET", "POST"])
def register(role):
    """Self-registration for students and examiners. There is deliberately
    no way to register an admin."""
    if role not in ("student", "examiner"):
        abort(404)
    if current_user.is_authenticated:
        return redirect(dashboard_url(current_user))

    if request.method == "POST":
        data, errors = services.validate_account_form(request.form, role)
        if errors:
            for message in errors:
                flash(message, "danger")
        else:
            services.create_account(data, role)
            if role == "examiner":
                flash(
                    "Registration received. You can log in now, but your dashboard opens "
                    "only after the administrator approves your account.",
                    "info",
                )
            else:
                flash("Registration successful. Please log in.", "success")
            return redirect(url_for("auth.login"))

    return render_template("auth/register.html", role=role, values=request.form)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
