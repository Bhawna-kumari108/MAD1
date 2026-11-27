"""Student controllers: browse examinations, book / cancel slots, history,
schedule, results and profile."""
from datetime import datetime

from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from .. import services
from ..extensions import db
from ..models import EXAM_STATUSES, EXAM_TYPES, Booking, Course, Examination, Slot
from ..utils import PHONE_RE, ensure_role, parse_int

bp = Blueprint("student", __name__, url_prefix="/student")

# Draft examinations are not shown to students.
VISIBLE_STATUSES = [status for status in EXAM_STATUSES if status != "Draft"]


@bp.before_request
def require_student():
    return ensure_role("student")


def me():
    return current_user.student_profile


def my_booking_or_403(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    if booking.student_id != me().id:
        abort(403)
    return booking


def visible_exam_or_404(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if exam.status == "Draft" or exam.course.status != "Active":
        abort(404)
    return exam


def my_live_bookings():
    """exam_id -> my Booked/Completed booking (at most one per examination)."""
    return {
        booking.slot.exam_id: booking
        for booking in me().bookings
        if booking.status in ("Booked", "Completed")
    }


# =============================================================== dashboard
@bp.route("/dashboard")
def dashboard():
    student = me()
    live = my_live_bookings()
    now = datetime.now()

    open_exams = [
        exam
        for exam in Examination.query.join(Course)
        .filter(Examination.status == "Booking Open", Course.status == "Active")
        .order_by(Examination.booking_end)
        .all()
        if exam.booking_open
    ]
    available_exams = [exam for exam in open_exams if exam.id not in live]
    available_slots = [
        slot
        for exam in available_exams
        for slot in exam.slots
        if slot.status == "Available" and slot.start_datetime > now
    ]
    available_slots.sort(key=lambda slot: slot.start_datetime)

    booked = [booking for booking in student.bookings if booking.status == "Booked"]
    upcoming = sorted(
        (booking for booking in booked if booking.slot.start_datetime >= now),
        key=lambda booking: booking.slot.start_datetime,
    )
    results = [booking for booking in student.bookings if booking.result_visible]

    return render_template(
        "student/dashboard.html",
        student=student,
        available_exams=available_exams,
        available_slots=available_slots,
        upcoming=upcoming,
        booked=booked,
        results=results,
    )


# =============================================================== examinations
@bp.route("/exams")
def exams():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    exam_type = request.args.get("type", "")
    course_id = parse_int(request.args.get("course_id"))

    query = Examination.query.join(Course).filter(
        Examination.status != "Draft", Course.status == "Active"
    )
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(Examination.name.ilike(like), Course.name.ilike(like), Course.code.ilike(like))
        )
    if status in VISIBLE_STATUSES:
        query = query.filter(Examination.status == status)
    if exam_type in EXAM_TYPES:
        query = query.filter(Examination.exam_type == exam_type)
    if course_id:
        query = query.filter(Examination.course_id == course_id)

    return render_template(
        "student/exams.html",
        exams=query.order_by(Examination.booking_end.desc()).all(),
        courses=Course.query.filter_by(status="Active").order_by(Course.code).all(),
        live=my_live_bookings(),
        statuses=VISIBLE_STATUSES,
        q=q,
        status=status,
        exam_type=exam_type,
        course_id=course_id,
    )


@bp.route("/exams/<int:exam_id>")
def exam_detail(exam_id):
    exam = visible_exam_or_404(exam_id)
    slots = [slot for slot in exam.slots if slot.status != "Cancelled"]
    return render_template(
        "student/exam_detail.html",
        exam=exam,
        slots=slots,
        my_booking=services.active_booking_for_exam(me().id, exam.id),
    )


# =============================================================== bookings
@bp.route("/slots/<int:slot_id>/book", methods=["POST"])
def book(slot_id):
    slot = db.get_or_404(Slot, slot_id)
    visible_exam_or_404(slot.exam_id)
    # Every booking rule (window, capacity, duplicates, clashes) is in
    # services.book_slot().
    ok, message = services.book_slot(me(), slot)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("student.exam_detail", exam_id=slot.exam_id))


@bp.route("/bookings")
def bookings():
    status = request.args.get("status", "")
    rows = [
        booking for booking in me().bookings if not status or booking.status == status
    ]
    return render_template("student/bookings.html", bookings=rows, status=status)


@bp.route("/bookings/<int:booking_id>")
def booking_detail(booking_id):
    booking = my_booking_or_403(booking_id)
    return render_template("student/booking_detail.html", booking=booking)


@bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
def booking_cancel(booking_id):
    booking = my_booking_or_403(booking_id)
    ok, message = services.cancel_booking(booking)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("student.booking_detail", booking_id=booking.id))


@bp.route("/schedule")
def schedule():
    """Examination schedule: my booked slots in date order."""
    booked = sorted(
        (booking for booking in me().bookings if booking.status == "Booked"),
        key=lambda booking: booking.slot.start_datetime,
    )
    return render_template("student/schedule.html", bookings=booked)


# =============================================================== results
@bp.route("/results")
def results():
    student = me()
    published = [booking for booking in student.bookings if booking.result_visible]
    awaiting = [
        booking
        for booking in student.bookings
        if booking.status != "Cancelled" and not booking.result_visible
        and booking.slot.exam.evaluation_open
    ]
    return render_template("student/results.html", published=published, awaiting=awaiting)


def published_result_or_404(booking_id):
    booking = my_booking_or_403(booking_id)
    if not booking.result_visible:
        abort(404)
    return booking


@bp.route("/results/<int:booking_id>")
def result_detail(booking_id):
    booking = published_result_or_404(booking_id)
    return render_template("student/result_detail.html", booking=booking)


@bp.route("/results/<int:booking_id>/scorecard")
def scorecard(booking_id):
    """Downloadable scorecard: a self-contained HTML file that can be saved
    or printed to PDF from any browser."""
    booking = published_result_or_404(booking_id)
    html = render_template("student/scorecard.html", booking=booking, generated_at=datetime.now())
    response = make_response(html)
    filename = f"scorecard_{booking.student.roll_number}_exam{booking.slot.exam_id}.html"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


# =============================================================== profile
@bp.route("/profile", methods=["GET", "POST"])
def profile():
    student = me()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        department = request.form.get("department", "").strip()
        phone = request.form.get("phone", "").strip()
        new_password = request.form.get("new_password", "")
        errors = []
        if not 2 <= len(full_name) <= 100:
            errors.append("Full name must be between 2 and 100 characters.")
        if not 2 <= len(department) <= 100:
            errors.append("Department is required.")
        if phone and not PHONE_RE.match(phone):
            errors.append("Enter a valid phone number (7-15 digits).")
        if new_password:
            if not current_user.check_password(request.form.get("current_password", "")):
                errors.append("Your current password is incorrect.")
            elif len(new_password) < 6:
                errors.append("The new password must be at least 6 characters long.")
            elif new_password != request.form.get("confirm_password", ""):
                errors.append("The two new passwords do not match.")
        if not errors:
            current_user.full_name = full_name
            student.department = department
            student.phone = phone
            if new_password:
                current_user.set_password(new_password)
            db.session.commit()
            flash("Profile updated.", "success")
            return redirect(url_for("student.profile"))
        for message in errors:
            flash(message, "danger")
    return render_template("student/profile.html", student=student)
