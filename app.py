from flask import Flask, render_template, request, jsonify,redirect, url_for
from flask_socketio import SocketIO, emit
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime,timedelta
from sqlalchemy import asc, desc, nullsfirst, case, func, text
import csv, io, zipfile
from collections import defaultdict
from flask import flash, send_file


app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///race.db'
db = SQLAlchemy(app)
socketio = SocketIO(app)




# Racer model
class Racer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    class_name = db.Column(db.String(50))  # 'class' is a reserved keyword in Python
    laps = db.Column(db.Integer)
    bib = db.Column(db.Integer, unique=True)
    club = db.Column(db.String(100))
    starttime = db.Column(db.String(50))
    endtime = db.Column(db.String(50))
    # Relationship to timestamps (lap times) with cascade delete
    lap_times = db.relationship('Time', backref='racer', lazy=True, cascade="all, delete-orphan")

class Time(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    racer_id = db.Column(db.Integer, db.ForeignKey('racer.id'), nullable=False)
    timestamp = db.Column(db.String(50))


# Initialize the database
@app.before_request
def create_tables():
    if not hasattr(app, 'db_initialized'):
        print("Creating tables")
        db.create_all()
        app.db_initialized = True

@app.route('/')
def timing_page():
    racers = Racer.query.order_by(nullsfirst(asc(Racer.endtime)), asc(Racer.bib)).all()

    racers_data = []
    class_names = set()

    for racer in racers:
        lap_times = Time.query.filter_by(racer_id=racer.id).all()
        lap_count = len(lap_times)

        # Convert start/end time from string to datetime
        start_dt = None
        end_dt = None
        try:
            if racer.starttime:
                start_dt = datetime.strptime(racer.starttime, "%Y-%m-%d %H:%M:%S")
            if racer.endtime:
                end_dt = datetime.strptime(racer.endtime, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass

        # Assign display color only (status used dynamically in template)
        color = "green" if end_dt else ("yellow" if start_dt else "grey")

        racers_data.append({
            'racer': racer,
            'lap_times': lap_times,
            'lap_done': lap_count,
            'color': color,
            'start_dt': start_dt,
            'end_dt': end_dt
        })

        if racer.class_name:
            class_names.add(racer.class_name)

    return render_template(
        'timing_page.html',
        racers_data=racers_data,
        class_names=sorted(class_names),
        current_time=datetime.now()
    )

@app.route('/force_start', methods=['POST'])
def force_start():
    data = request.get_json()
    bib = data.get('bib')

    racer = Racer.query.filter_by(bib=bib).first()
    if not racer:
        return jsonify(success=False, message="Racer not found"), 404

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    racer.starttime = now
    db.session.commit()
    return jsonify(success=True, starttime=now)




@app.route('/update_racer', methods=['POST'])
def update_racer():
    bib = request.json.get('bib')
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    racer = Racer.query.filter_by(bib=bib).first()
    if not racer:
        return jsonify(success=False, message="Racer not found")

    lap_times = Time.query.filter_by(racer_id=racer.id).all()
    lap_count = len(lap_times)

    if racer.starttime is None:
        racer.starttime = current_time
        log_message = f"BIB {bib} {racer.name}: Started at {current_time}"
    elif lap_count + 1  < racer.laps:
        new_time = Time(racer_id=racer.id, timestamp=current_time)
        db.session.add(new_time)
        lap_count = lap_count + 1
        log_message = f"BIB {bib} {racer.name}: Mellantid {current_time}"
    elif racer.endtime is None:
        racer.endtime = current_time
        log_message = f"BIB {bib} {racer.name}: Finished at {current_time}"
        lap_count = lap_count + 1
    else:
        return jsonify(success=False, message="Race already finished")

    db.session.commit()
    socketio.emit('log', {'message': log_message})

    # Return the updated racer data
    updated_racer = {
        'bib': racer.bib,
        'name': racer.name,
        'starttime': racer.starttime,
        'endtime': racer.endtime,

        'laps': racer.laps,
        'lap_done': lap_count
    }

    return jsonify(success=True, racer=updated_racer)



#  ▄▄       ▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄        ▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄ 
# ▐░░▌     ▐░░▌▐░░░░░░░░░░░▌▐░░▌      ▐░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌
# ▐░▌░▌   ▐░▐░▌▐░█▀▀▀▀▀▀▀█░▌▐░▌░▌     ▐░▌▐░█▀▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀▀▀ ▐░█▀▀▀▀▀▀▀▀▀ 
# ▐░▌▐░▌ ▐░▌▐░▌▐░▌       ▐░▌▐░▌▐░▌    ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌          
# ▐░▌ ▐░▐░▌ ▐░▌▐░█▄▄▄▄▄▄▄█░▌▐░▌ ▐░▌   ▐░▌▐░█▄▄▄▄▄▄▄█░▌▐░▌ ▄▄▄▄▄▄▄▄ ▐░█▄▄▄▄▄▄▄▄▄ 
# ▐░▌  ▐░▌  ▐░▌▐░░░░░░░░░░░▌▐░▌  ▐░▌  ▐░▌▐░░░░░░░░░░░▌▐░▌▐░░░░░░░░▌▐░░░░░░░░░░░▌
# ▐░▌   ▀   ▐░▌▐░█▀▀▀▀▀▀▀█░▌▐░▌   ▐░▌ ▐░▌▐░█▀▀▀▀▀▀▀█░▌▐░▌ ▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀▀▀ 
# ▐░▌       ▐░▌▐░▌       ▐░▌▐░▌    ▐░▌▐░▌▐░▌       ▐░▌▐░▌       ▐░▌▐░▌          
# ▐░▌       ▐░▌▐░▌       ▐░▌▐░▌     ▐░▐░▌▐░▌       ▐░▌▐░█▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄▄▄ 
# ▐░▌       ▐░▌▐░▌       ▐░▌▐░▌      ▐░░▌▐░▌       ▐░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌
#  ▀         ▀  ▀         ▀  ▀        ▀▀  ▀         ▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀ 
                                                                              
@app.route('/pop')
def pop():
    # Insert lines for the database
 # Insert lines for the database
   # Insert lines for the database
    db.session.execute(text("""
    INSERT INTO racer (starttime, bib, name, club, class_name, laps) VALUES 
    ('2024-10-13 10:10:00',	43	,'Maja Lindström'	,'Garphyttans IF',	'Flickor 9-10år',2),
    ('2024-10-13 10:10:30',	44	,'Hilda Nihlén'	,'Ronneby OK',	'Flickor 9-10år',2),
    ('2024-10-13 10:11:00',	45	,'Alfred Svensson'	,'Ronneby OK',	'Pojkar 9-10år',2),
    ('2024-10-13 10:11:30',	46	,'Valdermar Beijar' 	,'Karlskrona SOK',	'Pojkar 9-10år',2),
    ('2024-10-13 10:12:00',	47	,'Emil Berg'	,'Karlskrona SOK',	'Pojkar 9-10år',2),
    ('2024-10-13 10:12:30',	48	,'Alfred Svensson'	,'Ronneby OK',	'Pojkar 9-10år',2),
    ('2024-10-13 10:20:00', 1, 'Astrid Karlsson', 'Allmänna skidklubben Växjö', 'Flickor 11-12år', 2),
    ('2024-10-13 10:20:30', 2, 'Kajsa Lindström', 'Garphyttans IF', 'Flickor 11-12år', 2),
    ('2024-10-13 10:21:00', 3, 'Selma Nihlén', 'Ronneby OK', 'Flickor 11-12år', 2),
    ('2024-10-13 10:21:30', 4, 'Edvin Hedman', 'Karlskrona SOK', 'Pojkar 11-12år', 2),
    ('2024-10-13 10:22:00', 5, 'Melker Petersson', 'Landsbro IF SK', 'Pojkar 11-12år', 2),
    ('2024-10-13 10:44:30', 90, 'Esther Allwood', 'Karlskrona SOK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:45:30', 7, 'Sally Fransson', 'Landsbro IF SK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:46:00', 8, 'Signe Berg', 'Karlskrona SOK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:46:30', 9, 'Ester Grahn', 'Landsbro IF SK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:47:00', 10, 'Emma Lindström', 'Garphyttans IF', 'Flickor 13-14år', 3),
    ('2024-10-13 10:47:30', 11, 'Rakel Grahn', 'Landsbro IF SK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:48:00', 12, 'Anna Lindström', 'Garphyttans IF', 'Flickor 13-14år', 3),
    ('2024-10-13 10:48:30', 13, 'Elsa Stjern', 'Landsbro IF SK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:49:00', 14, 'Lovisa Thyrvin', 'Karlskrona SOK', 'Flickor 13-14år', 3),
    ('2024-10-13 10:49:30', 15, 'Albin Abelsson', 'Landsbro IF SK', 'Pojkar 13-14år', 3),
    ('2024-10-13 10:50:00', 16, 'Edward Beijar', 'Karlskrona SOK', 'Pojkar 13-14år', 3),
    ('2024-10-13 10:50:30', 17, 'Hugo Persson', 'Garphyttans IF', 'Pojkar 13-14år', 3),
    ('2024-10-13 10:51:00', 18, 'Åke Backåberg', 'Allmänna skidklubben Växjö', 'Pojkar 13-14år', 3),
    ('2024-10-13 10:51:30', 19, 'Noah Petersson', 'Landsbro IF SK', 'Pojkar 13-14år', 3),
    ('2024-10-13 10:52:00', 20, 'Meja Fransson', 'Landsbro IF SK', 'Flickor 15-16år', 3),
    ('2024-10-13 10:52:30', 80, 'Linnea Magnusson', 'IKHP Huskvarna Idrottsklub', 'Flickor 15-16år', 3),
    ('2024-10-13 10:53:00', 81, 'Axel Hellström', 'IF Hallby SOK', 'Pojkar 15-16år', 3),
    ('2024-10-13 11:30:30', 83, 'Linus Waldén', 'SK Graal', 'H35', 7),
    ('2024-10-13 11:31:00', 84, 'Andreas Grahn', 'Landsbro IF SK', 'H45', 7),
    ('2024-10-13 11:31:30', 85, 'Adam Axelsson', 'Hvetlanda SK', 'H21', 7),
    ('2024-10-13 11:32:00', 86, 'Martin Nihlén', 'Ronneby OK', 'H40', 7),
    ('2024-10-13 11:32:30', 87, 'Ken Slättengren', 'Nybro skidklubb', 'H21', 7),
    ('2024-10-13 11:33:00', 88, 'Mattias Svensson', 'Ronneby OK', 'H40', 7),
    ('2024-10-13 11:33:30', 89, 'Linus Af Wåhlberg', 'Öland SK', 'H21', 7),
    ('2024-10-13 11:34:30',	92,	'Noah Grahn	Landsbro', 'IF SK',	'H21',	7),
    ('2024-10-13 11:35:00',	93,	'Sören Persson',	'Hvetlanda SK',	'H45',	7),
    ('2024-10-13 11:34:00', 91, 'Stefan Karlsson', 'Ronneby OK', 'H50', 7);
    """))
    db.session.commit()
    return redirect('/')

@app.route('/manage', methods=['GET', 'POST'])
def manage_participants():
    if request.method == 'POST':
        # Adding a new participant
        name = request.form['name']
        class_name = request.form['class_name']
        laps = request.form['laps']
        bib = request.form['bib']  # BIB is mandatory
        club = request.form.get('club')
        starttime = request.form.get('starttime')
        seconds = request.form.get('seconds')

        # If starttime is not provided, set it to None
        if not starttime:
            starttime = None
        else:
            starttime = f'{starttime.replace("T", " ")}:{seconds.zfill(2)}'

        # Create a new Racer object and add it to the database
        new_racer = Racer(name=name, class_name=class_name, laps=laps, bib=bib,club=club, starttime=starttime)
        db.session.add(new_racer)
        db.session.commit()

        return redirect(url_for('manage_participants'))

    # Fetch all racers and their associated lap times
    racers = Racer.query.all()

    # Create a list of racers along with their lap times
    racers_data = []
    for racer in racers:
        lap_times = Time.query.filter_by(racer_id=racer.id).all()  # Fetch lap times for this racer
        racers_data.append({
            'racer': racer,
            'lap_times': lap_times
        })

    return render_template('manage.html', racers_data=racers_data)




@app.route('/delete_racer/<int:racer_id>', methods=['POST'])
def delete_racer(racer_id):
    # Find the racer by ID and delete
    racer = Racer.query.get(racer_id)
    if racer:
        db.session.delete(racer)
        db.session.commit()

    return redirect(url_for('manage_participants'))

#  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄         ▄  ▄       ▄▄▄▄▄▄▄▄▄▄▄ 
# ▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░▌       ▐░▌▐░▌     ▐░░░░░░░░░░░▌
# ▐░█▀▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀▀▀ ▐░█▀▀▀▀▀▀▀▀▀ ▐░▌       ▐░▌▐░▌      ▀▀▀▀█░█▀▀▀▀ 
# ▐░▌       ▐░▌▐░▌          ▐░▌          ▐░▌       ▐░▌▐░▌          ▐░▌     
# ▐░█▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄▄▄ ▐░█▄▄▄▄▄▄▄▄▄ ▐░▌       ▐░▌▐░▌          ▐░▌     
# ▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░▌       ▐░▌▐░▌          ▐░▌     
# ▐░█▀▀▀▀█░█▀▀ ▐░█▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀█░▌▐░▌       ▐░▌▐░▌          ▐░▌     
# ▐░▌     ▐░▌  ▐░▌                    ▐░▌▐░▌       ▐░▌▐░▌          ▐░▌     
# ▐░▌      ▐░▌ ▐░█▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄█░▌▐░█▄▄▄▄▄▄▄▄▄ ▐░▌     
# ▐░▌       ▐░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░▌     
#  ▀         ▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀      
                                                                         

from datetime import datetime


@app.route('/result')
def result_page():
    # Get all racers
    racers = Racer.query.all()

    # Dictionary to store racers grouped by class
    class_results = {}

    # Group racers by class
    for racer in racers:
        class_name = racer.class_name
        if class_name not in class_results:
            class_results[class_name] = []

        # Convert starttime and endtime to datetime if they exist
        if racer.starttime and racer.endtime:
            try:
                starttime = datetime.strptime(racer.starttime, "%Y-%m-%d %H:%M:%S")
                endtime = datetime.strptime(racer.endtime, "%Y-%m-%d %H:%M:%S")
                total_time = (endtime - starttime).total_seconds()
            except ValueError:
                total_time = None
        else:
            total_time = None

        # Add racer to the class results
        lap_count = len(racer.lap_times) if racer.lap_times else 0

        class_results[class_name].append({
            'racer': racer,
            'total_time': total_time,
            'finished': True if total_time else False,
            'lap_count': lap_count
        })

    # Sort racers in each class based on total time, ensuring racers with no endtime are last
    for class_name, racers in class_results.items():
        # Sort finished racers first and by total time
        sorted_racers = sorted(racers, key=lambda x: (x['finished'] == False, x['total_time'] if x['total_time'] else float('inf')))

        # Calculate positions and time differences
        position = 1
        previous_time = None
        for i, racer_data in enumerate(sorted_racers):
            if racer_data['finished']:
                racer_data['position'] = position  # Assign position
                if previous_time is not None:
                    time_diff = racer_data['total_time'] - previous_time
                    racer_data['time_diff'] = time_diff
                else:
                    racer_data['time_diff'] = None
                previous_time = racer_data['total_time']  # Update previous time
                position += 1  # Increment position for next racer
            else:
                racer_data['position'] = None
                racer_data['time_diff'] = None

        class_results[class_name] = sorted_racers
        current_time = datetime.now()

    return render_template('result_page.html', class_results=class_results,current_time=current_time)


@app.route('/start')
def start_page():
    current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    
    # Query to get the next racer to start
    next_racer = Racer.query.filter(Racer.starttime > current_time).order_by(Racer.starttime).first()
    
    if next_racer:
        next_start_time = next_racer.starttime
    else:
        next_start_time = None  # If no upcoming racer found

    return render_template('start.html', current_time=current_time, next_racer=next_racer, next_start_time=next_start_time)

# Route to fetch current time and next racer dynamically (for live updating via AJAX)
@app.route('/start-data')
def start_data():
    current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    # Query to get the next racer to start
    next_racer = Racer.query.filter(Racer.starttime > current_time).order_by(Racer.starttime).first()

    if next_racer:
        next_start_time = next_racer.starttime
    else:
        next_start_time = None

    return jsonify({
        'current_time': current_time,
        'next_racer': next_racer.name if next_racer else None,
        'next_bib': next_racer.bib if next_racer else None,
        'club': next_racer.club if next_racer else None,
        'next_start_time': next_start_time
    })

#  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄       ▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄ 
# ▐░░░░░░░░░░░▌▐░░▌     ▐░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌
#  ▀▀▀▀█░█▀▀▀▀ ▐░▌░▌   ▐░▐░▌▐░█▀▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀█░▌▐░█▀▀▀▀▀▀▀█░▌ ▀▀▀▀█░█▀▀▀▀ 
#      ▐░▌     ▐░▌▐░▌ ▐░▌▐░▌▐░▌       ▐░▌▐░▌       ▐░▌▐░▌       ▐░▌     ▐░▌     
#      ▐░▌     ▐░▌ ▐░▐░▌ ▐░▌▐░█▄▄▄▄▄▄▄█░▌▐░▌       ▐░▌▐░█▄▄▄▄▄▄▄█░▌     ▐░▌     
#      ▐░▌     ▐░▌  ▐░▌  ▐░▌▐░░░░░░░░░░░▌▐░▌       ▐░▌▐░░░░░░░░░░░▌     ▐░▌     
#      ▐░▌     ▐░▌   ▀   ▐░▌▐░█▀▀▀▀▀▀▀▀▀ ▐░▌       ▐░▌▐░█▀▀▀▀█░█▀▀      ▐░▌     
#      ▐░▌     ▐░▌       ▐░▌▐░▌          ▐░▌       ▐░▌▐░▌     ▐░▌       ▐░▌     
#  ▄▄▄▄█░█▄▄▄▄ ▐░▌       ▐░▌▐░▌          ▐░█▄▄▄▄▄▄▄█░▌▐░▌      ▐░▌      ▐░▌     
# ▐░░░░░░░░░░░▌▐░▌       ▐░▌▐░▌          ▐░░░░░░░░░░░▌▐░▌       ▐░▌     ▐░▌     
#  ▀▀▀▀▀▀▀▀▀▀▀  ▀         ▀  ▀            ▀▀▀▀▀▀▀▀▀▀▀  ▀         ▀       ▀      
                                                                              

@app.route('/racers', methods=['GET', 'POST'])
def manage_racers():
    if request.method == 'POST':
        file = request.files.get('file')
        if not file:
            return "No file uploaded", 400

        stream = io.StringIO(file.stream.read().decode("UTF8"), newline=None)
        reader = csv.DictReader(stream)

        errors = []
        for i, row in enumerate(reader, start=2):  # starting at line 2 assuming header
            try:
                # Check if bib already exists
                existing = Racer.query.filter_by(bib=int(row['Bib'])).first()
                if existing:
                    raise ValueError(f"BIB {row['Bib']} already exists")

                racer = Racer(
                    name=row['Name'],
                    class_name=row['Class_name'],
                    laps=int(row['Laps']),
                    bib=int(row['Bib']),
                    club=row['Club'],
                    starttime=row['Starttime']
                    # endtime is omitted
                )
                db.session.add(racer)
            except Exception as e:
                errors.append(f"Line {i}: {str(e)}")

        db.session.commit()
        return f"Import complete. Errors: {len(errors)}\n" + "\n".join(errors)

    racers = Racer.query.order_by(Racer.bib).all()
    return render_template('racers.html', racers=racers)



@app.route('/racers/export')
def export_racers():
    """Export two CSVs in a zip:
       1) racers_export.csv – every row + per-row Duration
       2) racers_summary.csv – one line per racer with club, bib list and total time
          or “NOT FINISHED” if any stint lacks an end-time."""
    import io, csv, zipfile
    from datetime import datetime, timedelta
    from collections import defaultdict
    from flask import send_file

    # quick helper for mixed string/datetime values
    def _parse(ts: str | datetime):
        if not ts:
            return None
        if isinstance(ts, datetime):
            return ts
        for fmt in ('%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
            try:
                return datetime.strptime(ts, fmt)
            except ValueError:
                pass
        return None

    detail = io.StringIO()
    detail_writer = csv.writer(detail)
    detail_writer.writerow(
        ['Name', 'Class_name', 'Laps', 'Bib', 'Club', 'Starttime', 'Endtime', 'Duration']
    )

    # per-racer aggregation
    racers = defaultdict(lambda: {
        'club': '',
        'bibs': set(),
        'total_sec': 0,
        'unfinished': False
    })

    for r in Racer.query.order_by(Racer.bib).all():
        start_dt, end_dt = _parse(r.starttime), _parse(r.endtime)
        duration_txt = ''
        if start_dt and end_dt:
            sec = int((end_dt - start_dt).total_seconds())
            duration_txt = str(timedelta(seconds=sec))
            racers[r.name]['total_sec'] += sec
        else:
            racers[r.name]['unfinished'] = True

        racers[r.name]['bibs'].add(str(r.bib))
        if r.club and not racers[r.name]['club']:
            racers[r.name]['club'] = r.club

        detail_writer.writerow(
            [r.name, r.class_name, r.laps, r.bib, r.club, r.starttime, r.endtime, duration_txt]
        )

    # build summary CSV
    summary = io.StringIO()
    summary_writer = csv.writer(summary)
    summary_writer.writerow(['Name', 'Club', 'Bibs', 'Total Duration', 'Status'])

    for name, data in sorted(racers.items()):
        status = 'NOT FINISHED' if data['unfinished'] else 'FINISHED'
        total_txt = '' if data['unfinished'] else str(timedelta(seconds=data['total_sec']))
        bibs_txt = ','.join(sorted(data['bibs'], key=int))
        summary_writer.writerow([name, data['club'], bibs_txt, total_txt, status])

    # package both CSVs
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, 'w') as z:
        z.writestr('racers_export.csv', detail.getvalue())
        z.writestr('racers_summary.csv', summary.getvalue())

    zip_buf.seek(0)
    return send_file(zip_buf, mimetype='application/zip',
                     as_attachment=True, download_name='racers_export.zip')

#  ▄         ▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄▄▄  ▄            ▄▄▄▄▄▄▄▄▄▄▄ 
# ▐░▌       ▐░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░▌          ▐░░░░░░░░░░░▌
# ▐░▌       ▐░▌ ▀▀▀▀█░█▀▀▀▀  ▀▀▀▀█░█▀▀▀▀ ▐░▌          ▐░█▀▀▀▀▀▀▀▀▀ 
# ▐░▌       ▐░▌     ▐░▌          ▐░▌     ▐░▌          ▐░▌          
# ▐░▌       ▐░▌     ▐░▌          ▐░▌     ▐░▌          ▐░█▄▄▄▄▄▄▄▄▄ 
# ▐░▌       ▐░▌     ▐░▌          ▐░▌     ▐░▌          ▐░░░░░░░░░░░▌
# ▐░▌       ▐░▌     ▐░▌          ▐░▌     ▐░▌           ▀▀▀▀▀▀▀▀▀█░▌
# ▐░▌       ▐░▌     ▐░▌          ▐░▌     ▐░▌                    ▐░▌
# ▐░█▄▄▄▄▄▄▄█░▌     ▐░▌      ▄▄▄▄█░█▄▄▄▄ ▐░█▄▄▄▄▄▄▄▄▄  ▄▄▄▄▄▄▄▄▄█░▌
# ▐░░░░░░░░░░░▌     ▐░▌     ▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌▐░░░░░░░░░░░▌
#  ▀▀▀▀▀▀▀▀▀▀▀       ▀       ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀  ▀▀▀▀▀▀▀▀▀▀▀ 
                                                                 
@app.template_filter('format_duration')
def format_duration(seconds):
    if seconds is None:
        return "--:--"
    duration = str(timedelta(seconds=seconds))
    return duration.split(".")[0]  # Remove microseconds if present

if __name__ == '__main__':
    socketio.run(app, debug=True, port=5555, host='0.0.0.0')
