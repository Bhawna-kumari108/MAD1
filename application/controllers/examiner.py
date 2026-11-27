"""Examiner controllers: assigned examinations, slots, booked students and
rubric-based evaluation."""
from datetime import date, datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import services
from ..extensions import db
from ..models import Booking, Examination, Slot
from ..utils import PHONE_RE, ensure_role, fmt_date, fmt_time, parse_date, parse_float, parse_int, parse_time

bp = Blueprint("examiner", __name__, url_prefix="/examiner")

# Pages an examiner can open before the admin has approved the account.
OPEN_ENDPOINTS = ("examiner.pending",)


@bp.before_request
def require_approved_examiner():
    """Only examiners may enter, and only approved ones get past the
    'waiting for approval' page."""
    refused = ensure_role("examiner")
    if refused:
        return refused
    if current_user.examiner_profile.status != "Approved" and request.endpoint not in OPEN_ENDPOINTS:
        return redirect(url_for("examiner.pending"))
    return None


def me():
    return current_user.examiner_profile


def my_slot_or_403(slot_id):
    """Load a slot and make sure it belongs to the logged-in examiner."""
    slot = db.get_or_404(Slot, slot_id)
    if slot.examiner_id != me().id:
        abort(403)
    return slot


def my_exam_or_403(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if exam not in me().exams:
        abort(403)
    return exam


def pending_evaluations(examiner):
    """Booked students in my slots whose examination is ready for marking."""
    return [
        booking
        for slot in examiner.slots
        if slot.status != "Cancelled" and slot.exam.evaluation_open
        for booking in slot.bookings
        if booking.status == "Booked"
    ]


# =============================================================== status / dashboard
@bp.route("/pending")
def pending():
    if me().status == "Approved":
        return redirect(url_for("examiner.dashboard"))
    return render_template("examiner/pending.html", profile=me())


@bp.route("/dashboard")
def dashboard():
    examiner = me()
    live_slots = [slot for slot in examiner.slots if slot.status != "Cancelled"]
    students_booked = sum(len(slot.active_bookings) for slot in live_slots)
    to_evaluate = pending_evaluations(examiner)
    upcoming_slots = [slot for slot in live_slots if slot.date >= date.today() and slot.status != "Completed"]
    return render_template(
        "examiner/dashboard.html",
        examiner=examiner,
        exams=sorted(examiner.exams, key=lambda exam: exam.booking_end, reverse=True),
        slot_count=len(live_slots),
        students_booked=students_booked,
        to_evaluate=to_evaluate,
        upcoming_slots=upcoming_slots[:6],
    )


# =============================================================== examinations
@bp.route("/exams")
def exams():
    examiner = me()
    rows = []
    for exam in sorted(examiner.exams, key=lambda exam: exam.booking_end, reverse=True):
        mine = [slot for slot in exam.slots if slot.examiner_id == examiner.id and slot.status != "Cancelled"]
        rows.append({
            "exam": exam,
            "slots": len(mine),
            "students": sum(len(slot.active_bookings) for slot in mine),
        })
    return render_template("examiner/exams.html", rows=rows)


@bp.route("/exams/<int:exam_id>")
def exam_detail(exam_id):
    exam = my_exam_or_403(exam_id)
    my_slots = [slot for slot in exam.slots if slot.examiner_id == me().id]
    return render_template("examiner/exam_detail.html", exam=exam, my_slots=my_slots)


# =============================================================== slots
def _validate_slot(form, exam, slot=None):
    data = {
        "date": parse_date(form.get("date")),
        "start_time": parse_time(form.get("start_time")),
        "end_time": parse_time(form.get("end_time")),
        "capacity": parse_int(form.get("capacity")),
        "venue": form.get("venue", "").strip(),
    }
    errors = []
    if data["date"] is None:
        errors.append("Enter a valid date.")
    elif data["date"] < date.today():
        errors.append("The slot date cannot be in the past.")
    elif data["date"] < exam.booking_end:
        errors.append(
            f"Slots must be scheduled on or after the booking end date ({fmt_date(exam.booking_end)})."
        )

    if data["start_time"] is None or data["end_time"] is None:
        errors.append("Enter valid start and end times.")
    elif data["end_time"] <= data["start_time"]:
        errors.append("End time must be after the start time.")
    else:
        length = (
            datetime.combine(date.today(), data["end_time"])
            - datetime.combine(date.today(), data["start_time"])
        ).seconds // 60
        if length < exam.duration_minutes:
            errors.append(
                f"The slot must be at least {exam.duration_minutes} minutes long "
                "(the duration of this examination)."
            )
        if data["date"] == date.today() and data["start_time"] <= datetime.now().time():
            errors.append("The start time has already passed today.")

    if data["capacity"] is None or not 1 <= data["capacity"] <= 500:
        errors.append("Capacity must be a whole number between 1 and 500.")
    if not 2 <= len(data["venue"]) <= 120:
        errors.append("Venue is required (room, lab or meeting link).")

    if not errors:
        clash = services.examiner_clash(
            me().id, data["date"], data["start_time"], data["end_time"],
            ignore_slot_id=slot.id if slot else None,
        )
        if clash:
            errors.append(
                f"This overlaps with your slot #{clash.id} for {clash.exam.name} "
                f"({fmt_time(clash.start_time)}-{fmt_time(clash.end_time)})."
            )
    return data, errors


@bp.route("/slots")
def slots():
    return render_template("examiner/slots.html", slots=me().slots)


@bp.route("/exams/<int:exam_id>/slots/new", methods=["GET", "POST"])
def slot_new(exam_id):
    exam = my_exam_or_403(exam_id)
    # Rule: slots can be created only during the slot creation period.
    if not exam.slot_creation_open:
        flash("Slots can be created only during the slot creation period of this examination.", "danger")
        return redirect(url_for("examiner.exam_detail", exam_id=exam.id))

    if request.method == "POST":
        data, errors = _validate_slot(request.form, exam)
        if not errors:
            slot = Slot(
                exam_id=exam.id,
                examiner_id=me().id,
                available_seats=data["capacity"],
                status="Available",
                **data,
            )
            db.session.add(slot)
            db.session.commit()
            flash("Slot created.", "success")
            return redirect(url_for("examiner.exam_detail", exam_id=exam.id))
        for message in errors:
            flash(message, "danger")
    return render_template("examiner/slot_form.html", exam=exam, slot=None, values=request.form)


@bp.route("/slots/<int:slot_id>")
def slot_detail(slot_id):
    slot = my_slot_or_403(slot_id)
    return render_template("examiner/slot_detail.html", slot=slot)


@bp.route("/slots/<int:slot_id>/edit", methods=["GET", "POST"])
def slot_edit(slot_id):
    slot = my_slot_or_403(slot_id)
    if not slot.is_editable:  # rule: only before booking starts
        flash("This slot can no longer be changed because booking has started.", "danger")
        return redirect(url_for("examiner.slot_detail", slot_id=slot.id))

    if request.method == "POST":
        data, errors = _validate_slot(request.form, slot.exam, slot)
        if not errors:
            for field, value in data.items():
                setattr(slot, field, value)
            slot.available_seats = data["capacity"]  # nobody has booked yet
            db.session.commit()
            flash("Slot updated.", "success")
            return redirect(url_for("examiner.exam_detail", exam_id=slot.exam_id))
        for message in errors:
            flash(message, "danger")
        values = request.form
    else:
        values = {
            "date": slot.date.isoformat(),
            "start_time": slot.start_time.strftime("%H:%M"),
            "end_time": slot.end_time.strftime("%H:%M"),
            "capacity": slot.capacity,
            "venue": slot.venue or "",
        }
    return render_template("examiner/slot_form.html", exam=slot.exam, slot=slot, values=values)


@bp.route("/slots/<int:slot_id>/delete", methods=["POST"])
def slot_delete(slot_id):
    slot = my_slot_or_403(slot_id)
    exam_id = slot.exam_id
    if not slot.is_editable:  # rule: only before booking starts
        flash("This slot can no longer be removed because booking has started.", "danger")
        return redirect(url_for("examiner.slot_detail", slot_id=slot.id))
    db.session.delete(slot)
    db.session.commit()
    flash("Slot removed.", "success")
    return redirect(url_for("examiner.exam_detail", exam_id=exam_id))


# =============================================================== evaluation
@bp.route("/evaluations")
def evaluations():
    examiner = me()
    done = [
        booking
        for slot in examiner.slots
        for booking in slot.bookings
        if booking.status == "Completed" and booking.evaluation
    ]
    done.sort(key=lambda booking: booking.evaluation.evaluated_at, reverse=True)
    return render_template(
        "examiner/evaluations.html", to_evaluate=pending_evaluations(examiner), done=done
    )


@bp.route("/bookings/<int:booking_id>/evaluate", methods=["GET", "POST"])
def evaluate(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    slot = booking.slot
    exam = slot.exam

    # Rule: an examiner can evaluate only students booked into their own slots.
    if slot.examiner_id != me().id:
        abort(403)

    back = url_for("examiner.slot_detail", slot_id=slot.id)
    if booking.status == "Cancelled":
        flash("This booking was cancelled and cannot be evaluated.", "danger")
        return redirect(back)
    if not exam.evaluation_open:
        flash("Evaluation opens after the administrator closes booking for this examination.", "warning")
        return redirect(back)
    if not exam.rubric_ready:
        flash(
            "The rubric of this examination is incomplete (weightages must add up to 100%). "
            "Please ask the administrator to finish it.",
            "warning",
        )
        return redirect(back)
    locked = exam.results_published and booking.evaluation is not None
    if locked and request.method == "POST":
        flash("Results are already published, so this evaluation can no longer be changed.", "danger")
        return redirect(back)

    if request.method == "POST":
        is_absent = request.form.get("is_absent") == "on"
        remarks = request.form.get("remarks", "").strip()
        marks, errors = {}, []
        for rubric in exam.rubrics:
            value = parse_float(request.form.get(f"marks_{rubric.id}"))
            if is_absent:
                value = 0.0
            if value is None:
                errors.append(f"Enter marks for '{rubric.criterion_name}'.")
            elif not 0 <= value <= rubric.max_marks:
                errors.append(
                    f"Marks for '{rubric.criterion_name}' must be between 0 and {rubric.max_marks:g}."
                )
            else:
                marks[rubric.id] = value
        if len(remarks) < 3:
            errors.append("Please write remarks / feedback for the student.")
        elif len(remarks) > 2000:
            errors.append("Remarks are too long (2000 characters at most).")

        if not errors:
            evaluation = services.save_evaluation(booking, me(), marks, remarks, is_absent)
            flash(
                f"Evaluation saved for {booking.student.name}: "
                f"{evaluation.total_marks:g} / {exam.max_marks:g}.",
                "success",
            )
            return redirect(back)
        for message in errors:
            flash(message, "danger")

    return render_template(
        "examiner/evaluate.html", booking=booking, slot=slot, exam=exam, locked=locked,
        values=request.form,
    )


# =============================================================== profile
@bp.route("/profile", methods=["GET", "POST"])
def profile():
    examiner = me()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        department = request.form.get("department", "").strip()
        designation = request.form.get("designation", "").strip()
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
            examiner.department = department
            examiner.designation = designation[:100]
            examiner.phone = phone
            if new_password:
                current_user.set_password(new_password)
            db.session.commit()
            flash("Profile updated.", "success")
            return redirect(url_for("examiner.profile"))
        for message in errors:
            flash(message, "danger")
    return render_template("examiner/profile.html", examiner=examiner)
