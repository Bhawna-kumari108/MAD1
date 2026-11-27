"""Load demo data so every screen of the portal has something to show.

    python seed.py            load the demo data into an empty database
    python seed.py --reset    wipe the database first, then load the demo data

All dates are calculated from today's date, so the demo always contains one
examination in every stage (Draft, Slot Creation, Booking Open, Closed,
Completed) no matter when the script is run.
"""
import sys
from datetime import date, datetime, time, timedelta

from application import create_app, ensure_admin, services
from application.extensions import db
from application.models import (
    Booking,
    BookingLog,
    Course,
    Evaluation,
    EvaluationScore,
    Examination,
    Rubric,
    Slot,
    User,
)

TODAY = date.today()
NOW = datetime.now().replace(microsecond=0)


def day(offset):
    """A date relative to today, e.g. day(-2) is the day before yesterday."""
    return TODAY + timedelta(days=offset)


def at(offset, hour, minute=0):
    """A date and time relative to today."""
    return datetime.combine(day(offset), time(hour, minute))


def make_user(role, username, full_name, department, password, **extra):
    data = {
        "username": username,
        "email": f"{username}@example.edu",
        "full_name": full_name,
        "department": department,
        "password": password,
        "phone": extra.get("phone", ""),
        "designation": extra.get("designation", ""),
        "roll_number": extra.get("roll_number", ""),
    }
    user = services.create_account(data, role, examiner_status=extra.get("status", "Approved"))
    return user.student_profile if role == "student" else user.examiner_profile


def make_exam(course, name, exam_type, duration, max_marks, status, timeline, rubrics, examiners,
              instructions=""):
    exam = Examination(
        course=course, name=name, exam_type=exam_type, duration_minutes=duration,
        max_marks=max_marks, status=status, instructions=instructions,
        slot_creation_start=day(timeline[0]), slot_creation_end=day(timeline[1]),
        booking_start=day(timeline[2]), booking_end=day(timeline[3]),
    )
    for criterion, out_of, weightage, description in rubrics:
        exam.rubrics.append(Rubric(
            criterion_name=criterion, max_marks=out_of, weightage=weightage, description=description
        ))
    exam.examiners.extend(examiners)
    db.session.add(exam)
    db.session.flush()
    return exam


def make_slot(exam, examiner, offset, start, end, capacity, venue):
    slot = Slot(
        exam=exam, examiner=examiner, date=day(offset), start_time=time(*start), end_time=time(*end),
        capacity=capacity, available_seats=capacity, venue=venue, status="Available",
    )
    db.session.add(slot)
    db.session.flush()
    return slot


def log(booking, action, details, actor, when):
    db.session.add(BookingLog(
        booking=booking, action=action, details=details, actor_id=actor.id, created_at=when
    ))


def make_booking(student, slot, when):
    booking = Booking(student=student, slot=slot, booking_date=when, status="Booked")
    db.session.add(booking)
    slot.available_seats -= 1
    log(booking, "Booked", f"Booked {services.describe_slot(slot)}.", student.user, when)
    return booking


def evaluate(booking, marks, remarks, when, absent=False):
    """Record an evaluation. ``marks`` lists the marks per rubric criterion."""
    exam = booking.slot.exam
    by_rubric = {rubric.id: (0 if absent else value) for rubric, value in zip(exam.rubrics, marks)}
    evaluation = Evaluation(
        booking=booking, examiner=booking.slot.examiner, is_absent=absent, remarks=remarks,
        total_marks=services.compute_total(exam, by_rubric), evaluated_at=when,
    )
    for rubric_id, value in by_rubric.items():
        evaluation.scores.append(EvaluationScore(rubric_id=rubric_id, marks=value))
    db.session.add(evaluation)
    booking.status = "Completed"
    examiner = booking.slot.examiner
    log(booking, "Evaluated", f"Evaluation recorded by {examiner.name}.", examiner.user, when)


def seed():
    admin = User.query.filter_by(role="admin").first()

    # ------------------------------------------------------------ courses
    mad = Course(code="CS2001", name="Modern Application Development I", credits=4, status="Active",
                 description="Web applications with Flask, Jinja2, SQLite and Bootstrap.")
    dbms = Course(code="CS2003", name="Database Management Systems", credits=4, status="Active",
                  description="Relational model, SQL, normalisation and transactions.")
    python = Course(code="CS1002", name="Programming in Python", credits=4, status="Active",
                    description="Foundations of programming using Python.")
    electronics = Course(code="EE1103", name="Digital Electronics Lab", credits=2, status="Active",
                         description="Combinational and sequential circuits, with a mini project.")
    communication = Course(code="HS1001", name="Technical Communication", credits=2, status="Inactive",
                           description="Not offered this term.")
    db.session.add_all([mad, dbms, python, electronics, communication])

    # ------------------------------------------------------------ examiners
    meera = make_user("examiner", "meera.iyer", "Dr. Meera Iyer", "Computer Science", "examiner123",
                      designation="Associate Professor", phone="9840011223")
    arjun = make_user("examiner", "arjun.rao", "Prof. Arjun Rao", "Computer Science", "examiner123",
                      designation="Professor", phone="9840022334")
    farah = make_user("examiner", "farah.khan", "Dr. Farah Khan", "Electrical Engineering", "examiner123",
                      designation="Assistant Professor", phone="9840033445")
    make_user("examiner", "david.thomas", "Mr. David Thomas", "Humanities", "examiner123",
              designation="Lecturer", status="Pending")  # waits for admin approval

    # ------------------------------------------------------------ students
    cs, ee = "B.Tech Computer Science", "B.Tech Electrical Engineering"
    aarav = make_user("student", "aarav", "Aarav Sharma", cs, "student123", roll_number="23CS1001", phone="9000000001")
    diya = make_user("student", "diya", "Diya Patel", cs, "student123", roll_number="23CS1002", phone="9000000002")
    kabir = make_user("student", "kabir", "Kabir Singh", cs, "student123", roll_number="23CS1003", phone="9000000003")
    ananya = make_user("student", "ananya", "Ananya Nair", ee, "student123", roll_number="23EE1004", phone="9000000004")
    rohan = make_user("student", "rohan", "Rohan Das", cs, "student123", roll_number="23CS1005", phone="9000000005")
    sara = make_user("student", "sara", "Sara Joseph", ee, "student123", roll_number="23EE1006", phone="9000000006")
    vikram = make_user("student", "vikram", "Vikram Reddy", cs, "student123", roll_number="23CS1007", phone="9000000007")
    neha = make_user("student", "neha", "Neha Gupta", cs, "student123", roll_number="23CS1008", phone="9000000008")

    # ============================================================ 1. BOOKING OPEN
    viva = make_exam(
        mad, "MAD-I Project Viva", "Viva", 20, 50, "Booking Open", (-8, -4, -2, 3),
        [("Problem understanding", 10, 20, "Explains the problem statement and the approach."),
         ("Implementation and code quality", 20, 40, "Working features, structure and validation."),
         ("Demo of features", 10, 25, "Core and additional features shown live."),
         ("Answers to questions", 10, 15, "Understanding of the submitted code.")],
        [meera, arjun],
        "Keep your project running on your own laptop. Be ready to make a small change live.",
    )
    viva_m1 = make_slot(viva, meera, 4, (10, 0), (12, 0), 4, "CS Block, Room 204")
    viva_m2 = make_slot(viva, meera, 5, (14, 0), (16, 0), 4, "CS Block, Room 204")
    viva_a1 = make_slot(viva, arjun, 4, (10, 0), (11, 0), 2, "CS Block, Room 310")
    viva_a2 = make_slot(viva, arjun, 6, (9, 30), (11, 30), 5, "Online, link shared by email")

    make_booking(aarav, viva_m1, at(-2, 9, 15))
    make_booking(diya, viva_m1, at(-2, 11, 40))
    make_booking(rohan, viva_a1, at(-2, 18, 5))
    make_booking(kabir, viva_m1, at(-1, 10, 20))
    make_booking(vikram, viva_a1, at(-1, 16, 45))  # second seat of a 2-seat slot: it becomes Full

    # a booking that the student cancelled
    cancelled = make_booking(sara, viva_m2, at(-1, 12, 0))
    cancelled.status = "Cancelled"
    cancelled.cancelled_at = at(-1, 20, 30)
    viva_m2.available_seats += 1
    log(cancelled, "Cancelled", "Cancelled by the student.", sara.user, at(-1, 20, 30))

    # a booking that the admin rescheduled to another slot
    moved = make_booking(neha, viva_m2, at(-1, 13, 10))
    moved.slot = viva_a2
    viva_m2.available_seats += 1
    viva_a2.available_seats -= 1
    log(moved, "Rescheduled",
        f"Moved from {services.describe_slot(viva_m2)} to {services.describe_slot(viva_a2)}.",
        admin, NOW - timedelta(minutes=50))

    # ============================================================ 2. SLOT CREATION
    practical = make_exam(
        dbms, "DBMS Practical Examination", "Practical", 60, 100, "Slot Creation", (-1, 3, 4, 8),
        [("Schema design", 25, 30, "Tables, keys and normalisation."),
         ("SQL queries", 50, 50, "Correctness and efficiency of the queries."),
         ("Viva", 25, 20, "Explanation of the solution.")],
        [arjun, meera],
        "Bring your college ID. The question paper is given at the start of the slot.",
    )
    make_slot(practical, arjun, 10, (9, 0), (12, 0), 20, "Database Lab 2")

    # ============================================================ 3. COMPLETED
    assessment = make_exam(
        python, "Python Programming Assessment", "Assessment", 45, 40, "Completed", (-30, -25, -24, -18),
        [("Correctness", 20, 50, "Programs produce the expected output."),
         ("Code style", 10, 20, "Readable names, functions and comments."),
         ("Explanation", 10, 30, "Can explain how the code works.")],
        [meera, arjun],
    )
    py_1 = make_slot(assessment, meera, -15, (10, 0), (11, 0), 5, "Programming Lab 1")
    py_2 = make_slot(assessment, arjun, -14, (15, 0), (16, 0), 5, "Programming Lab 1")
    results = [
        (aarav, py_1, (18, 8, 9), "Clean solutions and a clear explanation. Handle empty input next time."),
        (diya, py_1, (20, 9, 8), "Excellent work. All test cases passed."),
        (ananya, py_1, (14, 7, 6), "Logic is right, but two programs fail on edge cases."),
        (rohan, py_1, (11, 5, 6), "Needs more practice with loops and functions."),
        (kabir, py_2, (16, 8, 7), "Good attempt. Variable names could be clearer."),
        (sara, py_2, (19, 9, 9), "Very well explained and neatly written code."),
    ]
    for index, (student, slot, marks, remarks) in enumerate(results):
        booking = make_booking(student, slot, at(-24 + index, 10 + index, 5))
        evaluate(booking, marks, remarks, at(-13, 11 + index))
    absent = make_booking(vikram, py_2, at(-19, 17, 30))
    evaluate(absent, (0, 0, 0), "The student did not appear for the assessment.", at(-13, 17), absent=True)

    # ============================================================ 4. CLOSED (evaluation stage)
    demo = make_exam(
        electronics, "Digital Electronics Project Demo", "Project Demo", 30, 60, "Closed", (-14, -10, -9, -3),
        [("Circuit design", 20, 35, "Correct and well-reasoned design."),
         ("Working demo", 20, 40, "The circuit works as specified."),
         ("Report and presentation", 10, 25, "Clear report and confident presentation.")],
        [farah],
        "Bring the assembled circuit and a printed report.",
    )
    demo_1 = make_slot(demo, farah, -1, (11, 0), (13, 0), 4, "Electronics Lab")
    demo_2 = make_slot(demo, farah, 1, (11, 0), (13, 0), 4, "Electronics Lab")
    evaluated = make_booking(ananya, demo_1, at(-9, 9, 30))
    make_booking(sara, demo_1, at(-8, 14, 10))    # waiting for evaluation
    make_booking(neha, demo_1, at(-7, 19, 45))    # waiting for evaluation
    make_booking(kabir, demo_2, at(-5, 8, 20))    # waiting for evaluation
    evaluate(evaluated, (17, 18, 8), "Neat design and a fully working demo.", at(-1, 15))

    # ============================================================ 5. DRAFT
    make_exam(
        dbms, "DBMS Viva", "Viva", 15, 25, "Draft", (0, 2, 3, 6),
        [("Concepts", 10, 60, "Keys, joins, normal forms and transactions.")],  # rubric still incomplete (60%)
        [],
    )

    # Seats were changed by hand above, so derive every slot status once.
    db.session.flush()
    for slot in Slot.query.all():
        services.sync_slot_status(slot)
    db.session.commit()


def main():
    reset = "--reset" in sys.argv
    app = create_app()
    with app.app_context():
        if reset:
            db.drop_all()
            db.create_all()
            ensure_admin(app)
        elif Course.query.first() or User.query.filter(User.role != "admin").first():
            print("The database already contains data.")
            print("Run 'python seed.py --reset' to wipe it and load the demo data again.")
            return
        seed()
        print("Demo data loaded.\n")
        print("Role       Username       Password")
        print("---------  -------------  -----------")
        print(f"Admin      {app.config['ADMIN_USERNAME']:<13}  {app.config['ADMIN_PASSWORD']}")
        print("Examiner   meera.iyer     examiner123   (also arjun.rao, farah.khan)")
        print("Examiner   david.thomas   examiner123   (pending approval)")
        print("Student    aarav          student123    (also diya, kabir, ananya, rohan, sara, vikram, neha)")


if __name__ == "__main__":
    main()
