import os

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
    DATABASE = os.environ.get('DATABASE', 'queue_system.db')
    SMS_PROVIDER = os.environ.get('SMS_PROVIDER', 'console')
    CALL_TIMEOUT_MINUTES = int(os.environ.get('CALL_TIMEOUT_MINUTES', 10))
    NOTIFY_THRESHOLD = int(os.environ.get('NOTIFY_THRESHOLD', 3))
    RECALL_INSERT_HEAD = os.environ.get('RECALL_INSERT_HEAD', 'false').lower() == 'true'

    TABLE_TYPES = {
        'A': {'name': '小桌', 'capacity': 2, 'tables': ['A1', 'A2', 'A3', 'A4', 'A5']},
        'B': {'name': '中桌', 'capacity': 4, 'tables': ['B1', 'B2', 'B3', 'B4', 'B5', 'B6']},
        'C': {'name': '大桌', 'capacity': 8, 'tables': ['C1', 'C2', 'C3']},
        'D': {'name': '包间', 'capacity': 10, 'tables': ['D1', 'D2']},
    }

    TICKET_STATUS = {
        'WAITING': 'waiting',
        'READY': 'ready',
        'CALLED': 'called',
        'SEATED': 'seated',
        'SKIPPED': 'skipped',
        'LEFT': 'left',
    }

    TABLE_STATUS = {
        'FREE': 'free',
        'OCCUPIED': 'occupied',
        'CLEANING': 'cleaning',
    }
