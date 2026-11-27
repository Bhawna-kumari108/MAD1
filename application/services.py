"""Business rules of the portal.

The controllers stay thin: anything that changes bookings, seats or the
examination status goes through a function in this file, so each rule
(no overbooking, no duplicate booking, booking window, ...) lives in exactly
one place.

Most functions return ``(ok, message)`` so the caller can flash the message.
"""
from datetime import datetime

from flask_login import current_user
from sqlalchemy import update

from .extensions import db
from .models import (
    Booking,
    BookingLog,
    Evaluation,
    EvaluationScore,
    ExaminerProfile,
    Slot,
    StudentProfile,
    User,
)
from .utils import EMAIL_RE, PHONE_RE, ROLL_RE, USERNAME_RE, fmt_date, fmt_time


# ------------------------------------------------------------------ accounts
def validate_account_form(form, role):
    """Validate the sign-up form used by students, examiners and by the admin
    when adding an examiner. Returns (cleaned_data, list_of_errors)."""
    data = {
        "full_name": form.get("full_name", "").strip(),
        "username": form.get("username", "").strip().lower(),
        "email": form.get("email", "").strip().lower(),
        "phone": form.get("phone", "").strip(),
        "department": form.get("department", "").strip(),
        "designation": form.get("designation", "").strip(),
        "roll_number": form.get("roll_number", "").strip().upper(),
        "password": form.get("password", ""),
    }
    errors = []

    if not 2 <= len(data["full_name"]) <= 100:
        errors.append("Full name must be between 2 and 100 characters.")
    if not USERNAME_RE.match(data["username"]):
        errors.append("Username must be 3-30 characters: letters, digits, dot or underscore.")
    elif User.query.filter_by(username=data["username"]).first():
        errors.append("That username is already taken.")
    if not EMAIL_RE.match(data["email"]) or len(data["email"]) > 120:
        errors.append("Enter a valid email address.")
    elif User.query.filter_by(email=data["email"]).first():
        errors.append("An account with that email already exists.")
    if data["phone"] and not PHONE_RE.match(data["phone"]):
        errors.append("Enter a valid phone number (7-15 digits).")
    if not 2 <= len(data["department"]) <= 100:
        errors.append("Department is required.")
    if len(data["password"]) < 6:
        errors.append("Password must be at least 6 characters long.")
    elif data["password"] != form.get("confirm_password", ""):
        errors.append("The two passwords do not match.")

    if role == "student":
        if not ROLL_RE.match(data["roll_number"]):
            errors.append("Roll number must be 3-30 characters (letters, digits, - or /).")
        elif StudentProfile.query.filter_by(roll_number=data["roll_number"]).first():
            errors.append("That roll number is already registered.")
    elif len(data["designation"]) > 100:
        errors.append("Designation is too long.")

    return data, errors


def create_account(data, role, examiner_status="Pending"):
    """Insert a User together with the matching profile row."""
    user = User(
        username=data["username"], email=data["email"], full_name=data["full_name"], role=role
    )
    user.set_password(data["password"])
    if role == "student":
        user.student_profile = StudentProfile(
            roll_number=data["roll_number"], department=data["department"], phone=data["phone"]
        )
    else:
        user.examiner_profile = ExaminerProfile(
            department=data["department"],
            designation=data["designation"],
            phone=data["phone"],
            status=examiner_status,
            approved_at=datetime.now() if examiner_status == "Approved" else None,
        )
    db.session.add(user)
    db.session.commit()
    return user


# ------------------------------------------------------------------ helpers
def describe_slot(slot):
    return (
        f"slot #{slot.id} on {fmt_date(slot.date)}, {fmt_time(slot.start_time)}-"
        f"{fmt_time(slot.end_time)} with {slot.examiner.name}"
    )


def add_log(booking, action, details=""):
    """Record one line of booking history."""
    actor_id = current_user.id if current_user and current_user.is_authenticated else None
    db.session.add(BookingLog(booking=booking, action=action, details=details, actor_id=actor_id))


def times_overlap(start_a, end_a, start_b, end_b):
    return start_a < end_b and start_b < end_a


def examiner_clash(examiner_id, on_date, start, end, ignore_slot_id=None):
    """Return a slot of this examiner that overlaps the given time, if any."""
    same_day = Slot.query.filter(
        Slot.examiner_id == examiner_id, Slot.date == on_date, Slot.status != "Cancelled"
    ).all()
    for other in same_day:
        if other.id != ignore_slot_id and times_overlap(start, end, other.start_time, other.end_time):
            return other
    return None


def student_clash(student_id, slot, ignore_booking_id=None):
    """Return a booked slot of this student that overlaps ``slot``, if any."""
    same_day = (
        Booking.query.join(Slot)
        .filter(Booking.student_id == student_id, Booking.status == "Booked", Slot.date == slot.date)
        .all()
    )
    for booking in same_day:
        if booking.id == ignore_booking_id or booking.slot_id == slot.id:
            continue
        other = booking.slot
        if times_overlap(slot.start_time, slot.end_time, other.start_time, other.end_time):
            return booking
    return None


def active_booking_for_exam(student_id, exam_id):
    """A student may hold only one live booking per examination."""
    return (
        Booking.query.join(Slot)
        .filter(
            Booking.student_id == student_id,
            Slot.exam_id == exam_id,
            Booking.status.in_(("Booked", "Completed")),
        )
        .first()
    )


# ------------------------------------------------------------------ seats
def take_seat(slot):
    """Reserve one seat. Returns False when the slot has no seat left.

    The check and the decrement happen in ONE SQL statement
    (UPDATE ... WHERE available_seats > 0), so two students who click "Book"
    at the same moment can never both get the last seat.
    """
    result = db.session.execute(
        update(Slot)
        .where(Slot.id == slot.id, Slot.available_seats > 0, Slot.status == "Available")
        .values(available_seats=Slot.available_seats - 1)
    )
    if result.rowcount != 1:
        return False
    db.session.refresh(slot)
    sync_slot_status(slot)  # becomes "Full" automatically at zero seats
    return True


def release_seat(slot):
    """Give a seat back when a booking is cancelled or moved elsewhere."""
    if slot.available_seats < slot.capacity:
        slot.available_seats += 1
    sync_slot_status(slot)


def sync_slot_status(slot):
    """Derive the slot status from its seats, its bookings and the exam state.

    Available -> seats left          Full      -> capacity reached
    Completed -> everyone evaluated, or the examination is completed
    Cancelled -> set only by the admin and never changed automatically
    """
    if slot.status == "Cancelled":
        return
    statuses = [booking.status for booking in slot.bookings]
    everyone_evaluated = "Completed" in statuses and "Booked" not in statuses
    if slot.exam.status == "Completed" or (slot.exam.evaluation_open and everyone_evaluated):
        slot.status = "Completed"
    elif slot.available_seats <= 0:
        slot.status = "Full"
    else:
        slot.status = "Available"


# ------------------------------------------------------------------ bookings
def book_slot(student, slot):
    """Student books a slot. All the booking rules are checked here."""
    exam = slot.exam
    if exam.course.status != "Active":
        return False, "This course is not active."
    if not exam.booking_open:
        return False, "Booking is not open for this examination."
    if slot.status != "Available" or slot.available_seats <= 0:
        return False, "This slot is no longer available."
    if slot.start_datetime <= datetime.now():
        return False, "This slot has already started."
    if active_booking_for_exam(student.id, exam.id):
        return False, "You already have a booking for this examination."
    clash = student_clash(student.id, slot)
    if clash:
        return False, (
            f"This slot overlaps with your booking for {clash.slot.exam.name} "
            f"({fmt_time(clash.slot.start_time)}-{fmt_time(clash.slot.end_time)})."
        )
    if not take_seat(slot):
        return False, "Sorry, the last seat in this slot was just taken."

    booking = Booking(student_id=student.id, slot_id=slot.id, status="Booked")
    db.session.add(booking)
    add_log(booking, "Booked", f"Booked {describe_slot(slot)}.")
    db.session.commit()
    return True, f"Slot booked for {exam.name} on {fmt_date(slot.date)} at {fmt_time(slot.start_time)}."


def cancel_booking(booking, by_admin=False, reason=""):
    """Cancel a booking and free its seat.

    Students may cancel only while the booking window is open (that is,
    before the booking deadline). The admin may cancel any live booking.
    """
    if booking.status != "Booked":
        return False, "Only a booked slot can be cancelled."
    if not by_admin and not booking.slot.exam.booking_open:
        return False, "The booking deadline has passed, so this booking can no longer be cancelled."

    booking.status = "Cancelled"
    booking.cancelled_at = datetime.now()
    release_seat(booking.slot)
    who = "the administrator" if by_admin else "the student"
    add_log(booking, "Cancelled", f"Cancelled by {who}. {reason}".strip())
    db.session.commit()
    return True, "The booking has been cancelled."


def reschedule_booking(booking, new_slot):
    """Admin moves a booking to another slot of the same examination."""
    old_slot = booking.slot
    if booking.status != "Booked":
        return False, "Only a booked (not cancelled or evaluated) booking can be rescheduled."
    if new_slot.exam_id != old_slot.exam_id:
        return False, "The new slot must belong to the same examination."
    if new_slot.id == old_slot.id:
        return False, "The student is already booked in that slot."
    clash = student_clash(booking.student_id, new_slot, ignore_booking_id=booking.id)
    if clash:
        return False, f"The student has another booking at that time ({clash.slot.exam.name})."
    if not take_seat(new_slot):
        return False, "The selected slot has no seats available."

    old_description = describe_slot(old_slot)
    booking.slot = new_slot
    db.session.flush()
    release_seat(old_slot)
    add_log(booking, "Rescheduled", f"Moved from {old_description} to {describe_slot(new_slot)}.")
    db.session.commit()
    return True, f"Booking #{booking.id} has been moved to slot #{new_slot.id}."


def change_slot_examiner(slot, new_examiner):
    """Admin hands a slot over to a different examiner."""
    if slot.status in ("Cancelled", "Completed"):
        return False, f"A {slot.status.lower()} slot cannot be reassigned."
    if new_examiner.status != "Approved":
        return False, "Only an approved examiner can be assigned."
    if new_examiner.id == slot.examiner_id:
        return False, "That examiner is already assigned to this slot."
    clash = examiner_clash(new_examiner.id, slot.date, slot.start_time, slot.end_time, slot.id)
    if clash:
        return False, (
            f"{new_examiner.name} already has slot #{clash.id} at that time ({clash.exam.name})."
        )

    old_name = slot.examiner.name
    slot.examiner = new_examiner
    if new_examiner not in slot.exam.examiners:
        slot.exam.examiners.append(new_examiner)  # also assign them to the examination
    for booking in slot.active_bookings:
        add_log(booking, "Examiner Changed", f"Examiner changed from {old_name} to {new_examiner.name}.")
    db.session.commit()
    return True, f"Slot #{slot.id} is now assigned to {new_examiner.name}."


def cancel_slot(slot):
    """Admin cancels a whole slot; every live booking in it is cancelled."""
    if slot.status in ("Cancelled", "Completed"):
        return False, f"This slot is already {slot.status.lower()}."
    if any(booking.status == "Completed" for booking in slot.bookings):
        return False, "This slot has evaluated students and cannot be cancelled."
    cancelled = 0
    for booking in slot.bookings:
        if booking.status == "Booked":
            booking.status = "Cancelled"
            booking.cancelled_at = datetime.now()
            add_log(booking, "Cancelled", "The slot was cancelled by the administrator.")
            cancelled += 1
    slot.available_seats = slot.capacity
    slot.status = "Cancelled"
    db.session.commit()
    return True, f"Slot #{slot.id} cancelled. {cancelled} booking(s) were cancelled with it."


# ------------------------------------------------------------------ exam status
# action -> (statuses the action is allowed from, new status)
EXAM_TRANSITIONS = {
    "open_slot_creation": (("Draft", "Closed"), "Slot Creation"),
    "close_slot_creation": (("Slot Creation",), "Closed"),
    "open_booking": (("Slot Creation", "Closed"), "Booking Open"),
    "close_booking": (("Booking Open",), "Closed"),
    "complete": (("Closed",), "Completed"),
    "reopen": (("Completed",), "Closed"),
}


def change_exam_status(exam, action):
    """Admin opens/closes slot creation and booking, or publishes results."""
    if action not in EXAM_TRANSITIONS:
        return False, "Unknown action."
    allowed_from, new_status = EXAM_TRANSITIONS[action]
    if exam.status not in allowed_from:
        return False, f"That action is not available while the examination is '{exam.status}'."
    if action == "open_slot_creation" and not exam.examiners:
        return False, "Assign at least one examiner before opening slot creation."
    if action == "open_booking" and not any(slot.status == "Available" for slot in exam.slots):
        return False, "Booking cannot be opened yet: there are no available slots."

    exam.status = new_status
    for slot in exam.slots:
        sync_slot_status(slot)
    db.session.commit()

    messages = {
        "open_slot_creation": "Slot creation is now open for the assigned examiners.",
        "close_slot_creation": "Slot creation has been closed.",
        "open_booking": "Slot booking is now open for students.",
        "close_booking": "Slot booking has been closed. Examiners can now evaluate students.",
        "complete": "Examination marked as completed. Results are now published to students.",
        "reopen": "Examination reopened. Results are hidden from students again.",
    }
    return True, messages[action]


# ------------------------------------------------------------------ evaluation
def compute_total(exam, marks_by_rubric):
    """Weighted final marks.

    Each criterion is scored out of its own maximum and contributes its
    weightage (%) to the examination's maximum marks:

        total = sum( marks / criterion_max * weightage / 100 ) * exam.max_marks
    """
    fraction = 0.0
    for rubric in exam.rubrics:
        fraction += (marks_by_rubric.get(rubric.id, 0) / rubric.max_marks) * (rubric.weightage / 100)
    return round(fraction * exam.max_marks, 2)


def save_evaluation(booking, examiner, marks_by_rubric, remarks, is_absent):
    """Create or update the evaluation of one booking."""
    exam = booking.slot.exam
    if is_absent:
        marks_by_rubric = {rubric.id: 0.0 for rubric in exam.rubrics}

    evaluation = booking.evaluation
    is_new = evaluation is None
    if is_new:
        evaluation = Evaluation(booking=booking, examiner_id=examiner.id)
        db.session.add(evaluation)
    else:
        evaluation.updated_at = datetime.now()

    evaluation.is_absent = is_absent
    evaluation.remarks = remarks
    evaluation.total_marks = compute_total(exam, marks_by_rubric)

    existing = {score.rubric_id: score for score in evaluation.scores}
    for rubric in exam.rubrics:
        if rubric.id in existing:
            existing[rubric.id].marks = marks_by_rubric[rubric.id]
        else:
            evaluation.scores.append(
                EvaluationScore(rubric_id=rubric.id, marks=marks_by_rubric[rubric.id])
            )

    booking.status = "Completed"
    add_log(
        booking,
        "Evaluated" if is_new else "Evaluation Updated",
        f"Evaluation recorded by {examiner.name}.",
    )
    sync_slot_status(booking.slot)
    db.session.commit()
    return evaluation
