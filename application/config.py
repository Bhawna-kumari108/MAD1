"""Application configuration."""
import os

# Project root (the folder that contains app.py)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")


class Config:
    # Used to sign the session cookie. Override with an environment variable
    # in any real deployment.
    SECRET_KEY = os.environ.get("EMP_SECRET_KEY", "emp-local-development-key")

    # SQLite is the only database used by this project.
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + os.path.join(INSTANCE_DIR, "emp.sqlite3")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # The pre-existing superuser. It is inserted by code when the database is
    # first created; there is no admin registration page.
    ADMIN_USERNAME = "admin"
    ADMIN_EMAIL = "admin@emp.local"
    ADMIN_PASSWORD = "admin123"
    ADMIN_NAME = "Portal Administrator"
