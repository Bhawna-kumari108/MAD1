"""Database models for the Examination Management Portal.

Every table is created programmatically by ``db.create_all()`` (called in
``application/__init__.py``). Nothing is created by hand.

Relationships at a glance
    User 1--1 ExaminerProfile / StudentProfile
    Course 1--N Examination 1--N Rubric
    Examination N--M ExaminerProfile      (exam_examiners: who is assigned)
    Examination 1--N Slot N--1 ExaminerProfile
    Slot 1--N Booking N--1 StudentProfile
    Booking 1--1 Evaluation 1--N EvaluationScore N--1 Rubric
    Booking 1--N BookingLog                (complete history of a booking)
"""
from datetime import date, datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db

# Allowed values for the "status" / "type" columns. Keeping them in one place
# lets controllers and templates share the same lists.
ROLES = ("admin", "examiner", "student")
COURSE_STATUSES = ("Active", "Inactive")
EXAM_TYPES = ("Viva", "Practical", "Project Demo", "Assessment")
EXAM_STATUSES = ("Draft", "Slot Creation", "Booking Open", "Closed", "Completed")
SLOT_STATUSES = ("Available", "Full", "Cancelled", "Completed")
BOOKING_STATUSES = ("Booked", "Cancelled", "Completed")
EXAMINER_STATUSES = ("Pending", "Approved", "Deactivated")


def _window_state(switched_on, start, end):
    """Describe a date window: 'off', 'upcoming', 'open' or 'ended'.

    A window is usable only when the admin has switched it on (through the
    examination status) AND today's date lies inside the configured dates.
    """
    if not switched_on:
        return "off"
    today = date.today()
    if today < start:
        return "upcoming"
    if today > end:
        return "ended"
    return "open"


# Association table: which examiners are assigned to which examination.
exam_examiners = db.Table(
    "exam_examiners",
    db.Column("exam_id", db.Integer, db.ForeignKey("examinations.id"), primary_key=True),
    db.Column("examiner_id", db.Integer, db.ForeignKey("examiner_profiles.id"), primary_key=True),
    db.Column("assigned_at", db.DateTime, nullable=False, default=datetime.now),
)


class User(UserMixin, db.Model):
    """Login account shared by all three roles."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(100), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # admin / examiner / student
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    examiner_profile = db.relationship(
        "ExaminerProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    student_profile = db.relationship(
        "StudentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )

    @property
    def is_active(self):
        """Flask-Login refuses to log in users whose is_active is False."""
        return self.active

    def set_password(self, password):
        # Passwords are never stored in plain text.
        self.password_hash = generate_password_hash(password, method="pbkdf2:sha256")

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class ExaminerProfile(db.Model):
    """Faculty member who conducts examinations. Needs admin approval."""

    __tablename__ = "examiner_profiles"

    id = db.Column(db.Integer, primary_key=True)  # Examiner ID
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    department = db.Column(db.String(100), nullable=False)
    designation = db.Column(db.String(100))
    phone = db.Column(db.String(20))
    status = db.Column(db.String(20), nullable=False, default="Pending")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    approved_at = db.Column(db.DateTime)

    user = db.relationship("User", back_populates="examiner_profile")
    exams = db.relationship("Examination", secondary=exam_examiners, back_populates="examiners")
    slots = db.relationship("Slot", back_populates="examiner", order_by="Slot.date, Slot.start_time")

    @property
    def name(self):
        return self.user.full_name

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.user.full_name,
            "username": self.user.username,
            "email": self.user.email,
            "phone": self.phone,
            "department": self.department,
            "designation": self.designation,
            "status": self.status,
            "assigned_exam_ids": [exam.id for exam in self.exams],
            "slot_count": len(self.slots),
        }


class StudentProfile(db.Model):
    """Student who books examination slots."""

    __tablename__ = "student_profiles"

    id = db.Column(db.Integer, primary_key=True)  # Student ID
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    roll_number = db.Column(db.String(30), unique=True, nullable=False, index=True)
    department = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    user = db.relationship("User", back_populates="student_profile")
    bookings = db.relationship(
        "Booking", back_populates="student", order_by="Booking.booking_date.desc()"
    )

    @property
    def name(self):
        return self.user.full_name

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.user.full_name,
            "username": self.user.username,
            "email": self.user.email,
            "roll_number": self.roll_number,
            "department": self.department,
            "phone": self.phone,
            "active": self.user.active,
            "booking_count": len(self.bookings),
        }


class Course(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text)
    credits = db.Column(db.Integer)
    status = db.Column(db.String(20), nullable=False, default="Active")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    exams = db.relationship("Examination", back_populates="course")

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "name": self.name,
            "description": self.description,
            "credits": self.credits,
            "status": self.status,
            "exam_count": len(self.exams),
        }


class Examination(db.Model):
    __tablename__ = "examinations"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    exam_type = db.Column(db.String(30), nullable=False)
    duration_minutes = db.Column(db.Integer, nullable=False)
    max_marks = db.Column(db.Float, nullable=False)
    # Timeline configured by the admin
    slot_creation_start = db.Column(db.Date, nullable=False)
    slot_creation_end = db.Column(db.Date, nullable=False)
    booking_start = db.Column(db.Date, nullable=False)
    booking_end = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="Draft")
    instructions = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    course = db.relationship("Course", back_populates="exams")
    rubrics = db.relationship(
        "Rubric", back_populates="exam", cascade="all, delete-orphan", order_by="Rubric.id"
    )
    slots = db.relationship(
        "Slot", back_populates="exam", cascade="all, delete-orphan",
        order_by="Slot.date, Slot.start_time",
    )
    examiners = db.relationship("ExaminerProfile", secondary=exam_examiners, back_populates="exams")

    # ---- timeline rules -------------------------------------------------
    def slot_creation_state(self):
        return _window_state(
            self.status == "Slot Creation", self.slot_creation_start, self.slot_creation_end
        )

    def booking_state(self):
        return _window_state(self.status == "Booking Open", self.booking_start, self.booking_end)

    @property
    def slot_creation_open(self):
        """Examiners may create slots only when this is True."""
        return self.slot_creation_state() == "open"

    @property
    def booking_open(self):
        """Students may book or cancel only when this is True."""
        return self.booking_state() == "open"

    @property
    def evaluation_open(self):
        """Examiners evaluate after the admin has closed booking."""
        return self.status in ("Closed", "Completed")

    @property
    def results_published(self):
        """Students see marks and remarks once the examination is Completed."""
        return self.status == "Completed"

    # ---- rubric helpers -------------------------------------------------
    @property
    def rubric_weight_total(self):
        return round(sum(rubric.weightage for rubric in self.rubrics), 2)

    @property
    def rubric_ready(self):
        """Evaluation needs at least one criterion and weightages adding to 100%."""
        return bool(self.rubrics) and abs(self.rubric_weight_total - 100) < 0.01

    # ---- counting helpers used by dashboards ----------------------------
    @property
    def bookings(self):
        return [booking for slot in self.slots for booking in slot.bookings]

    @property
    def active_booking_count(self):
        return sum(1 for booking in self.bookings if booking.status != "Cancelled")

    @property
    def evaluated_count(self):
        return sum(1 for booking in self.bookings if booking.status == "Completed")

    @property
    def pending_evaluation_count(self):
        return sum(1 for booking in self.bookings if booking.status == "Booked")

    @property
    def total_capacity(self):
        return sum(slot.capacity for slot in self.slots if slot.status != "Cancelled")

    @property
    def seats_left(self):
        return sum(slot.available_seats for slot in self.slots if slot.status == "Available")

    def to_dict(self, include_rubrics=False):
        data = {
            "id": self.id,
            "name": self.name,
            "course": {"id": self.course.id, "code": self.course.code, "name": self.course.name},
            "exam_type": self.exam_type,
            "duration_minutes": self.duration_minutes,
            "max_marks": self.max_marks,
            "slot_creation_start": self.slot_creation_start.isoformat(),
            "slot_creation_end": self.slot_creation_end.isoformat(),
            "booking_start": self.booking_start.isoformat(),
            "booking_end": self.booking_end.isoformat(),
            "status": self.status,
            "booking_open_now": self.booking_open,
            "slot_count": len(self.slots),
            "seats_left": self.seats_left,
        }
        if include_rubrics:
            data["instructions"] = self.instructions
            data["rubrics"] = [rubric.to_dict() for rubric in self.rubrics]
            data["examiners"] = [
                {"id": examiner.id, "name": examiner.name} for examiner in self.examiners
            ]
        return data


class Rubric(db.Model):
    """One evaluation criterion of an examination."""

    __tablename__ = "rubrics"

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey("examinations.id"), nullable=False)
    criterion_name = db.Column(db.String(120), nullable=False)
    max_marks = db.Column(db.Float, nullable=False)  # the criterion is scored out of this
    weightage = db.Column(db.Float, nullable=False)  # % share in the final marks
    description = db.Column(db.Text)

    exam = db.relationship("Examination", back_populates="rubrics")

    def to_dict(self):
        return {
            "id": self.id,
            "criterion_name": self.criterion_name,
            "max_marks": self.max_marks,
            "weightage": self.weightage,
            "description": self.description,
        }


class Slot(db.Model):
    """A time slot created by an examiner for one examination."""

    __tablename__ = "slots"
    __table_args__ = (
        # Database-level safety net against overbooking.
        db.CheckConstraint("capacity > 0", name="ck_slot_capacity_positive"),
        db.CheckConstraint(
            "available_seats >= 0 AND available_seats <= capacity", name="ck_slot_seat_range"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    exam_id = db.Column(db.Integer, db.ForeignKey("examinations.id"), nullable=False)
    examiner_id = db.Column(db.Integer, db.ForeignKey("examiner_profiles.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    capacity = db.Column(db.Integer, nullable=False)
    available_seats = db.Column(db.Integer, nullable=False)
    venue = db.Column(db.String(120))
    status = db.Column(db.String(20), nullable=False, default="Available")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    exam = db.relationship("Examination", back_populates="slots")
    examiner = db.relationship("ExaminerProfile", back_populates="slots")
    bookings = db.relationship(
        "Booking", back_populates="slot", cascade="all, delete-orphan", order_by="Booking.id"
    )

    @property
    def start_datetime(self):
        return datetime.combine(self.date, self.start_time)

    @property
    def booked_count(self):
        return self.capacity - self.available_seats

    @property
    def active_bookings(self):
        return [booking for booking in self.bookings if booking.status != "Cancelled"]

    @property
    def is_editable(self):
        """The examiner may update or remove a slot only before booking
        starts: the examination is still in the 'Slot Creation' stage and
        nobody has ever booked the slot."""
        return self.exam.status == "Slot Creation" and self.status == "Available" and not self.bookings

    def to_dict(self):
        return {
            "id": self.id,
            "exam_id": self.exam_id,
            "exam_name": self.exam.name,
            "examiner": {"id": self.examiner.id, "name": self.examiner.name},
            "date": self.date.isoformat(),
            "start_time": self.start_time.strftime("%H:%M"),
            "end_time": self.end_time.strftime("%H:%M"),
            "venue": self.venue,
            "capacity": self.capacity,
            "available_seats": self.available_seats,
            "status": self.status,
        }


class Booking(db.Model):
    """A student's booking of one slot. Rows are never deleted, so the table
    is also the student's complete booking history."""

    __tablename__ = "bookings"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student_profiles.id"), nullable=False)
    slot_id = db.Column(db.Integer, db.ForeignKey("slots.id"), nullable=False)
    booking_date = db.Column(db.DateTime, nullable=False, default=datetime.now)
    status = db.Column(db.String(20), nullable=False, default="Booked")
    cancelled_at = db.Column(db.DateTime)

    student = db.relationship("StudentProfile", back_populates="bookings")
    slot = db.relationship("Slot", back_populates="bookings")
    evaluation = db.relationship(
        "Evaluation", back_populates="booking", uselist=False, cascade="all, delete-orphan"
    )
    logs = db.relationship(
        "BookingLog", back_populates="booking", cascade="all, delete-orphan",
        order_by="BookingLog.id",
    )

    @property
    def exam(self):
        return self.slot.exam

    @property
    def result_visible(self):
        """True when the student is allowed to see the marks and remarks."""
        return self.evaluation is not None and self.slot.exam.results_published

    def to_dict(self):
        data = {
            "id": self.id,
            "status": self.status,
            "booking_date": self.booking_date.isoformat(timespec="seconds"),
            "student": {
                "id": self.student.id,
                "name": self.student.name,
                "roll_number": self.student.roll_number,
            },
            "exam": {"id": self.slot.exam.id, "name": self.slot.exam.name},
            "slot": self.slot.to_dict(),
        }
        if self.result_visible:
            data["result"] = {
                "total_marks": self.evaluation.total_marks,
                "max_marks": self.slot.exam.max_marks,
                "absent": self.evaluation.is_absent,
                "remarks": self.evaluation.remarks,
            }
        return data


class Evaluation(db.Model):
    """Marks and remarks submitted by the examiner for one booking."""

    __tablename__ = "evaluations"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), unique=True, nullable=False)
    examiner_id = db.Column(db.Integer, db.ForeignKey("examiner_profiles.id"), nullable=False)
    is_absent = db.Column(db.Boolean, nullable=False, default=False)
    total_marks = db.Column(db.Float, nullable=False, default=0)
    remarks = db.Column(db.Text)
    evaluated_at = db.Column(db.DateTime, nullable=False, default=datetime.now)
    updated_at = db.Column(db.DateTime)

    booking = db.relationship("Booking", back_populates="evaluation")
    examiner = db.relationship("ExaminerProfile")
    scores = db.relationship(
        "EvaluationScore", back_populates="evaluation", cascade="all, delete-orphan",
        order_by="EvaluationScore.rubric_id",
    )

    @property
    def percentage(self):
        max_marks = self.booking.slot.exam.max_marks
        return round(self.total_marks / max_marks * 100, 1) if max_marks else 0

    def score_for(self, rubric_id):
        for score in self.scores:
            if score.rubric_id == rubric_id:
                return score.marks
        return None


class EvaluationScore(db.Model):
    """Marks awarded for one rubric criterion inside an evaluation."""

    __tablename__ = "evaluation_scores"
    __table_args__ = (
        db.UniqueConstraint("evaluation_id", "rubric_id", name="uq_score_per_criterion"),
    )

    id = db.Column(db.Integer, primary_key=True)
    evaluation_id = db.Column(db.Integer, db.ForeignKey("evaluations.id"), nullable=False)
    rubric_id = db.Column(db.Integer, db.ForeignKey("rubrics.id"), nullable=False)
    marks = db.Column(db.Float, nullable=False, default=0)

    evaluation = db.relationship("Evaluation", back_populates="scores")
    rubric = db.relationship("Rubric")


class BookingLog(db.Model):
    """Audit trail: every change made to a booking (booked, cancelled,
    rescheduled, examiner changed, evaluated) is recorded here."""

    __tablename__ = "booking_logs"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=False)
    action = db.Column(db.String(40), nullable=False)
    details = db.Column(db.Text)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    booking = db.relationship("Booking", back_populates="logs")
    actor = db.relationship("User")
