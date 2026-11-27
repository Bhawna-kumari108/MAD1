"""Entry point of the Examination Management Portal.

Run with:  python app.py
The SQLite database and the admin account are created automatically on the
first start (see application/__init__.py).
"""
from application import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
