import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from maintenance.register_model_webhook import register

class RegistrationTests(unittest.TestCase):
    def env(self):
        return patch.dict(os.environ,dict(TELEGRAM_TOKEN='fake-token',TELEGRAM_WEBHOOK_SECRET='s'*32,
            TELEGRAM_MODELS_WEBHOOK_URL='https://worker.example/webhook'))
    def opener(self, results):
        results=iter(results)
        return Mock(side_effect=lambda *a,**kw:io.BytesIO(json.dumps(dict(ok=True,result=next(results))).encode()))
    def test_existing_other_receiver_is_not_overwritten(self):
        opener=self.opener([dict(url='https://other.example/')])
        with self.env(), self.assertRaises(ValueError): register(opener=opener)
        self.assertEqual(opener.call_count,1)
    def test_registration_is_checked_and_pending_messages_are_not_deleted(self):
        opener=self.opener([dict(url=''),True,dict(url='https://worker.example/webhook')])
        with self.env(): register(opener=opener)
        payload=json.loads(opener.call_args_list[1].args[0].data)
        self.assertFalse(payload['drop_pending_updates'])
        self.assertEqual(payload['allowed_updates'],['message'])
        self.assertEqual(opener.call_count,3)
    def test_request_errors_do_not_expose_bot_token(self):
        with self.env(), self.assertRaises(RuntimeError) as error:
            register(opener=Mock(side_effect=OSError('fake-token')))
        self.assertNotIn('fake-token',str(error.exception))
