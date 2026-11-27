# Examination Management Portal (EMP)

A web application where an **Admin**, **Examiners** and **Students** manage vivas, practicals,
project demos and assessments: the admin sets up examinations and their timeline, examiners
publish time slots, students book a seat, and examiners evaluate against a rubric.

Built with **Flask** (back end), **Jinja2 + HTML + CSS + Bootstrap 5** (front end) and **SQLite**
(database). No JavaScript is used for any application feature.

## 1. Run it

Python 3.9 or newer is required.

```bash
# 1. create and activate a virtual environment
python -m venv venv
venv\Scripts\activate            # Windows
source venv/bin/activate         # macOS / Linux

# 2. install the libraries
pip install -r requirements.txt

# 3. (optional) load demo data: courses, examiners, students, slots, bookings, results
python seed.py

# 4. start the application
python app.py
```

Open <http://127.0.0.1:5000>.

The database file `instance/emp.sqlite3` and all tables are created **by code** on the first
start (`db.create_all()` in `application/__init__.py`). The admin account is inserted at the same
time. To start again from scratch, delete the `instance` folder, or run `python seed.py --reset`.

### Accounts

| Role | Username | Password | Notes |
|---|---|---|---|
| Admin | `admin` | `admin123` | Always exists. There is no admin registration. |
| Examiner | `meera.iyer`, `arjun.rao`, `farah.khan` | `examiner123` | Demo data only |
| Examiner | `david.thomas` | `examiner123` | Demo data only, waiting for approval |
| Student | `aarav`, `diya`, `kabir`, `ananya`, `rohan`, `sara`, `vikram`, `neha` | `student123` | Demo data only |

The demo data always contains one examination in each stage, because its dates are calculated
from the day you run `seed.py`.

### A short demo route

1. **Admin**: approve `david.thomas` on the dashboard. Open *DBMS Viva* (a draft), add a 40% criterion
   to finish its rubric, assign an examiner and open slot creation.
2. **Examiner** `arjun.rao`: open *DBMS Practical Examination* and create a slot (slot creation is open).
3. **Student** `ananya`: book a slot for *MAD-I Project Viva*, then cancel it. To see the server refuse a
   duplicate booking, open the examination in two browser tabs, book in the first and click *Book* in
   the second.
4. **Admin**: open a booking and reschedule it; open a slot and change its examiner.
5. **Examiner** `farah.khan`: evaluate the pending students of *Digital Electronics Project Demo*.
6. **Admin**: on that examination click *Complete & publish results*.
7. **Student** `sara`: view the result and download the scorecard.

To show the whole life cycle in one sitting, create a new examination whose four timeline dates are
all today: slot creation, booking, evaluation and results can then be done one after the other.

## 2. What each role can do

**Admin**
- Dashboard with totals of courses, examinations, examiners, students, slots and bookings.
- Create, edit and remove courses and examinations; configure the examination timeline.
- Create and manage the rubric of each examination.
- Add examiners, approve new registrations, deactivate and reactivate examiners.
- Open and close examiner slot creation; open and close student slot booking; publish results.
- View all slots and all bookings; reschedule a booking; change the examiner of a slot; cancel a slot.
- View all students, examiners and their full history; deactivate a student account.
- Search students, examiners, examinations, courses and bookings by name or ID.
- Statistics page with charts.

**Examiner**
- Registers, then waits for admin approval before the dashboard opens.
- Dashboard: assigned examinations, slots created, students booked, pending evaluations.
- Creates slots during the slot creation period; updates or removes them before booking starts.
- Sees the students booked into each slot.
- Evaluates students criterion by criterion, with marks and remarks (or marks them absent).

**Student**
- Registers and logs in; edits the profile and password.
- Dashboard: available examinations, available slots, upcoming examinations, booked slots, published results.
- Searches and filters examinations; books one slot per examination; cancels before the booking deadline.
- Booking history with a per-booking timeline, examination schedule, results with feedback,
  downloadable scorecard.

## 3. Examination stages

The admin moves an examination through its stages with buttons on the examination page.

| Status | Meaning | Admin actions |
|---|---|---|
| Draft | Hidden from students | Open slot creation |
| Slot Creation | Assigned examiners create, update and remove slots | Close slot creation, Open student booking |
| Booking Open | Students book and cancel | Close student booking |
| Closed | Both windows closed; examiners evaluate | Open slot creation, Open student booking, Complete & publish results |
| Completed | Results and feedback visible to students | Reopen |

A window is usable only when it is **switched on** (the status) **and** today's date is inside the
dates configured in the timeline. So the admin can close a window early, but a window never opens
before its start date or stays open after its end date.

## 4. Where each rule lives in the code

| Rule | Where |
|---|---|
| Slots only during the slot creation period | `Examination.slot_creation_open` (models.py), checked in `examiner.slot_new` |
| Update / remove slots only before booking starts | `Slot.is_editable` (models.py), checked in `examiner.slot_edit` and `slot_delete` |
| Booking only during the booking period | `Examination.booking_open`, checked in `services.book_slot` |
| No overbooking | `services.take_seat`: one `UPDATE ... WHERE available_seats > 0`, plus a CHECK constraint on `slots` |
| Slot closes automatically when full | `services.sync_slot_status` |
| No duplicate booking for the same examination | `services.active_booking_for_exam`, checked in `services.book_slot` |
| Cancel only before the booking deadline | `services.cancel_booking` |
| Examiners evaluate only their own students | `examiner.evaluate` (`slot.examiner_id != me().id` gives 403) |
| Complete booking history | Bookings are never deleted; every change is written to `booking_logs` (`services.add_log`) |
| Admin reschedules a booking | `services.reschedule_booking` |
| Admin changes the assigned examiner | `services.change_slot_examiner` |
| Role-based access | `utils.ensure_role`, called in `before_request` of every blueprint |
| Examiner needs approval | `examiner.require_approved_examiner` |
| Passwords | Stored as salted hashes (`User.set_password`) |
| CSRF protection | `register_csrf_protection` in `application/__init__.py`; every form has a hidden token |

### How final marks are calculated

Each rubric criterion has *maximum marks* (what it is scored out of) and a *weightage* (its share of
the final marks, in percent). The weightages of an examination must add up to 100%.

```
final marks = sum( marks awarded / criterion maximum x weightage / 100 ) x examination maximum marks
```

Example: 18/20 on a 50% criterion, 8/10 on 20% and 9/10 on 30%, in a 40-mark examination:
(0.9 x 0.5 + 0.8 x 0.2 + 0.9 x 0.3) x 40 = 35.2.

## 5. Project structure

```
examination_management_portal/
├── app.py                      entry point (python app.py)
├── seed.py                     optional demo data
├── requirements.txt
├── application/
│   ├── __init__.py             app factory, database creation, admin seeding, CSRF, error pages
│   ├── config.py               configuration (SQLite path, admin credentials)
│   ├── extensions.py           SQLAlchemy and Flask-Login objects
│   ├── models.py               all tables and their relationships
│   ├── services.py             business rules (booking, seats, rescheduling, evaluation, status)
│   ├── utils.py                access control, form parsing, Jinja filters
│   └── controllers/
│       ├── auth.py             login, logout, registration
│       ├── admin.py            admin pages
│       ├── examiner.py         examiner pages
│       ├── student.py          student pages
│       └── api.py              JSON API
├── templates/                  Jinja2 templates (base.html, _macros.html, one folder per role)
├── static/                     Bootstrap (local copy) and style.css
└── docs/                       ER diagram (Mermaid source and PNG)
```

## 6. Database

SQLite, accessed through Flask-SQLAlchemy. Twelve tables:

```mermaid
erDiagram
    USERS ||--o| EXAMINER_PROFILES : "is an"
    USERS ||--o| STUDENT_PROFILES : "is a"
    COURSES ||--o{ EXAMINATIONS : "conducts"
    EXAMINATIONS ||--o{ RUBRICS : "evaluated by"
    EXAMINATIONS ||--o{ EXAM_EXAMINERS : "assigns"
    EXAMINER_PROFILES ||--o{ EXAM_EXAMINERS : "assigned to"
    EXAMINATIONS ||--o{ SLOTS : "has"
    EXAMINER_PROFILES ||--o{ SLOTS : "creates"
    SLOTS ||--o{ BOOKINGS : "holds"
    STUDENT_PROFILES ||--o{ BOOKINGS : "makes"
    BOOKINGS ||--o| EVALUATIONS : "receives"
    EXAMINER_PROFILES ||--o{ EVALUATIONS : "submits"
    EVALUATIONS ||--o{ EVALUATION_SCORES : "contains"
    RUBRICS ||--o{ EVALUATION_SCORES : "scored in"
    BOOKINGS ||--o{ BOOKING_LOGS : "history"
    USERS ||--o{ BOOKING_LOGS : "performed by"
```

The full diagram with every column is in `docs/er_diagram.png` (source: `docs/er_diagram.mmd`).

## 7. JSON API

Log in through the browser first, or send HTTP Basic credentials:

```bash
curl -u admin:admin123 http://127.0.0.1:5000/api/exams
curl -u admin:admin123 -X POST -H "Content-Type: application/json" \
     -d '{"code": "MA1001", "name": "Mathematics I", "credits": 4}' \
     http://127.0.0.1:5000/api/courses
```

| Method | Endpoint | Who | Purpose |
|---|---|---|---|
| GET | `/api/stats` | Admin | Totals and counts by status |
| GET | `/api/courses` | Any logged-in user | List courses |
| POST | `/api/courses` | Admin | Create a course (JSON body) |
| GET | `/api/courses/<id>` | Any logged-in user | One course |
| PUT | `/api/courses/<id>` | Admin | Update a course (JSON body) |
| DELETE | `/api/courses/<id>` | Admin | Delete a course without examinations |
| GET | `/api/exams?q=&status=&type=` | Any logged-in user | List / search examinations |
| GET | `/api/exams/<id>` | Any logged-in user | One examination with rubric and examiners |
| GET | `/api/exams/<id>/slots` | Any logged-in user | Slots of an examination |
| GET | `/api/examiners`, `/api/examiners/<id>` | Admin | Examiners |
| GET | `/api/students`, `/api/students/<id>` | Admin | Students |
| GET | `/api/bookings?status=&exam_id=` | Any logged-in user | Admin: all. Student: own. Examiner: own slots |
| GET | `/api/bookings/<id>` | Any logged-in user | One booking (same visibility) |

Errors are returned as JSON, for example `{"error": "Authentication required."}` with status 401.

## 8. Libraries

| Library | Used for |
|---|---|
| Flask | Routing, requests, sessions, templates |
| Flask-SQLAlchemy / SQLAlchemy | Models and queries on SQLite |
| Flask-Login | Login sessions and the current user |
| Werkzeug | Password hashing |
| Jinja2 | HTML templates |
| Bootstrap 5.3 | Styling and responsive layout (served from `static/`, so no internet is needed) |

## 9. Before you zip the project

Do not include the `venv` folder, the `instance` folder (the database is recreated by code) or any
`__pycache__` folders.
