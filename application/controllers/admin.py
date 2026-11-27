"""Admin controllers: courses, examinations, rubrics, examiners, students,
slots, bookings, search and statistics."""
from datetime import date, datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from sqlalchemy import func, or_

from .. import services
from ..extensions import db
from ..models import (
    BOOKING_STATUSES,
    COURSE_STATUSES,
    EXAM_STATUSES,
    EXAM_TYPES,
    EXAMINER_STATUSES,
    SLOT_STATUSES,
    Booking,
    Course,
    Examination,
    ExaminerProfile,
    Rubric,
    Slot,
    StudentProfile,
    User,
)
from ..utils import ensure_role, fmt_date, parse_date, parse_float, parse_int

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
def require_admin():
    """Every route in this blueprint is for the admin only."""
    return ensure_role("admin")


def flash_errors(errors):
    for message in errors:
        flash(message, "danger")


# =============================================================== dashboard
@bp.route("/dashboard")
def dashboard():
    stats = {
        "courses": Course.query.count(),
        "exams": Examination.query.count(),
        "examiners": ExaminerProfile.query.count(),
        "students": StudentProfile.query.count(),
        "slots": Slot.query.count(),
        "bookings": Booking.query.count(),
    }
    pending_examiners = (
        ExaminerProfile.query.filter_by(status="Pending").order_by(ExaminerProfile.created_at).all()
    )
    live_exams = (
        Examination.query.filter(Examination.status.in_(("Slot Creation", "Booking Open", "Closed")))
        .order_by(Examination.booking_end)
        .all()
    )
    recent_bookings = Booking.query.order_by(Booking.booking_date.desc()).limit(8).all()
    return render_template(
        "admin/dashboard.html",
        stats=stats,
        pending_examiners=pending_examiners,
        live_exams=live_exams,
        recent_bookings=recent_bookings,
    )


# =============================================================== courses
@bp.route("/courses")
def courses():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    query = Course.query
    if q:
        like = f"%{q}%"
        conditions = [Course.name.ilike(like), Course.code.ilike(like)]
        if q.isdigit():
            conditions.append(Course.id == int(q))
        query = query.filter(or_(*conditions))
    if status in COURSE_STATUSES:
        query = query.filter(Course.status == status)
    return render_template(
        "admin/courses.html", courses=query.order_by(Course.code).all(), q=q, status=status
    )


def _validate_course(form, course=None):
    data = {
        "code": form.get("code", "").strip().upper(),
        "name": form.get("name", "").strip(),
        "description": form.get("description", "").strip(),
        "credits": parse_int(form.get("credits")),
        "status": form.get("status", "Active"),
    }
    errors = []
    if not 2 <= len(data["code"]) <= 20:
        errors.append("Course code must be between 2 and 20 characters.")
    else:
        duplicate = Course.query.filter_by(code=data["code"]).first()
        if duplicate and (course is None or duplicate.id != course.id):
            errors.append("Another course already uses that code.")
    if not 2 <= len(data["name"]) <= 120:
        errors.append("Course name must be between 2 and 120 characters.")
    if form.get("credits", "").strip() and (data["credits"] is None or not 0 <= data["credits"] <= 30):
        errors.append("Credits must be a whole number between 0 and 30.")
    if data["status"] not in COURSE_STATUSES:
        errors.append("Choose a valid status.")
    return data, errors


@bp.route("/courses/new", methods=["GET", "POST"])
def course_new():
    if request.method == "POST":
        data, errors = _validate_course(request.form)
        if not errors:
            db.session.add(Course(**data))
            db.session.commit()
            flash(f"Course {data['code']} created.", "success")
            return redirect(url_for("admin.courses"))
        flash_errors(errors)
    return render_template("admin/course_form.html", course=None, values=request.form)


@bp.route("/courses/<int:course_id>/edit", methods=["GET", "POST"])
def course_edit(course_id):
    course = db.get_or_404(Course, course_id)
    if request.method == "POST":
        data, errors = _validate_course(request.form, course)
        if not errors:
            for field, value in data.items():
                setattr(course, field, value)
            db.session.commit()
            flash("Course updated.", "success")
            return redirect(url_for("admin.courses"))
        flash_errors(errors)
        values = request.form
    else:
        values = {
            "code": course.code,
            "name": course.name,
            "description": course.description or "",
            "credits": "" if course.credits is None else course.credits,
            "status": course.status,
        }
    return render_template("admin/course_form.html", course=course, values=values)


@bp.route("/courses/<int:course_id>/delete", methods=["POST"])
def course_delete(course_id):
    course = db.get_or_404(Course, course_id)
    if course.exams:
        # Deleting would also destroy examination history, so it is refused.
        flash(
            f"{course.code} has {len(course.exams)} examination(s) and cannot be removed. "
            "Set its status to Inactive instead.",
            "danger",
        )
    else:
        db.session.delete(course)
        db.session.commit()
        flash(f"Course {course.code} removed.", "success")
    return redirect(url_for("admin.courses"))


# =============================================================== examinations
@bp.route("/exams")
def exams():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    exam_type = request.args.get("type", "")
    course_id = parse_int(request.args.get("course_id"))

    query = Examination.query.join(Course)
    if q:
        like = f"%{q}%"
        conditions = [Examination.name.ilike(like), Course.name.ilike(like), Course.code.ilike(like)]
        if q.isdigit():
            conditions.append(Examination.id == int(q))
        query = query.filter(or_(*conditions))
    if status in EXAM_STATUSES:
        query = query.filter(Examination.status == status)
    if exam_type in EXAM_TYPES:
        query = query.filter(Examination.exam_type == exam_type)
    if course_id:
        query = query.filter(Examination.course_id == course_id)

    return render_template(
        "admin/exams.html",
        exams=query.order_by(Examination.created_at.desc()).all(),
        courses=Course.query.order_by(Course.code).all(),
        q=q,
        status=status,
        exam_type=exam_type,
        course_id=course_id,
    )


def _validate_exam(form, exam=None):
    data = {
        "course_id": parse_int(form.get("course_id")),
        "name": form.get("name", "").strip(),
        "exam_type": form.get("exam_type", ""),
        "duration_minutes": parse_int(form.get("duration_minutes")),
        "max_marks": parse_float(form.get("max_marks")),
        "slot_creation_start": parse_date(form.get("slot_creation_start")),
        "slot_creation_end": parse_date(form.get("slot_creation_end")),
        "booking_start": parse_date(form.get("booking_start")),
        "booking_end": parse_date(form.get("booking_end")),
        "instructions": form.get("instructions", "").strip(),
    }
    errors = []
    if not data["course_id"] or db.session.get(Course, data["course_id"]) is None:
        errors.append("Choose a course.")
    if not 2 <= len(data["name"]) <= 120:
        errors.append("Examination name must be between 2 and 120 characters.")
    if data["exam_type"] not in EXAM_TYPES:
        errors.append("Choose a valid examination type.")
    if data["duration_minutes"] is None or not 5 <= data["duration_minutes"] <= 600:
        errors.append("Duration must be between 5 and 600 minutes.")
    if data["max_marks"] is None or not 0 < data["max_marks"] <= 1000:
        errors.append("Maximum marks must be greater than 0 (up to 1000).")
    elif exam and exam.evaluated_count and data["max_marks"] != exam.max_marks:
        errors.append("Maximum marks cannot be changed after students have been evaluated.")

    # Timeline: slot creation happens first, booking afterwards.
    dates = [data[key] for key in ("slot_creation_start", "slot_creation_end", "booking_start", "booking_end")]
    if None in dates:
        errors.append("All four timeline dates are required.")
    else:
        if data["slot_creation_start"] > data["slot_creation_end"]:
            errors.append("Slot creation end date cannot be before its start date.")
        if data["booking_start"] > data["booking_end"]:
            errors.append("Booking end date cannot be before its start date.")
        if data["slot_creation_end"] > data["booking_start"]:
            errors.append("Booking cannot start before slot creation ends.")
    return data, errors


def _exam_form_values(exam):
    return {
        "course_id": exam.course_id,
        "name": exam.name,
        "exam_type": exam.exam_type,
        "duration_minutes": exam.duration_minutes,
        "max_marks": f"{exam.max_marks:g}",
        "slot_creation_start": exam.slot_creation_start.isoformat(),
        "slot_creation_end": exam.slot_creation_end.isoformat(),
        "booking_start": exam.booking_start.isoformat(),
        "booking_end": exam.booking_end.isoformat(),
        "instructions": exam.instructions or "",
    }


@bp.route("/exams/new", methods=["GET", "POST"])
def exam_new():
    courses = Course.query.filter_by(status="Active").order_by(Course.code).all()
    if request.method == "POST":
        data, errors = _validate_exam(request.form)
        if not errors:
            exam = Examination(status="Draft", **data)
            db.session.add(exam)
            db.session.commit()
            flash("Examination created as a draft. Add its rubric and assign examiners next.", "success")
            return redirect(url_for("admin.exam_detail", exam_id=exam.id))
        flash_errors(errors)
    return render_template("admin/exam_form.html", exam=None, courses=courses, values=request.form)


@bp.route("/exams/<int:exam_id>/edit", methods=["GET", "POST"])
def exam_edit(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    courses = Course.query.filter(
        or_(Course.status == "Active", Course.id == exam.course_id)
    ).order_by(Course.code).all()
    if request.method == "POST":
        data, errors = _validate_exam(request.form, exam)
        if not errors:
            for field, value in data.items():
                setattr(exam, field, value)
            db.session.commit()
            flash("Examination updated.", "success")
            return redirect(url_for("admin.exam_detail", exam_id=exam.id))
        flash_errors(errors)
        values = request.form
    else:
        values = _exam_form_values(exam)
    return render_template("admin/exam_form.html", exam=exam, courses=courses, values=values)


@bp.route("/exams/<int:exam_id>")
def exam_detail(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    assigned_ids = [examiner.id for examiner in exam.examiners]
    available_examiners = (
        ExaminerProfile.query.join(User)
        .filter(ExaminerProfile.status == "Approved", ExaminerProfile.id.notin_(assigned_ids))
        .order_by(User.full_name)
        .all()
    )
    return render_template(
        "admin/exam_detail.html", exam=exam, available_examiners=available_examiners
    )


@bp.route("/exams/<int:exam_id>/delete", methods=["POST"])
def exam_delete(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if exam.bookings:
        # Booking history must be preserved.
        flash(
            "This examination has booking history and cannot be removed. "
            "Close or complete it instead.",
            "danger",
        )
        return redirect(url_for("admin.exam_detail", exam_id=exam.id))
    db.session.delete(exam)  # its rubrics and (unbooked) slots are deleted with it
    db.session.commit()
    flash(f"Examination '{exam.name}' removed.", "success")
    return redirect(url_for("admin.exams"))


@bp.route("/exams/<int:exam_id>/status", methods=["POST"])
def exam_status(exam_id):
    """Open/close slot creation, open/close booking, complete, reopen."""
    exam = db.get_or_404(Examination, exam_id)
    action = request.form.get("action", "")
    ok, message = services.change_exam_status(exam, action)
    flash(message, "success" if ok else "danger")

    # Remind the admin when the window was switched on but the configured
    # dates do not include today.
    if ok and action == "open_slot_creation" and not exam.slot_creation_open:
        flash(
            f"Note: today is outside the slot creation dates ({fmt_date(exam.slot_creation_start)} to "
            f"{fmt_date(exam.slot_creation_end)}). Examiners can create slots only within those dates.",
            "warning",
        )
    if ok and action == "open_booking" and not exam.booking_open:
        flash(
            f"Note: today is outside the booking dates ({fmt_date(exam.booking_start)} to "
            f"{fmt_date(exam.booking_end)}). Students can book only within those dates.",
            "warning",
        )
    if ok and action == "complete" and exam.pending_evaluation_count:
        flash(
            f"{exam.pending_evaluation_count} booked student(s) have not been evaluated yet. "
            "Their results will appear as soon as the examiner submits them.",
            "warning",
        )
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


@bp.route("/exams/<int:exam_id>/examiners", methods=["POST"])
def exam_assign_examiner(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    examiner = db.session.get(ExaminerProfile, parse_int(request.form.get("examiner_id")) or 0)
    if examiner is None or examiner.status != "Approved":
        flash("Choose an approved examiner.", "danger")
    elif examiner in exam.examiners:
        flash(f"{examiner.name} is already assigned.", "warning")
    else:
        exam.examiners.append(examiner)
        db.session.commit()
        flash(f"{examiner.name} assigned to {exam.name}.", "success")
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


@bp.route("/exams/<int:exam_id>/examiners/<int:examiner_id>/remove", methods=["POST"])
def exam_unassign_examiner(exam_id, examiner_id):
    exam = db.get_or_404(Examination, exam_id)
    examiner = db.get_or_404(ExaminerProfile, examiner_id)
    has_slots = any(slot.examiner_id == examiner.id and slot.status != "Cancelled" for slot in exam.slots)
    if examiner not in exam.examiners:
        flash("That examiner is not assigned to this examination.", "warning")
    elif has_slots:
        flash(
            f"{examiner.name} still has slots in this examination. "
            "Change the examiner of those slots first.",
            "danger",
        )
    else:
        exam.examiners.remove(examiner)
        db.session.commit()
        flash(f"{examiner.name} removed from {exam.name}.", "success")
    return redirect(url_for("admin.exam_detail", exam_id=exam.id))


# =============================================================== rubrics
def _validate_rubric(form, exam, rubric=None):
    data = {
        "criterion_name": form.get("criterion_name", "").strip(),
        "max_marks": parse_float(form.get("max_marks")),
        "weightage": parse_float(form.get("weightage")),
        "description": form.get("description", "").strip(),
    }
    errors = []
    if not 2 <= len(data["criterion_name"]) <= 120:
        errors.append("Criterion name must be between 2 and 120 characters.")
    elif any(
        other.criterion_name.lower() == data["criterion_name"].lower()
        and (rubric is None or other.id != rubric.id)
        for other in exam.rubrics
    ):
        errors.append("This examination already has a criterion with that name.")
    if data["max_marks"] is None or not 0 < data["max_marks"] <= 1000:
        errors.append("Maximum marks must be greater than 0.")
    if data["weightage"] is None or not 0 < data["weightage"] <= 100:
        errors.append("Weightage must be between 0 and 100 percent.")
    else:
        others = sum(r.weightage for r in exam.rubrics if rubric is None or r.id != rubric.id)
        if others + data["weightage"] > 100.001:
            errors.append(
                f"Total weightage cannot exceed 100%. Other criteria already use {others:g}%."
            )
    return data, errors


def _rubric_locked(exam):
    """Rubrics are frozen once marks exist, otherwise totals would change."""
    if exam.evaluated_count:
        flash("The rubric is locked because students have already been evaluated with it.", "danger")
        return True
    return False


@bp.route("/exams/<int:exam_id>/rubrics", methods=["GET", "POST"])
def rubrics(exam_id):
    exam = db.get_or_404(Examination, exam_id)
    if request.method == "POST":
        if _rubric_locked(exam):
            return redirect(url_for("admin.rubrics", exam_id=exam.id))
        data, errors = _validate_rubric(request.form, exam)
        if not errors:
            db.session.add(Rubric(exam_id=exam.id, **data))
            db.session.commit()
            flash("Criterion added.", "success")
            return redirect(url_for("admin.rubrics", exam_id=exam.id))
        flash_errors(errors)
    return render_template("admin/rubrics.html", exam=exam, rubric=None, values=request.form)


@bp.route("/rubrics/<int:rubric_id>/edit", methods=["GET", "POST"])
def rubric_edit(rubric_id):
    rubric = db.get_or_404(Rubric, rubric_id)
    exam = rubric.exam
    if request.method == "POST":
        if _rubric_locked(exam):
            return redirect(url_for("admin.rubrics", exam_id=exam.id))
        data, errors = _validate_rubric(request.form, exam, rubric)
        if not errors:
            for field, value in data.items():
                setattr(rubric, field, value)
            db.session.commit()
            flash("Criterion updated.", "success")
            return redirect(url_for("admin.rubrics", exam_id=exam.id))
        flash_errors(errors)
        values = request.form
    else:
        values = {
            "criterion_name": rubric.criterion_name,
            "max_marks": f"{rubric.max_marks:g}",
            "weightage": f"{rubric.weightage:g}",
            "description": rubric.description or "",
        }
    return render_template("admin/rubrics.html", exam=exam, rubric=rubric, values=values)


@bp.route("/rubrics/<int:rubric_id>/delete", methods=["POST"])
def rubric_delete(rubric_id):
    rubric = db.get_or_404(Rubric, rubric_id)
    exam = rubric.exam
    if not _rubric_locked(exam):
        db.session.delete(rubric)
        db.session.commit()
        flash("Criterion removed.", "success")
    return redirect(url_for("admin.rubrics", exam_id=exam.id))


# =============================================================== examiners
@bp.route("/examiners")
def examiners():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    query = ExaminerProfile.query.join(User)
    if q:
        like = f"%{q}%"
        conditions = [
            User.full_name.ilike(like),
            User.email.ilike(like),
            User.username.ilike(like),
            ExaminerProfile.department.ilike(like),
        ]
        if q.isdigit():
            conditions.append(ExaminerProfile.id == int(q))
        query = query.filter(or_(*conditions))
    if status in EXAMINER_STATUSES:
        query = query.filter(ExaminerProfile.status == status)
    return render_template(
        "admin/examiners.html", examiners=query.order_by(User.full_name).all(), q=q, status=status
    )


@bp.route("/examiners/new", methods=["GET", "POST"])
def examiner_new():
    """Admin adds an examiner directly; the account is approved immediately."""
    if request.method == "POST":
        data, errors = services.validate_account_form(request.form, "examiner")
        if not errors:
            user = services.create_account(data, "examiner", examiner_status="Approved")
            flash(f"Examiner {user.full_name} added and approved.", "success")
            return redirect(url_for("admin.examiners"))
        flash_errors(errors)
    return render_template("admin/examiner_form.html", values=request.form)


@bp.route("/examiners/<int:examiner_id>")
def examiner_detail(examiner_id):
    examiner = db.get_or_404(ExaminerProfile, examiner_id)
    students_booked = sum(len(slot.active_bookings) for slot in examiner.slots)
    return render_template(
        "admin/examiner_detail.html", examiner=examiner, students_booked=students_booked
    )


@bp.route("/examiners/<int:examiner_id>/status", methods=["POST"])
def examiner_status(examiner_id):
    """Approve a new registration, deactivate an examiner, or reactivate."""
    examiner = db.get_or_404(ExaminerProfile, examiner_id)
    action = request.form.get("action", "")
    if action in ("approve", "activate") and examiner.status != "Approved":
        examiner.status = "Approved"
        examiner.approved_at = datetime.now()
        flash(f"{examiner.name} is now approved.", "success")
    elif action == "deactivate" and examiner.status != "Deactivated":
        examiner.status = "Deactivated"
        flash(f"{examiner.name} has been deactivated and can no longer use the examiner dashboard.", "success")
    else:
        flash("Nothing to change.", "warning")
    db.session.commit()
    # Go back to the page the button was on (only admin pages are accepted).
    back = request.form.get("back", "")
    return redirect(back if back.startswith("/admin/") else url_for("admin.examiners"))


# =============================================================== students
@bp.route("/students")
def students():
    q = request.args.get("q", "").strip()
    query = StudentProfile.query.join(User)
    if q:
        like = f"%{q}%"
        conditions = [
            User.full_name.ilike(like),
            User.email.ilike(like),
            User.username.ilike(like),
            StudentProfile.roll_number.ilike(like),
            StudentProfile.department.ilike(like),
        ]
        if q.isdigit():
            conditions.append(StudentProfile.id == int(q))
        query = query.filter(or_(*conditions))
    return render_template("admin/students.html", students=query.order_by(User.full_name).all(), q=q)


@bp.route("/students/<int:student_id>")
def student_detail(student_id):
    student = db.get_or_404(StudentProfile, student_id)
    return render_template("admin/student_detail.html", student=student)


@bp.route("/students/<int:student_id>/status", methods=["POST"])
def student_status(student_id):
    student = db.get_or_404(StudentProfile, student_id)
    student.user.active = not student.user.active
    db.session.commit()
    state = "activated" if student.user.active else "deactivated"
    flash(f"{student.name}'s account has been {state}.", "success")
    return redirect(url_for("admin.student_detail", student_id=student.id))


# =============================================================== slots
@bp.route("/slots")
def slots():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    exam_id = parse_int(request.args.get("exam_id"))
    examiner_id = parse_int(request.args.get("examiner_id"))
    on_date = parse_date(request.args.get("date"))

    query = Slot.query.join(Slot.exam).join(Slot.examiner).join(ExaminerProfile.user)
    if q:
        like = f"%{q}%"
        conditions = [Examination.name.ilike(like), User.full_name.ilike(like), Slot.venue.ilike(like)]
        if q.isdigit():
            conditions.append(Slot.id == int(q))
        query = query.filter(or_(*conditions))
    if status in SLOT_STATUSES:
        query = query.filter(Slot.status == status)
    if exam_id:
        query = query.filter(Slot.exam_id == exam_id)
    if examiner_id:
        query = query.filter(Slot.examiner_id == examiner_id)
    if on_date:
        query = query.filter(Slot.date == on_date)

    return render_template(
        "admin/slots.html",
        slots=query.order_by(Slot.date.desc(), Slot.start_time).all(),
        exams=Examination.query.order_by(Examination.name).all(),
        examiners=ExaminerProfile.query.join(User).order_by(User.full_name).all(),
        q=q,
        status=status,
        exam_id=exam_id,
        examiner_id=examiner_id,
        on_date=request.args.get("date", ""),
    )


@bp.route("/slots/<int:slot_id>")
def slot_detail(slot_id):
    slot = db.get_or_404(Slot, slot_id)
    other_examiners = (
        ExaminerProfile.query.join(User)
        .filter(ExaminerProfile.status == "Approved", ExaminerProfile.id != slot.examiner_id)
        .order_by(User.full_name)
        .all()
    )
    return render_template("admin/slot_detail.html", slot=slot, other_examiners=other_examiners)


@bp.route("/slots/<int:slot_id>/examiner", methods=["POST"])
def slot_change_examiner(slot_id):
    """Change the assigned examiner in exceptional situations."""
    slot = db.get_or_404(Slot, slot_id)
    new_examiner = db.session.get(ExaminerProfile, parse_int(request.form.get("examiner_id")) or 0)
    if new_examiner is None:
        flash("Choose an examiner.", "danger")
    else:
        ok, message = services.change_slot_examiner(slot, new_examiner)
        flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.slot_detail", slot_id=slot.id))


@bp.route("/slots/<int:slot_id>/cancel", methods=["POST"])
def slot_cancel(slot_id):
    slot = db.get_or_404(Slot, slot_id)
    ok, message = services.cancel_slot(slot)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.slot_detail", slot_id=slot.id))


# =============================================================== bookings
@bp.route("/bookings")
def bookings():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "")
    exam_id = parse_int(request.args.get("exam_id"))

    query = (
        Booking.query.join(Booking.student)
        .join(StudentProfile.user)
        .join(Booking.slot)
        .join(Slot.exam)
    )
    if q:
        like = f"%{q}%"
        conditions = [
            User.full_name.ilike(like),
            StudentProfile.roll_number.ilike(like),
            Examination.name.ilike(like),
        ]
        if q.isdigit():
            conditions.append(Booking.id == int(q))
        query = query.filter(or_(*conditions))
    if status in BOOKING_STATUSES:
        query = query.filter(Booking.status == status)
    if exam_id:
        query = query.filter(Slot.exam_id == exam_id)

    return render_template(
        "admin/bookings.html",
        bookings=query.order_by(Booking.booking_date.desc()).all(),
        exams=Examination.query.order_by(Examination.name).all(),
        q=q,
        status=status,
        exam_id=exam_id,
    )


@bp.route("/bookings/<int:booking_id>")
def booking_detail(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    # Slots the booking could be moved to: same examination, seats available.
    target_slots = [
        slot
        for slot in booking.slot.exam.slots
        if slot.id != booking.slot_id and slot.status == "Available"
    ]
    return render_template("admin/booking_detail.html", booking=booking, target_slots=target_slots)


@bp.route("/bookings/<int:booking_id>/reschedule", methods=["POST"])
def booking_reschedule(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    new_slot = db.session.get(Slot, parse_int(request.form.get("slot_id")) or 0)
    if new_slot is None:
        flash("Choose the new slot.", "danger")
    else:
        ok, message = services.reschedule_booking(booking, new_slot)
        flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.booking_detail", booking_id=booking.id))


@bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
def booking_cancel(booking_id):
    booking = db.get_or_404(Booking, booking_id)
    ok, message = services.cancel_booking(booking, by_admin=True)
    flash(message, "success" if ok else "danger")
    return redirect(url_for("admin.booking_detail", booking_id=booking.id))


# =============================================================== search
@bp.route("/search")
def search():
    """Search students, examiners, examinations and bookings by name or ID."""
    q = request.args.get("q", "").strip()
    results = {"students": [], "examiners": [], "exams": [], "bookings": [], "courses": []}
    if q:
        like = f"%{q}%"
        number = int(q) if q.isdigit() else None

        def with_id(conditions, id_column):
            return or_(*conditions, id_column == number) if number else or_(*conditions)

        results["students"] = (
            StudentProfile.query.join(User)
            .filter(with_id(
                [User.full_name.ilike(like), User.email.ilike(like), StudentProfile.roll_number.ilike(like)],
                StudentProfile.id,
            ))
            .order_by(User.full_name).limit(25).all()
        )
        results["examiners"] = (
            ExaminerProfile.query.join(User)
            .filter(with_id(
                [User.full_name.ilike(like), User.email.ilike(like), ExaminerProfile.department.ilike(like)],
                ExaminerProfile.id,
            ))
            .order_by(User.full_name).limit(25).all()
        )
        results["exams"] = (
            Examination.query.join(Course)
            .filter(with_id(
                [Examination.name.ilike(like), Course.name.ilike(like), Course.code.ilike(like)],
                Examination.id,
            ))
            .order_by(Examination.name).limit(25).all()
        )
        results["courses"] = (
            Course.query.filter(with_id([Course.name.ilike(like), Course.code.ilike(like)], Course.id))
            .order_by(Course.code).limit(25).all()
        )
        results["bookings"] = (
            Booking.query.join(Booking.student).join(StudentProfile.user)
            .join(Booking.slot).join(Slot.exam)
            .filter(with_id(
                [User.full_name.ilike(like), StudentProfile.roll_number.ilike(like), Examination.name.ilike(like)],
                Booking.id,
            ))
            .order_by(Booking.booking_date.desc()).limit(25).all()
        )
    total = sum(len(rows) for rows in results.values())
    return render_template("admin/search.html", q=q, results=results, total=total)


# =============================================================== statistics
@bp.route("/stats")
def stats():
    """Numbers for the charts. The charts themselves are drawn in the
    template with plain HTML and CSS, so no JavaScript is involved."""
    exam_status = [
        {"label": status, "count": Examination.query.filter_by(status=status).count()}
        for status in EXAM_STATUSES
    ]
    booking_status = [
        {"label": status, "count": Booking.query.filter_by(status=status).count()}
        for status in BOOKING_STATUSES
    ]

    # Seats filled and evaluation progress per examination
    exam_rows = []
    for exam in Examination.query.order_by(Examination.name).all():
        if not exam.slots:
            continue
        exam_rows.append({
            "exam": exam,
            "capacity": exam.total_capacity,
            "booked": exam.active_booking_count,
            "evaluated": exam.evaluated_count,
        })

    # Examiner workload
    examiner_rows = []
    for examiner in ExaminerProfile.query.filter_by(status="Approved").all():
        live_slots = [slot for slot in examiner.slots if slot.status != "Cancelled"]
        students = sum(len(slot.active_bookings) for slot in live_slots)
        pending = sum(
            1 for slot in live_slots for booking in slot.bookings
            if booking.status == "Booked" and slot.exam.evaluation_open
        )
        examiner_rows.append(
            {"examiner": examiner, "slots": len(live_slots), "students": students, "pending": pending}
        )
    examiner_rows.sort(key=lambda row: (-row["students"], row["examiner"].name))

    # Bookings made per day over the last 14 days
    first_day = date.today() - timedelta(days=13)
    per_day = dict(
        db.session.query(func.date(Booking.booking_date), func.count(Booking.id))
        .filter(Booking.booking_date >= datetime.combine(first_day, datetime.min.time()))
        .group_by(func.date(Booking.booking_date))
        .all()
    )
    trend = []
    for offset in range(14):
        day = first_day + timedelta(days=offset)
        trend.append({"day": day, "count": per_day.get(day.isoformat(), 0)})

    return render_template(
        "admin/stats.html",
        exam_status=exam_status,
        booking_status=booking_status,
        exam_rows=exam_rows,
        examiner_rows=examiner_rows,
        trend=trend,
        trend_max=max((point["count"] for point in trend), default=0),
        examiner_max=max((row["students"] for row in examiner_rows), default=0),
        exam_status_max=max((row["count"] for row in exam_status), default=0),
        booking_total=sum(row["count"] for row in booking_status),
    )
