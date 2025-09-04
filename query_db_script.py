from app import app, db
from timetableapp.models import Timetable, TimetableEntry, ClassInfo, Subject, Faculty

with app.app_context():
    print('--- ClassInfo Data ---')
    classes = ClassInfo.query.all()
    if classes:
        for c in classes:
            print(f'ID: {c.id}, Class Name: {c.class_name}, Semester: {c.semester}, Batch: {c.batch}, Hall No: {c.hall_no}, Effect From: {c.effect_from}')
    else:
        print('No ClassInfo records found.')

    print('\n--- Subject Data ---')
    subjects = Subject.query.all()
    if subjects:
        for s in subjects:
            print(f'ID: {s.id}, Class ID: {s.class_id}, Code: {s.course_code}, Title: {s.course_title}, Credits: {s.credits}, Is Lab: {s.is_lab}, Embedded: {s.embedded}, Faculty ID: {s.faculty_id}')
    else:
        print('No Subject records found.')

    print('\n--- Faculty Data ---')
    faculty_members = Faculty.query.all()
    if faculty_members:
        for f in faculty_members:
            print(f'ID: {f.id}, Name: {f.name}, Email: {f.email}, Department: {f.department}')
    else:
        print('No Faculty records found.')

    print('\n--- Timetable Data ---')
    timetables = Timetable.query.all()
    if timetables:
        for t in timetables:
            print(f'ID: {t.id}, Class ID: {t.class_id}, Version: {t.version}, Active: {t.is_active}, Created At: {t.created_at}')
    else:
        print('No Timetable records found.')

    print('\n--- TimetableEntry Data ---')
    entries = TimetableEntry.query.all()
    if entries:
        for e in entries:
            subject = Subject.query.get(e.subject_id)
            faculty = Faculty.query.get(e.faculty_id)
            subject_title = subject.course_title if subject else 'Unknown Subject'
            faculty_name = faculty.name if faculty else 'Unknown Faculty'
            print(f'ID: {e.id}, Timetable ID: {e.timetable_id}, Subject: {subject_title}, Faculty: {faculty_name}, Day: {e.day}, Period: {e.period}, Created At: {e.created_at}')
    else:
        print('No TimetableEntry records found.') 