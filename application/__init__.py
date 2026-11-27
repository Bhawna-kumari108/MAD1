"""Application factory for the Examination Management Portal."""
import hmac
import os
import secrets
import sqlite3
from datetime import date, datetime

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import event, or_
from sqlalchemy.engine import Engine

from . import models
from .config import BASE_DIR, INSTANCE_DIR, Config
from .extensions import db, login_manager
from .utils import register_filters


@event.listens_for(Engine, "connect")
def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    """SQLite ignores foreign keys unless this PRAGMA is set per connection."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app(config_object=Config):
    app = Flask(
        __name__,
        template_folder=os.path.join(BASE_DIR, "templates"),
        static_folder=os.path.join(BASE_DIR, "static"),
        instance_path=INSTANCE_DIR,
    )
    app.config.from_object(config_object)
    os.makedirs(INSTANCE_DIR, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    register_filters(app)
    register_login_handlers()
    register_csrf_protection(app)
    register_error_pages(app)

    from .controllers.admin import bp as admin_bp
    from .controllers.api import bp as api_bp
    from .controllers.auth import bp as auth_bp
    from .controllers.examiner import bp as examiner_bp
    from .controllers.student import bp as student_bp

    for blueprint in (auth_bp, admin_bp, examiner_bp, student_bp, api_bp):
        app.register_blueprint(blueprint)

    @app.context_processor
    def inject_globals():
        """Values every template can use."""
        return {
            "today": date.today(),
            "now": datetime.now(),
            "EXAM_TYPES": models.EXAM_TYPES,
            "EXAM_STATUSES": models.EXAM_STATUSES,
            "SLOT_STATUSES": models.SLOT_STATUSES,
            "BOOKING_STATUSES": models.BOOKING_STATUSES,
            "EXAMINER_STATUSES": models.EXAMINER_STATUSES,
            "COURSE_STATUSES": models.COURSE_STATUSES,
        }

    # The database is created by code: tables first, then the admin user.
    with app.app_context():
        db.create_all()
        ensure_admin(app)

    return app


def ensure_admin(app):
    """Insert the pre-existing superuser if the database does not have one."""
    if models.User.query.filter_by(role="admin").first():
        return
    admin = models.User(
        username=app.config["ADMIN_USERNAME"],
        email=app.config["ADMIN_EMAIL"],
        full_name=app.config["ADMIN_NAME"],
        role="admin",
    )
    admin.set_password(app.config["ADMIN_PASSWORD"])
    db.session.add(admin)
    db.session.commit()


def register_login_handlers():
    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(models.User, int(user_id))

    @login_manager.request_loader
    def load_user_from_request(req):
        """Let API clients (curl, Postman) authenticate with HTTP Basic auth."""
        if not req.path.startswith("/api/"):
            return None
        auth = req.authorization
        if not auth or auth.type != "basic" or not auth.username or auth.password is None:
            return None
        identifier = auth.username.strip().lower()
        user = models.User.query.filter(
            or_(models.User.username == identifier, models.User.email == identifier)
        ).first()
        if user and user.active and user.check_password(auth.password):
            return user
        return None

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.path.startswith("/api/"):
            return jsonify(error="Authentication required."), 401
        flash("Please log in to continue.", "warning")
        return redirect(url_for("auth.login"))


def register_csrf_protection(app):
    """Minimal CSRF protection without extra libraries.

    A random token is kept in the session and repeated in a hidden field of
    every form. A POST whose token is missing or different is rejected, so
    another website cannot submit forms on behalf of a logged-in user.
    """

    def csrf_token():
        if "_csrf_token" not in session:
            session["_csrf_token"] = secrets.token_hex(16)
        return session["_csrf_token"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def check_csrf_token():
        if request.method != "POST" or request.path.startswith("/api/"):
            return  # the JSON API is protected separately (see controllers/api.py)
        expected = session.get("_csrf_token", "")
        received = request.form.get("_csrf_token", "")
        if not expected or not hmac.compare_digest(expected, received):
            abort(400, description="The form has expired or is invalid. Please go back, refresh the page and try again.")


def register_error_pages(app):
    titles = {
        400: "Bad request",
        403: "Access denied",
        404: "Page not found",
        405: "Method not allowed",
        500: "Something went wrong",
    }
    defaults = {
        403: "You do not have permission to open this page.",
        404: "The page or record you are looking for does not exist.",
        405: "That action is not allowed here.",
        500: "An unexpected error occurred. Please try again.",
    }

    def handle(error):
        code = getattr(error, "code", 500) or 500
        if code == 500:
            db.session.rollback()
        message = defaults.get(code) or getattr(error, "description", "")
        if code == 400 and getattr(error, "description", None):
            message = error.description
        if request.path.startswith("/api/"):
            return jsonify(error=message or titles.get(code, "Error")), code
        return render_template(
            "error.html", code=code, title=titles.get(code, "Error"), message=message
        ), code

    for status_code in titles:
        app.register_error_handler(status_code, handle)
