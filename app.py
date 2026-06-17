from flask import Flask, render_template, request, jsonify, g
from flask_socketio import SocketIO, emit
from config import Config
from database import init_db, close_db, get_db
from sms import create_sms_provider
import queue_service
import threading
import time
import logging

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)
app.config.from_object(Config)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')

app.teardown_appcontext(close_db)

app.sms_provider = create_sms_provider(app.config['SMS_PROVIDER'])

def broadcast_update():
    queue = queue_service.get_queue()
    tables = queue_service.get_tables()
    stats = queue_service.get_stats()
    socketio.emit('queue_update', {
        'queue': queue,
        'tables': tables,
        'stats': stats,
    })

@app.route('/')
def index():
    table_types = app.config['TABLE_TYPES']
    return render_template('index.html', table_types=table_types)

@app.route('/waiter')
def waiter():
    table_types = app.config['TABLE_TYPES']
    return render_template('waiter.html', table_types=table_types)

@app.route('/api/tickets', methods=['POST'])
def create_ticket():
    data = request.get_json(silent=True) or request.form or {}
    people_count = int(data.get('people_count', 0))
    phone = data.get('phone')
    table_type = data.get('table_type')
    accept_upgrade = data.get('accept_upgrade', False)

    if people_count <= 0:
        return jsonify({'error': '人数必须大于0'}), 400

    try:
        ticket = queue_service.create_ticket(
            people_count=people_count,
            phone=phone,
            table_type=table_type,
            accept_upgrade=accept_upgrade
        )
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tickets/<ticket_id>')
def get_ticket(ticket_id):
    if ticket_id.isdigit():
        ticket = queue_service.get_ticket(int(ticket_id))
    else:
        ticket = queue_service.get_ticket_by_number(ticket_id)

    if ticket:
        return jsonify({'success': True, 'ticket': ticket})
    else:
        return jsonify({'error': '号码不存在'}), 404

@app.route('/api/tickets/<ticket_id>/call', methods=['POST'])
def call_ticket(ticket_id):
    data = request.get_json(silent=True) or {}
    table_type = data.get('table_type')
    table_id = data.get('table_id')

    try:
        ticket, err = queue_service.call_next_ticket(
            table_type=table_type,
            table_id=table_id
        )
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tickets/<ticket_id>/seat', methods=['POST'])
def seat_ticket(ticket_id):
    try:
        ticket, err = queue_service.seat_ticket(int(ticket_id))
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tickets/<ticket_id>/skip', methods=['POST'])
def skip_ticket(ticket_id):
    try:
        ticket, err = queue_service.skip_ticket(int(ticket_id))
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tickets/<ticket_id>/recall', methods=['POST'])
def recall_ticket(ticket_id):
    data = request.get_json(silent=True) or {}
    insert_head = data.get('insert_head')

    try:
        ticket, err = queue_service.recall_ticket(int(ticket_id), insert_head=insert_head)
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tickets/<ticket_id>/leave', methods=['POST'])
def leave_ticket(ticket_id):
    try:
        ticket, err = queue_service.leave_ticket(int(ticket_id))
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tickets/<ticket_id>/reverse_seat', methods=['POST'])
def reverse_seat(ticket_id):
    try:
        ticket, err = queue_service.reverse_seat(int(ticket_id))
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'ticket': ticket})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/queue')
def get_queue():
    queue = queue_service.get_queue()
    return jsonify({'success': True, 'queue': queue})

@app.route('/api/tables')
def get_tables():
    tables = queue_service.get_tables()
    return jsonify({'success': True, 'tables': tables})

@app.route('/api/tables/<table_id>/clean', methods=['POST'])
def clean_table(table_id):
    try:
        table, err = queue_service.clean_table(table_id)
        if err:
            return jsonify({'error': err}), 400
        broadcast_update()
        return jsonify({'success': True, 'table': table})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/stats')
def get_stats():
    stats = queue_service.get_stats()
    return jsonify({'success': True, 'stats': stats})

@app.route('/api/recommend')
def recommend():
    people_count = int(request.args.get('people', 0))
    if people_count <= 0:
        return jsonify({'error': '人数必须大于0'}), 400

    recommended, options = queue_service.recommend_table_type(people_count)
    table_types = app.config['TABLE_TYPES']

    options_detail = []
    for opt in options:
        options_detail.append({
            'type': opt,
            'name': table_types[opt]['name'],
            'capacity': table_types[opt]['capacity'],
        })

    return jsonify({
        'success': True,
        'recommended': recommended,
        'recommended_name': table_types[recommended]['name'],
        'options': options_detail,
    })

@socketio.on('connect')
def handle_connect():
    queue = queue_service.get_queue()
    tables = queue_service.get_tables()
    stats = queue_service.get_stats()
    emit('queue_update', {
        'queue': queue,
        'tables': tables,
        'stats': stats,
    })

def background_task():
    with app.app_context():
        while True:
            try:
                timed_out = queue_service.check_call_timeouts()
                if timed_out:
                    broadcast_update()
            except Exception as e:
                logging.error(f'Background task error: {e}')

            try:
                notified = queue_service.check_ready_notify()
                if notified:
                    broadcast_update()
            except Exception as e:
                logging.error(f'Ready notify error: {e}')

            time.sleep(30)

if __name__ == '__main__':
    init_db(app)

    bg_thread = threading.Thread(target=background_task, daemon=True)
    bg_thread.start()

    socketio.run(app, host='0.0.0.0', port=5000, debug=False, allow_unsafe_werkzeug=True)
