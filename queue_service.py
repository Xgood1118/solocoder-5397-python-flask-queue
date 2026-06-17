import sqlite3
from datetime import datetime, timedelta
from flask import current_app
from database import get_db, get_db_lock
import logging

logger = logging.getLogger(__name__)

def _now_str():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def _record_event(db, ticket_id=None, table_id=None, event_type=None,
                  from_status=None, to_status=None, note=None):
    db.execute(
        '''INSERT INTO events (ticket_id, table_id, event_type, from_status, to_status, note)
           VALUES (?, ?, ?, ?, ?, ?)''',
        (ticket_id, table_id, event_type, from_status, to_status, note)
    )

def _log_sms(db, phone, ticket_id, message, provider):
    db.execute(
        'INSERT INTO sms_logs (phone, ticket_id, message, provider, status) VALUES (?, ?, ?, ?, ?)',
        (phone, ticket_id, message, provider, 'sent')
    )

def recommend_table_type(people_count):
    table_types = current_app.config['TABLE_TYPES']
    type_order = ['A', 'B', 'C', 'D']

    recommended = None
    options = []

    for t in type_order:
        info = table_types[t]
        if info['capacity'] >= people_count:
            if recommended is None:
                recommended = t
            options.append(t)

    if recommended is None:
        recommended = 'D'
        options = ['D']

    return recommended, options

def get_next_ticket_number(db, table_type):
    today = datetime.now().strftime('%Y%m%d')
    prefix = table_type

    row = db.execute(
        "SELECT MAX(ticket_number) as max_num FROM tickets WHERE ticket_number LIKE ?",
        (f"{prefix}{today}%",)
    ).fetchone()

    if row['max_num'] is None:
        seq = 1
    else:
        num_str = row['max_num'][len(prefix) + 8:]
        seq = int(num_str) + 1

    return f"{prefix}{today}{seq:03d}"

def create_ticket(people_count, phone=None, table_type=None, accept_upgrade=False):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            if table_type is None:
                table_type, _ = recommend_table_type(people_count)

            ticket_number = get_next_ticket_number(db, table_type)

            waiting_count = db.execute(
                "SELECT COUNT(*) as cnt FROM tickets WHERE table_type = ? AND status IN ('waiting', 'ready')",
                (table_type,)
            ).fetchone()['cnt']

            queue_position = waiting_count + 1

            cursor = db.execute(
                '''INSERT INTO tickets (ticket_number, table_type, people_count, phone, status,
                                       accept_upgrade, queue_position)
                   VALUES (?, ?, ?, ?, 'waiting', ?, ?)''',
                (ticket_number, table_type, people_count, phone, 1 if accept_upgrade else 0, queue_position)
            )
            ticket_id = cursor.lastrowid

            _record_event(db, ticket_id=ticket_id, event_type='create',
                          from_status=None, to_status='waiting',
                          note=f'取号成功，人数{people_count}')

            db.commit()

            ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()

            sms = current_app.sms_provider
            if phone:
                msg = f'您已成功取号，号码为{ticket_number}，当前前方有{queue_position - 1}桌等待'
                try:
                    sms.send(phone, msg, ticket_id)
                    _log_sms(db, phone, ticket_id, msg, sms.name)
                    db.commit()
                except Exception as e:
                    logger.error(f'SMS send failed: {e}')

            return dict(ticket)

        except Exception as e:
            db.rollback()
            raise e

def get_ticket(ticket_id):
    db = get_db()
    ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
    return dict(ticket) if ticket else None

def get_ticket_by_number(ticket_number):
    db = get_db()
    ticket = db.execute('SELECT * FROM tickets WHERE ticket_number = ?', (ticket_number,)).fetchone()
    return dict(ticket) if ticket else None

def get_queue():
    db = get_db()
    table_types = current_app.config['TABLE_TYPES']
    result = {}

    for type_code in table_types.keys():
        tickets = db.execute(
            '''SELECT * FROM tickets
               WHERE table_type = ? AND status IN ('waiting', 'ready', 'called')
               ORDER BY
                 CASE status
                   WHEN 'called' THEN 1
                   WHEN 'ready' THEN 2
                   WHEN 'waiting' THEN 3
                 END,
                 id ASC''',
            (type_code,)
        ).fetchall()
        result[type_code] = [dict(t) for t in tickets]

    return result

def get_tables():
    db = get_db()
    tables = db.execute('SELECT * FROM tables ORDER BY id').fetchall()
    return [dict(t) for t in tables]

def get_tables_by_type(table_type=None):
    db = get_db()
    if table_type:
        tables = db.execute(
            'SELECT * FROM tables WHERE table_type = ? ORDER BY id',
            (table_type,)
        ).fetchall()
    else:
        tables = db.execute('SELECT * FROM tables ORDER BY id').fetchall()
    return [dict(t) for t in tables]

def call_next_ticket(table_type=None, table_id=None):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            if table_id:
                table = db.execute('SELECT * FROM tables WHERE id = ?', (table_id,)).fetchone()
                if not table:
                    return None, '桌台不存在'
                if table['status'] != 'free':
                    return None, '桌台非空闲状态'
                table_type = table['table_type']
            elif table_type:
                table = db.execute(
                    "SELECT * FROM tables WHERE table_type = ? AND status = 'free' ORDER BY id LIMIT 1",
                    (table_type,)
                ).fetchone()
                if not table:
                    return None, '该类型无空闲桌台'
            else:
                return None, '请指定桌型或桌号'

            ticket = db.execute(
                '''SELECT * FROM tickets
                   WHERE table_type = ? AND status IN ('waiting', 'ready')
                   ORDER BY
                     CASE status WHEN 'ready' THEN 1 WHEN 'waiting' THEN 2 END,
                     id ASC LIMIT 1''',
                (table_type,)
            ).fetchone()

            if not ticket:
                upgrade_ticket = db.execute(
                    '''SELECT * FROM tickets
                       WHERE table_type = ? AND status IN ('waiting', 'ready') AND accept_upgrade = 1
                       ORDER BY
                         CASE status WHEN 'ready' THEN 1 WHEN 'waiting' THEN 2 END,
                         id ASC LIMIT 1''',
                    (_get_lower_type(table_type),)
                ).fetchone() if _get_lower_type(table_type) else None

                if upgrade_ticket:
                    ticket = upgrade_ticket
                    note = '升档安排'
                else:
                    return None, '暂无等待中的号码'
            else:
                note = '正常叫号'

            old_status = ticket['status']

            db.execute(
                '''UPDATE tickets SET status = 'called', table_id = ?, called_at = ?,
                   updated_at = ? WHERE id = ?''',
                (table['id'], _now_str(), _now_str(), ticket['id'])
            )

            db.execute(
                '''UPDATE tables SET status = 'occupied', current_ticket_id = ? WHERE id = ?''',
                (ticket['id'], table['id'])
            )

            _record_event(db, ticket_id=ticket['id'], table_id=table['id'],
                          event_type='call', from_status=old_status, to_status='called',
                          note=note)

            db.commit()

            updated_ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket['id'],)).fetchone()

            sms = current_app.sms_provider
            if ticket['phone']:
                msg = f'请{ticket["ticket_number"]}号到{table["id"]}桌入座'
                try:
                    sms.send(ticket['phone'], msg, ticket['id'])
                    _log_sms(db, ticket['phone'], ticket['id'], msg, sms.name)
                    db.commit()
                except Exception as e:
                    logger.error(f'SMS send failed: {e}')

            _recalculate_queue_positions(db, table_type)

            return dict(updated_ticket), None

        except Exception as e:
            db.rollback()
            raise e

def _get_lower_type(table_type):
    order = ['A', 'B', 'C', 'D']
    idx = order.index(table_type) if table_type in order else -1
    if idx > 0:
        return order[idx - 1]
    return None

def _recalculate_queue_positions(db, table_type):
    tickets = db.execute(
        '''SELECT id FROM tickets
           WHERE table_type = ? AND status IN ('waiting', 'ready')
           ORDER BY id ASC''',
        (table_type,)
    ).fetchall()

    for i, t in enumerate(tickets, 1):
        db.execute('UPDATE tickets SET queue_position = ? WHERE id = ?', (i, t['id']))

def seat_ticket(ticket_id):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            if not ticket:
                return None, '号码不存在'
            if ticket['status'] not in ('called', 'ready'):
                return None, '当前状态不能入座'

            old_status = ticket['status']

            db.execute(
                '''UPDATE tickets SET status = 'seated', seated_at = ?, updated_at = ?
                   WHERE id = ?''',
                (_now_str(), _now_str(), ticket_id)
            )

            _record_event(db, ticket_id=ticket_id, table_id=ticket['table_id'],
                          event_type='seat', from_status=old_status, to_status='seated',
                          note='客人入座')

            db.commit()

            updated = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            return dict(updated), None

        except Exception as e:
            db.rollback()
            raise e

def skip_ticket(ticket_id):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            if not ticket:
                return None, '号码不存在'
            if ticket['status'] not in ('called', 'ready', 'waiting'):
                return None, '当前状态不能过号'

            old_status = ticket['status']
            table_id = ticket['table_id']

            db.execute(
                '''UPDATE tickets SET status = 'skipped', table_id = NULL, updated_at = ?
                   WHERE id = ?''',
                (_now_str(), ticket_id)
            )

            if table_id:
                db.execute(
                    "UPDATE tables SET status = 'free', current_ticket_id = NULL WHERE id = ?",
                    (table_id,)
                )

            _record_event(db, ticket_id=ticket_id, table_id=table_id,
                          event_type='skip', from_status=old_status, to_status='skipped',
                          note='过号')

            db.commit()

            sms = current_app.sms_provider
            if ticket['phone']:
                msg = f'您的{ticket["ticket_number"]}号已过号，如需重新排队请回复R'
                try:
                    sms.send(ticket['phone'], msg, ticket_id)
                    _log_sms(db, ticket['phone'], ticket_id, msg, sms.name)
                    db.commit()
                except Exception as e:
                    logger.error(f'SMS send failed: {e}')

            _recalculate_queue_positions(db, ticket['table_type'])

            updated = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            return dict(updated), None

        except Exception as e:
            db.rollback()
            raise e

def recall_ticket(ticket_id, insert_head=None):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            if not ticket:
                return None, '号码不存在'
            if ticket['status'] != 'skipped':
                return None, '只有过号的号码才能重新排队'

            if insert_head is None:
                insert_head = current_app.config['RECALL_INSERT_HEAD']

            old_status = ticket['status']
            table_type = ticket['table_type']

            if insert_head:
                waiting_count = db.execute(
                    "SELECT COUNT(*) as cnt FROM tickets WHERE table_type = ? AND status IN ('waiting', 'ready')",
                    (table_type,)
                ).fetchone()['cnt']
                new_position = 1

                db.execute(
                    '''UPDATE tickets SET status = 'waiting', queue_position = ?, updated_at = ?
                       WHERE id = ?''',
                    (new_position, _now_str(), ticket_id)
                )

                db.execute(
                    '''UPDATE tickets SET queue_position = queue_position + 1
                       WHERE table_type = ? AND status IN ('waiting', 'ready') AND id != ?''',
                    (table_type, ticket_id)
                )
                note = '重新加入队列头部'
            else:
                waiting_count = db.execute(
                    "SELECT COUNT(*) as cnt FROM tickets WHERE table_type = ? AND status IN ('waiting', 'ready')",
                    (table_type,)
                ).fetchone()['cnt']
                new_position = waiting_count + 1

                db.execute(
                    '''UPDATE tickets SET status = 'waiting', queue_position = ?, updated_at = ?
                       WHERE id = ?''',
                    (new_position, _now_str(), ticket_id)
                )
                note = '重新加入队列尾部'

            _record_event(db, ticket_id=ticket_id, event_type='recall',
                          from_status=old_status, to_status='waiting', note=note)

            db.commit()

            updated = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            return dict(updated), None

        except Exception as e:
            db.rollback()
            raise e

def leave_ticket(ticket_id):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            if not ticket:
                return None, '号码不存在'
            if ticket['status'] != 'seated':
                return None, '只有已入座的号码才能离店'

            old_status = ticket['status']
            table_id = ticket['table_id']

            db.execute(
                '''UPDATE tickets SET status = 'left', updated_at = ? WHERE id = ?''',
                (_now_str(), ticket_id)
            )

            if table_id:
                db.execute(
                    "UPDATE tables SET status = 'cleaning', current_ticket_id = NULL WHERE id = ?",
                    (table_id,)
                )

            _record_event(db, ticket_id=ticket_id, table_id=table_id,
                          event_type='leave', from_status=old_status, to_status='left',
                          note='客人离店')

            db.commit()

            updated = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            return dict(updated), None

        except Exception as e:
            db.rollback()
            raise e

def clean_table(table_id):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            table = db.execute('SELECT * FROM tables WHERE id = ?', (table_id,)).fetchone()
            if not table:
                return None, '桌台不存在'
            if table['status'] != 'cleaning':
                return None, '桌台非待清理状态'

            old_status = table['status']

            db.execute(
                "UPDATE tables SET status = 'free', current_ticket_id = NULL WHERE id = ?",
                (table_id,)
            )

            _record_event(db, table_id=table_id, event_type='clean',
                          from_status=old_status, to_status='free', note='桌台清理完成')

            db.commit()

            updated = db.execute('SELECT * FROM tables WHERE id = ?', (table_id,)).fetchone()
            return dict(updated), None

        except Exception as e:
            db.rollback()
            raise e

def reverse_seat(ticket_id):
    db = get_db()
    lock = get_db_lock()

    with lock:
        try:
            ticket = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            if not ticket:
                return None, '号码不存在'
            if ticket['status'] != 'seated':
                return None, '只有已入座的状态可以回退'

            old_status = ticket['status']
            table_id = ticket['table_id']

            db.execute(
                '''UPDATE tickets SET status = 'called', updated_at = ? WHERE id = ?''',
                (_now_str(), ticket_id)
            )

            _record_event(db, ticket_id=ticket_id, table_id=table_id,
                          event_type='reverse_seat', from_status=old_status, to_status='called',
                          note='回退入座操作')

            db.commit()

            updated = db.execute('SELECT * FROM tickets WHERE id = ?', (ticket_id,)).fetchone()
            return dict(updated), None

        except Exception as e:
            db.rollback()
            raise e

def get_stats():
    db = get_db()

    total_tickets = db.execute(
        "SELECT COUNT(*) as cnt FROM tickets WHERE date(created_at) = date('now', 'localtime')"
    ).fetchone()['cnt']

    seated_count = db.execute(
        "SELECT COUNT(*) as cnt FROM tickets WHERE status = 'seated' AND date(created_at) = date('now', 'localtime')"
    ).fetchone()['cnt']

    left_count = db.execute(
        "SELECT COUNT(*) as cnt FROM tickets WHERE status = 'left' AND date(created_at) = date('now', 'localtime')"
    ).fetchone()['cnt']

    skipped_count = db.execute(
        "SELECT COUNT(*) as cnt FROM tickets WHERE status = 'skipped' AND date(created_at) = date('now', 'localtime')"
    ).fetchone()['cnt']

    waiting_count = db.execute(
        "SELECT COUNT(*) as cnt FROM tickets WHERE status IN ('waiting', 'ready') AND date(created_at) = date('now', 'localtime')"
    ).fetchone()['cnt']

    avg_wait_rows = db.execute(
        '''SELECT AVG(strftime('%s', seated_at) - strftime('%s', created_at)) as avg_wait
           FROM tickets
           WHERE status IN ('seated', 'left') AND seated_at IS NOT NULL
           AND date(created_at) = date('now', 'localtime')'''
    ).fetchone()

    avg_wait_seconds = avg_wait_rows['avg_wait'] if avg_wait_rows['avg_wait'] else 0
    avg_wait_minutes = round(avg_wait_seconds / 60, 1) if avg_wait_seconds else 0

    total_processed = left_count + skipped_count + seated_count
    skip_rate = round((skipped_count / total_processed * 100), 1) if total_processed > 0 else 0

    table_stats = {}
    tables = get_tables()
    for t in tables:
        tt = t['table_type']
        if tt not in table_stats:
            table_stats[tt] = {'total': 0, 'free': 0, 'occupied': 0, 'cleaning': 0}
        table_stats[tt]['total'] += 1
        table_stats[tt][t['status']] += 1

    return {
        'total_tickets': total_tickets,
        'waiting': waiting_count,
        'seated': seated_count,
        'left': left_count,
        'skipped': skipped_count,
        'avg_wait_minutes': avg_wait_minutes,
        'skip_rate': skip_rate,
        'table_stats': table_stats,
    }

def check_call_timeouts():
    db = get_db()
    lock = get_db_lock()
    timeout_minutes = current_app.config['CALL_TIMEOUT_MINUTES']
    timeout_time = datetime.now() - timedelta(minutes=timeout_minutes)

    timed_out = []

    with lock:
        try:
            tickets = db.execute(
                '''SELECT * FROM tickets WHERE status = 'called' AND called_at IS NOT NULL
                   AND called_at <= ?''',
                (timeout_time.strftime('%Y-%m-%d %H:%M:%S'),)
            ).fetchall()

            for ticket in tickets:
                result, err = skip_ticket(ticket['id'])
                if result:
                    timed_out.append(result)

            return timed_out

        except Exception as e:
            logger.error(f'Error checking call timeouts: {e}')
            return timed_out

def check_ready_notify():
    db = get_db()
    threshold = current_app.config['NOTIFY_THRESHOLD']
    sms = current_app.sms_provider
    table_types = current_app.config['TABLE_TYPES']
    notified = []

    for type_code in table_types.keys():
        tickets = db.execute(
            '''SELECT * FROM tickets
               WHERE table_type = ? AND status = 'waiting'
               ORDER BY id ASC LIMIT ?''',
            (type_code, threshold + 5)
        ).fetchall()

        for i, ticket in enumerate(tickets):
            if i < threshold and ticket['phone']:
                already_notified = db.execute(
                    '''SELECT 1 FROM events WHERE ticket_id = ? AND event_type = 'ready_notify' LIMIT 1''',
                    (ticket['id'],)
                ).fetchone()

                if not already_notified:
                    db.execute(
                        "UPDATE tickets SET status = 'ready', updated_at = ? WHERE id = ?",
                        (_now_str(), ticket['id'])
                    )

                    _record_event(db, ticket_id=ticket['id'], event_type='ready_notify',
                                  from_status='waiting', to_status='ready',
                                  note=f'前方仅剩{i}位，发送提醒')

                    msg = f'您的{ticket["ticket_number"]}号还有{i}位就到，请提前回到前台'
                    try:
                        sms.send(ticket['phone'], msg, ticket['id'])
                        _log_sms(db, ticket['phone'], ticket['id'], msg, sms.name)
                    except Exception as e:
                        logger.error(f'SMS send failed: {e}')

                    notified.append(dict(ticket))

    db.commit()
    return notified
