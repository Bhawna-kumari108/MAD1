"""JSON API (optional feature).

Authentication: the normal login session, or HTTP Basic auth for tools such
as curl / Postman, for example:

    curl -u admin:admin123 http://127.0.0.1:5000/api/exams

Write requests must send a JSON body. Browsers cannot send JSON from a plain
HTML form on another website, which protects these endpoints from CSRF.
"""
from functools import wraps

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required
from sqlalchemy import or_

from ..extensions import db
from ..models import (
    COURSE_STATUSES,
    EXAM_STATUSES,
    EXAM_TYPES,
    Booking,
    Course,
    Examination,
    ExaminerProfile,
    Slot,
    StudentProfile,
    User,
)

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.before_request
@login_required
def require_login():
    """Every API endpoint needs an authenticated user. (Deactivated accounts
    are never authenticated, so they receive 401 like anonymous clients.)"""
    if current_user.role == "examiner" and current_user.examiner_profile.status != "Approved":
        return jsonify(error="This examiner account is not approved."), 403
    return None


def admin_only(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user.role != "admin":
            return jsonify(error="Admin access required."), 403
        return view(*args, **kwargs)

    return wrapped


def is_admin():
    return current_user.role == "admin"


# ------------------------------------------------------------------ stats
@bp.route("/stats")
@admin_only
def stats():
    return jsonify(
        courses=Course.query.count(),
        examinations=Examination.query.count(),
        examiners=ExaminerProfile.query.count(),
        students=StudentProfile.query.count(),
        slots=Slot.query.count(),
        bookings=Booking.query.count(),
        bookings_by_status={
            status: Booking.query.filter_by(status=status).count()
            for status in ("Booked", "Cancelled", "Completed")
        },
        examinations_by_status={
            status: Examination.query.filter_by(status=status).count() for status in EXAM_STATUSES
        },
    )


# ------------------------------------------------------------------ courses (full CRUD)
def _course_payload(course=None):
    """Read and validate the JSON body for creating / updating a course."""
    if not request.is_json:
        return None, "Send the course as a JSON body (Content-Type: application/json)."
    body = request.get_json(silent=True) or {}
    code = str(body.get("code", course.code if course else "")).strip().upper()
    name = str(body.get("name", course.name if course else "")).strip()
    status = body.get("status", course.status if course else "Active")
    credits = body.get("credits", course.credits if course else None)
    if not 2 <= len(code) <= 20:
        return None, "code must be between 2 and 20 characters."
    if not 2 <= len(name) <= 120:
        return None, "name must be between 2 and 120 characters."
    if status not in COURSE_STATUSES:
        return None, "status must be Active or Inactive."
    if credits is not None and (not isinstance(credits, int) or not 0 <= credits <= 30):
        return None, "credits must be a whole number between 0 and 30."
    duplicate = Course.query.filter_by(code=code).first()
    if duplicate and (course is None or duplicate.id != course.id):
        return None, "Another course already uses that code."
    description = str(body.get("description", (course.description or "") if course else "")).strip()
    return {"code": code, "name": name, "status": status, "credits": credits,
            "description": description}, None


@bp.route("/courses", methods=["GET"])
def courses():
    query = Course.query
    if not is_admin():
        query = query.filter_by(status="Active")
    return jsonify([course.to_dict() for course in query.order_by(Course.code).all()])


@bp.route("/courses", methods=["POST"])
@admin_only
def course_create():
    data, error = _course_payload()
    if error:
        return jsonify(error=error), 400
    course = Course(**data)
    db.session.add(course)
    db.session.commit()
    return jsonify(course.to_dict()), 201


@bp.route("/courses/<int:course_id>", methods=["GET"])
def course_get(course_id):
    course = db.get_or_404(Course, course_id)
    if not is_admin() and course.status != "Active":
        return jsonify(error="Course not found."), 404
    return jsonify(course.to_dict())


@bp.route("/courses/<int:course_id>", methods=["PUT"])
@admin_only
def course_update(course_id):
    course = db.get_or_404(Course, course_id)
    data, error = _course_payload(course)
    if error:
        return jsonify(error=error), 400
    for field, value in data.items():
        setattr(course, field, value)
    db.session.commit()
    return jsonify(course.to_dict())


@bp.route("/courses/<int:course_id>", methods=["DELETE"])
@admin_only
def course_delete(course_id):
    course = db.get_or_404(Course, course_id)
    if course.exams:
        return jsonify(error="The course has examinations and cannot be deleted."), 409
    db.session.delete(course)
    db.session.commit()
    return jsonify(message=f"Course {course.code} deleted.")


# ------------------------------------------------------------------ examinations
def _visible_exams():
    """Admins see everything; examiners their assigned examinations;
    students every non-draft examination of an active course."""
    query = Examination.query.join(Course)
    if current_user.role == "student":
        query = query.filter(Examination.status != "Draft", Course.status == "Active")
    elif current_user.role == "examiner":
        assigned = [exam.id for exam in current_user.examiner_profile.exams]
        query = query.filter(Examination.id.in_(assigned))
    return query


@bp.route("/exams")
def exams():
    """Optional filters: ?q=<text>&status=<status>&type=<type>"""
    query = _visible_exams()
    q = request.args.get("q", "").strip()
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(Examination.name.ilike(like), Course.name.ilike(like), Course.code.ilike(like))
        )
    if request.args.get("status") in EXAM_STATUSES:
        query = query.filter(Examination.status == request.args["status"])
    if request.args.get("type") in EXAM_TYPES:
        query = query.filter(Examination.exam_type == request.args["type"])
    return jsonify([exam.to_dict() for exam in query.order_by(Examination.id).all()])


@bp.route("/exams/<int:exam_id>")
def exam_get(exam_id):
    exam = _visible_exams().filter(Examination.id == exam_id).first()
    if exam is None:
        return jsonify(error="Examination not found."), 404
    return jsonify(exam.to_dict(include_rubrics=True))


@bp.route("/exams/<int:exam_id>/slots")
def exam_slots(exam_id):
    exam = _visible_exams().filter(Examination.id == exam_id).first()
    if exam is None:
        return jsonify(error="Examination not found."), 404
    return jsonify([slot.to_dict() for slot in exam.slots if slot.status != "Cancelled" or is_admin()])


# ------------------------------------------------------------------ examiners & students
@bp.route("/examiners")
@admin_only
def examiners():
    rows = ExaminerProfile.query.join(User).order_by(User.full_name).all()
    return jsonify([examiner.to_dict() for examiner in rows])


@bp.route("/examiners/<int:examiner_id>")
@admin_only
def examiner_get(examiner_id):
    return jsonify(db.get_or_404(ExaminerProfile, examiner_id).to_dict())


@bp.route("/students")
@admin_only
def students():
    rows = StudentProfile.query.join(User).order_by(User.full_name).all()
    return jsonify([student.to_dict() for student in rows])


@bp.route("/students/<int:student_id>")
@admin_only
def student_get(student_id):
    return jsonify(db.get_or_404(StudentProfile, student_id).to_dict())


# ------------------------------------------------------------------ bookings
def _visible_bookings():
    """Admins see all bookings, students their own, examiners the bookings
    made in their own slots."""
    query = Booking.query.join(Slot)
    if current_user.role == "student":
        query = query.filter(Booking.student_id == current_user.student_profile.id)
    elif current_user.role == "examiner":
        query = query.filter(Slot.examiner_id == current_user.examiner_profile.id)
    return query


@bp.route("/bookings")
def bookings():
    """Optional filters: ?status=<status>&exam_id=<id>"""
    query = _visible_bookings()
    if request.args.get("status") in ("Booked", "Cancelled", "Completed"):
        query = query.filter(Booking.status == request.args["status"])
    if request.args.get("exam_id", "").isdigit():
        query = query.filter(Slot.exam_id == int(request.args["exam_id"]))
    return jsonify([booking.to_dict() for booking in query.order_by(Booking.id.desc()).all()])


@bp.route("/bookings/<int:booking_id>")
def booking_get(booking_id):
    booking = _visible_bookings().filter(Booking.id == booking_id).first()
    if booking is None:
        return jsonify(error="Booking not found."), 404
    return jsonify(booking.to_dict())
