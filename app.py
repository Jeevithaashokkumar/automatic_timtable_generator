from flask import Flask, request, jsonify, render_template, send_file
from timetableapp.timetable_generator import TimetableGenerator
from datetime import datetime, timedelta
import os
from timetableapp.models import db, ClassInfo, Subject, Faculty, Timetable, TimetableEntry
import random
from collections import defaultdict
from timetableapp.timetable_logic import TimetableLogic
import logging
from timetableapp.admin import init_admin
import csv
import io
import pandas as pd
from timetableapp.populate_demo_data import populate as populate_demo_data
import hashlib

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///timetable.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db.init_app(app)

# Initialize admin panel
init_admin(app)

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create database tables
with app.app_context():
    db.create_all()

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/generate', methods=['POST'])
def generate_timetable():
    try:
        data = request.get_json()
        if not data:
            return jsonify({'success': False, 'message': 'No data provided'}), 400

        logger.info('Received timetable generation request for saving and generating')
        logger.debug(f'Request data: {data}')

        # --- Save input data to database ---
        class_name = data.get('sections', [''])[0]
        if not class_name:
            return jsonify({'success': False, 'message': 'Class name is required'}), 400

        # Create or get ClassInfo
        existing_class = ClassInfo.query.filter_by(
            class_name=class_name,
            semester=data.get('semester'),
            batch=data.get('batch')
        ).first()

        if existing_class:
            class_info = existing_class
            logger.info(f'Using existing ClassInfo with ID: {class_info.id}')
            # --- FIX: Delete old data for this class ---
            Subject.query.filter_by(class_id=class_info.id).delete()
            TimetableEntry.query.filter(
                TimetableEntry.timetable_id.in_(
                    [t.id for t in Timetable.query.filter_by(class_id=class_info.id).all()]
                )
            ).delete(synchronize_session=False)
            Timetable.query.filter_by(class_id=class_info.id).delete()
            db.session.commit()
            # --- END FIX ---
        else:
            class_info = ClassInfo(
                class_name=class_name,
                semester=data.get('semester'),
                batch=data.get('batch'),
                hall_no=', '.join(data.get('halls', [])),
                effect_from=datetime.strptime(data.get('wef'), '%Y-%m-%d').date() if data.get('wef') else None
            )
            db.session.add(class_info)
            db.session.flush()
            logger.info(f'Created new ClassInfo with ID: {class_info.id}')

        # Process and save Subjects and link to Faculty
        subjects_data = data.get('subjects', [])
        if not subjects_data:
            return jsonify({'success': False, 'message': 'No subjects provided'}), 400

        saved_subjects = []
        for subject_data in subjects_data:
            if not subject_data.get('name') or not subject_data.get('credits'):
                logger.warning(f'Skipping subject due to missing name or credits: {subject_data}')
                continue

            faculty_name = subject_data.get('faculty', '')
            faculty = None
            if faculty_name:
                faculty = Faculty.query.filter_by(name=faculty_name).first()
                if not faculty:
                    faculty_email = subject_data.get('email')
                    if not faculty_email:
                        timestamp = datetime.now().strftime('%Y%m%d%H%M%S%f')
                        name_hash = hashlib.md5(faculty_name.encode()).hexdigest()[:8]
                        faculty_email = f'placeholder_{name_hash}_{timestamp}@example.com'
                        logger.warning(f'Faculty email not provided for {faculty_name}, using placeholder: {faculty_email}')

                    faculty = Faculty(
                        name=faculty_name,
                        email=faculty_email,
                        department=data.get('department', '')
                    )
                    db.session.add(faculty)
                    db.session.flush()
                    logger.info(f'Created new Faculty with ID: {faculty.id} and name: {faculty.name}')

            existing_subject = Subject.query.filter_by(
                class_id=class_info.id,
                course_code=subject_data.get('code'),
                course_title=subject_data.get('name')
            ).first()

            if existing_subject:
                subject = existing_subject
                logger.info(f'Using existing Subject with ID: {subject.id} for class ID: {class_info.id}')
            else:
                subject = Subject(
                    class_id=class_info.id,
                    course_code=subject_data.get('code'),
                    course_title=subject_data['name'],
                    credits=int(subject_data['credits']),
                    is_lab=subject_data.get('is_lab', False),
                    embedded=subject_data.get('embedded', False),
                    faculty_id=faculty.id if faculty else None
                )
                db.session.add(subject)
                logger.info(f'Created new Subject with ID: {subject.id} for class ID: {class_info.id}')

            saved_subjects.append(subject)

        db.session.commit()
        logger.info(f'Input data (ClassInfo, Faculty, Subjects) saved successfully for class ID: {class_info.id}')
        # --- End Save input data to database ---

        # --- Generate and Save Timetable from Database Data ---
        subjects_from_db = Subject.query.filter_by(class_id=class_info.id).all()
        if not subjects_from_db:
            return jsonify({'success': False, 'message': 'No subjects found in database for this class after saving.'}), 500

        generator_subjects = []
        for subj in subjects_from_db:
            faculty = Faculty.query.get(subj.faculty_id)
            generator_subjects.append({
                'name': subj.course_title,
                'code': subj.course_code,
                'credits': subj.credits,
                'faculty': faculty.name if faculty else '',
                'is_lab': subj.is_lab,
                'embedded': subj.embedded
            })

        logic = TimetableLogic([class_info.class_name], generator_subjects)
        generated_timetables = logic.generate()

        new_timetable = Timetable(
            class_id=class_info.id,
            version=(db.session.query(db.func.max(Timetable.version)).filter_by(class_id=class_info.id).scalar() or 0) + 1,
            is_active=True,
        )
        db.session.add(new_timetable)
        db.session.flush()
        logger.info(f'Created new Timetable record with ID: {new_timetable.id} for class ID: {class_info.id}')

        days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        break_slots = [2, 5]

        for section_name, timetable_grid in generated_timetables.items():
            if section_name != class_info.class_name:
                logger.warning(f"Generated timetable for unexpected section: {section_name}")
                continue

            for period_idx, day_entries in enumerate(timetable_grid):
                if period_idx in break_slots:
                    continue

                for day_idx, entry_content in enumerate(day_entries):
                    if entry_content and entry_content not in ["-", "BREAK/LUNCH"]:
                        subject = Subject.query.filter_by(class_id=class_info.id, course_title=entry_content.replace(' (LAB)', '').strip()).first()
                        faculty = Faculty.query.get(subject.faculty_id) if subject and subject.faculty_id else None

                        if subject and faculty:
                            existing_entry = TimetableEntry.query.filter_by(
                                timetable_id=new_timetable.id,
                                day=days[day_idx],
                                period=period_idx + 1
                            ).first()

                            if not existing_entry:
                                timetable_entry = TimetableEntry(
                                    timetable_id=new_timetable.id,
                                    subject_id=subject.id,
                                    faculty_id=faculty.id,
                                    period=period_idx + 1,
                                    day=days[day_idx]
                                )
                                db.session.add(timetable_entry)
                            else:
                                logger.warning(f"Skipping duplicate timetable entry for timetable_id={new_timetable.id}, day={days[day_idx]}, period={period_idx + 1}.")
                        else:
                            logger.warning(f"Could not find Subject or Faculty for entry '{entry_content}' when saving TimetableEntry.")

        db.session.commit()
        logger.info(f'Timetable entries saved successfully for Timetable ID: {new_timetable.id}')
        # --- End Generate and Save Timetable ---

        faculty_subjects_for_pdf = {}
        for subj in subjects_from_db:
            faculty = Faculty.query.get(subj.faculty_id)
            key = f"{subj.course_code} - {subj.course_title}"
            faculty_subjects_for_pdf[key] = faculty.name if faculty else ''

        pdf_generator = TimetableGenerator()
        pdf_generator.add_section(class_info.class_name)
        for subj in subjects_from_db:
            faculty = Faculty.query.get(subj.faculty_id)
            pdf_generator.add_subject(
                name=subj.course_title,
                code=subj.course_code,
                credits=subj.credits,
                faculty=faculty.name if faculty else '',
                is_lab=subj.is_lab,
                embedded=subj.embedded
            )
        pdf_generator.timetables = generated_timetables

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        pdf_filename = f'timetable_{timestamp}.pdf'
        pdf_path = os.path.join('static', 'pdfs', pdf_filename)
        os.makedirs(os.path.dirname(pdf_path), exist_ok=True)

        pdf_success = pdf_generator.generate_pdf(
            pdf_path,
            department=data.get('department', ''),
            year=class_info.semester,
            faculty_subjects=faculty_subjects_for_pdf,
            dates=None,
            semester=class_info.semester,
            class_name=class_info.class_name,
            batch=class_info.batch,
            hall_no=class_info.hall_no,
            subject_mapping=[
                {
                    'code': subj.course_code,
                    'title': subj.course_title,
                    'faculty': Faculty.query.get(subj.faculty_id).name if Faculty.query.get(subj.faculty_id) else ''
                } for subj in subjects_from_db
            ],
            wef=class_info.effect_from
        )

        if pdf_success:
            logger.info('Successfully generated timetable, saved to DB, and generated PDF')
            return jsonify({
                'success': True,
                'message': 'Timetable generated and saved successfully',
                'pdf_url': f'/static/pdfs/{pdf_filename}',
                'timetables': generated_timetables,
                'faculty_subjects': faculty_subjects_for_pdf
            })
        else:
            logger.error('Failed to generate timetable PDF after saving data and generating timetable')
            return jsonify({
                'success': False,
                'message': 'Timetable generated and saved to DB, but failed to generate PDF',
                'timetables': generated_timetables,
                'faculty_subjects': faculty_subjects_for_pdf
            }), 500

    except Exception as e:
        db.session.rollback()
        logger.error(f'Error in generate_timetable (save and generate): {str(e)}')
        return jsonify({'success': False, 'message': f'Error: {str(e)}'}), 500
if __name__ == '__main__':
    app.run(debug=True)
# ...rest of your code remains unchanged...