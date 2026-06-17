from abc import ABC, abstractmethod
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

class SmsProvider(ABC):
    @abstractmethod
    def send(self, phone, message, ticket_id=None):
        pass

class ConsoleSmsProvider(SmsProvider):
    def __init__(self):
        self.name = 'console'

    def send(self, phone, message, ticket_id=None):
        log_msg = f'[SMS] {phone}: {message}'
        logger.info(log_msg)
        print(log_msg)
        return True, 'console_logged'

class AliyunSmsProvider(SmsProvider):
    def __init__(self, access_key, secret_key, sign_name, template_code):
        self.name = 'aliyun'
        self.access_key = access_key
        self.secret_key = secret_key
        self.sign_name = sign_name
        self.template_code = template_code

    def send(self, phone, message, ticket_id=None):
        logger.warning('Aliyun SMS not fully implemented, falling back to console')
        log_msg = f'[SMS][Aliyun] {phone}: {message}'
        print(log_msg)
        return True, 'simulated'

class TencentSmsProvider(SmsProvider):
    def __init__(self, secret_id, secret_key, sdk_app_id, template_id):
        self.name = 'tencent'
        self.secret_id = secret_id
        self.secret_key = secret_key
        self.sdk_app_id = sdk_app_id
        self.template_id = template_id

    def send(self, phone, message, ticket_id=None):
        logger.warning('Tencent SMS not fully implemented, falling back to console')
        log_msg = f'[SMS][Tencent] {phone}: {message}'
        print(log_msg)
        return True, 'simulated'

class TwilioSmsProvider(SmsProvider):
    def __init__(self, account_sid, auth_token, from_number):
        self.name = 'twilio'
        self.account_sid = account_sid
        self.auth_token = auth_token
        self.from_number = from_number

    def send(self, phone, message, ticket_id=None):
        logger.warning('Twilio SMS not fully implemented, falling back to console')
        log_msg = f'[SMS][Twilio] {phone}: {message}'
        print(log_msg)
        return True, 'simulated'

def create_sms_provider(provider_name, **kwargs):
    providers = {
        'console': ConsoleSmsProvider,
        'aliyun': AliyunSmsProvider,
        'tencent': TencentSmsProvider,
        'twilio': TwilioSmsProvider,
    }
    provider_cls = providers.get(provider_name.lower(), ConsoleSmsProvider)
    return provider_cls(**kwargs) if provider_cls != ConsoleSmsProvider else provider_cls()
