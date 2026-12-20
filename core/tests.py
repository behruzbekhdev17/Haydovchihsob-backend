import io
import shutil
import tempfile
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from . import nlp, services
from .models import Driver, Record

User = get_user_model()

# Test rasmlari haqiqiy media/ papkaga tushmasin
_MEDIA = tempfile.mkdtemp()


def tearDownModule():
    shutil.rmtree(_MEDIA, ignore_errors=True)


def img(name='odo.png'):
    buf = io.BytesIO()
    Image.new('RGB', (4, 4), 'red').save(buf, 'PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


class NlpTests(TestCase):
    cars = ['Cobalt', 'Malibu']

    def check(self, text, kind, amount, car):
        p = nlp.parse_command(text, self.cars)
        self.assertEqual((p.kind, p.amount, p.car), (kind, amount, car), text)

    def test_phrases(self):
        self.check("cobaltga benzin quydim 20 ming so'mli", 'benzin', 20000, 'Cobalt')
        self.check('kobaltga benzin quydim yigirma ming', 'benzin', 20000, 'Cobalt')
        self.check('taksidan 10000 daromad', 'taksi', 10000, None)
        self.check('taksi 10 000 som topdim', 'taksi', 10000, None)
        self.check('malibuga moy almashtirdim 350 ming', 'moy', 350000, 'Malibu')
        self.check('benzin 1.5 mln', 'benzin', 1_500_000, None)
        self.check('gaz quydim 45.000 somga', 'gaz', 45000, None)
        self.check('бензин қуйдим 20 минг сўм кобалтга', 'benzin', 20000, 'Cobalt')
        self.check('малибуга мой алмаштирдим уч юз эллик минг', 'moy', 350000, 'Malibu')
        self.check('ikki yuz ellik ming benzin', 'benzin', 250000, None)
        self.check('bir yarim million taksi', 'taksi', 1_500_000, None)
        self.check('benzin 20k', 'benzin', 20000, None)

    def test_not_understood(self):
        self.check('salom', None, None, None)
        self.check('benzin quydim bir marta', 'benzin', None, None)
        self.check('gazeta oldim 5000', None, 5000, None)  # "gazeta" gaz emas


@override_settings(MEDIA_ROOT=_MEDIA)
class ApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('haydovchi1', password='pw12345!')
        self.driver = Driver.objects.create(user=self.user, telegram_id=1, phone='+998900000001')
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=self.user).key}')

    def add_car(self, name='Cobalt', km=100000, **extra):
        return self.client.post('/api/cars/', {'name': name, 'km': km, 'photo': img(), **extra}, format='multipart')

    def rec(self, kind, amount):
        return self.client.post('/api/records/', {'type': kind, 'amount': amount}, format='json')

    def test_login_and_me(self):
        c = APIClient()
        r = c.post('/api/auth/login/', {'username': 'haydovchi1', 'password': 'pw12345!'}, format='json')
        self.assertEqual(r.status_code, 200)
        c.credentials(HTTP_AUTHORIZATION=f"Token {r.data['token']}")
        self.assertEqual(c.get('/api/auth/me/').data['username'], 'haydovchi1')  # refreshdan keyin ham ishlaydi
        self.assertEqual(APIClient().get('/api/auth/me/').status_code, 401)
        bad = c.post('/api/auth/login/', {'username': 'haydovchi1', 'password': 'x'}, format='json')
        self.assertEqual(bad.status_code, 400)

    def test_first_car_is_active_and_logs_odometer(self):
        r = self.add_car('Cobalt', 125400)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertTrue(r.data['is_active'])
        cid = r.data['id']
        hist = self.client.get(f'/api/cars/{cid}/history/').data
        self.assertEqual([h['type'] for h in hist], ['odometer'])
        self.assertEqual(hist[0]['data']['km'], 125400)
        self.assertEqual(hist[0]['data']['kind'], 'car_added')

    def test_records_change_profit_and_appear_in_history(self):
        cid = self.add_car().data['id']
        self.assertEqual(self.rec('benzin', 20000).status_code, 201)
        self.assertEqual(self.rec('moy', 5000).status_code, 201)
        self.assertEqual(self.rec('taksi', 10000).status_code, 201)

        s = self.client.get('/api/summary/').data
        self.assertEqual((s['income'], s['expense'], s['profit']), (10000, 25000, -15000))
        self.assertEqual(s['car']['id'], cid)

        today = self.client.get('/api/records/?today=1').data
        self.assertEqual(len(today), 3)

        hist = self.client.get(f'/api/cars/{cid}/history/').data
        kinds = sorted(h['data'].get('type') or h['data']['kind'] for h in hist)
        self.assertEqual(kinds, ['benzin', 'car_added', 'moy', 'taksi'])  # umumiy tarixda hammasi bor

    def test_new_car_has_empty_history_and_switch_keeps_data_separate(self):
        cobalt = self.add_car('Cobalt', 100000).data['id']
        self.rec('benzin', 20000)

        malibu = self.add_car('Malibu', 50000, activate='true').data
        self.assertTrue(malibu['is_active'])
        self.assertFalse(self.client.get('/api/cars/').data[0]['is_active'])

        s = self.client.get('/api/summary/').data
        self.assertEqual((s['income'], s['expense'], s['profit']), (0, 0, 0))
        self.assertEqual(self.client.get('/api/records/?today=1').data, [])
        # Malibuning tarixida faqat o'zining probegi bor, Cobaltning benzini aralashmaydi
        hist = self.client.get(f"/api/cars/{malibu['id']}/history/").data
        self.assertEqual([h['type'] for h in hist], ['odometer'])

        self.rec('benzin', 7000)
        self.assertEqual(self.client.get('/api/summary/').data['expense'], 7000)

        self.assertEqual(self.client.post(f'/api/cars/{cobalt}/activate/').status_code, 200)
        self.assertEqual(self.client.get('/api/summary/').data['expense'], 20000)

    def test_second_car_not_active_unless_asked(self):
        self.add_car('Cobalt')
        r = self.add_car('Malibu')
        self.assertFalse(r.data['is_active'])
        self.assertEqual(self.driver.active_car.name, 'Cobalt')

    def test_duplicate_car_name_rejected(self):
        self.add_car('Cobalt')
        self.assertEqual(self.add_car('cobalt').status_code, 400)

    def test_old_records_adopted_by_first_car(self):
        self.rec('benzin', 1000)  # mashina yo'q paytida yozilgan
        cid = self.add_car().data['id']
        self.assertEqual(Record.objects.get().car_id, cid)

    def test_cannot_touch_other_drivers_data(self):
        other = User.objects.create_user('boshqa', password='x')
        d2 = Driver.objects.create(user=other, telegram_id=2, phone='+998900000002')
        car2 = services.add_car(d2, 'Gentra', 1, img())
        self.assertEqual(self.client.post(f'/api/cars/{car2.id}/activate/').status_code, 400)
        self.assertEqual(self.client.get(f'/api/cars/{car2.id}/history/').status_code, 400)

    def test_delete_record(self):
        self.add_car()
        rid = self.rec('benzin', 20000).data['id']
        self.assertEqual(self.client.delete(f'/api/records/{rid}/').status_code, 204)
        self.assertEqual(self.client.get('/api/summary/').data['profit'], 0)

    def test_amount_validation(self):
        self.assertEqual(self.rec('benzin', 0).status_code, 400)
        self.assertEqual(self.rec('boshqa', 100).status_code, 400)

    def test_trip_flow_logs_odometer(self):
        r = self.client.post('/api/trips/', {'start_km': 1, 'start_photo': img()}, format='multipart')
        self.assertEqual(r.status_code, 400)  # mashina yo'q

        cid = self.add_car('Cobalt', 1000).data['id']
        t = self.client.post('/api/trips/', {'start_km': 1000, 'start_photo': img()}, format='multipart')
        self.assertEqual(t.status_code, 201, t.data)
        again = self.client.post('/api/trips/', {'start_km': 1000, 'start_photo': img()}, format='multipart')
        self.assertEqual(again.status_code, 400)

        low = self.client.post(f"/api/trips/{t.data['id']}/finish/", {'end_km': 900, 'end_photo': img()}, format='multipart')
        self.assertEqual(low.status_code, 400)
        ok = self.client.post(f"/api/trips/{t.data['id']}/finish/", {'end_km': 1060, 'end_photo': img()}, format='multipart')
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertEqual(ok.data['distance'], 60)

        self.assertEqual(self.client.get('/api/cars/').data[0]['current_km'], 1060)
        self.assertEqual(self.client.get('/api/summary/').data['km'], 60)
        kinds = [h['data']['kind'] for h in self.client.get(f'/api/cars/{cid}/history/').data]
        self.assertEqual(sorted(kinds), ['car_added', 'trip_end', 'trip_start'])

    def test_today_uses_tashkent_date(self):
        self.add_car()
        rid = self.rec('taksi', 1000).data['id']
        self.assertEqual(Record.objects.get(pk=rid).date, timezone.localdate())
        self.assertEqual(timezone.get_current_timezone_name(), 'Asia/Tashkent')

    def test_month_summary_accumulates_across_days(self):
        cid = self.add_car().data['id']
        car = self.driver.cars.get(pk=cid)
        today = timezone.localdate()

        Record.objects.create(driver=self.driver, car=car, type='taksi', amount=16000, date=today - timedelta(days=1))
        Record.objects.create(driver=self.driver, car=car, type='taksi', amount=24000, date=today)

        s = self.client.get('/api/summary/').data
        self.assertEqual(s['profit'], 24000)
        self.assertEqual(s['monthly_profit'], 40000)
        self.assertEqual(s['month']['profit'], 40000)


@override_settings(MEDIA_ROOT=_MEDIA)
class BotTests(TestCase):
    """Bot mantiqi (Telegram'ga ulanmasdan): matn va ovozdan yozuv yaratish."""

    def setUp(self):
        # runbot import paytida token talab qiladi; testda soxta token yetarli
        with override_settings(TELEGRAM_BOT_TOKEN='123:test'):
            from core.management.commands import runbot

        self.runbot = runbot
        runbot.bot = MagicMock()  # haqiqiy Telegram'ga so'rov ketmasin
        user = User.objects.create_user('h', password='x')
        self.driver = Driver.objects.create(user=user, telegram_id=7, phone='+998911111111')
        self.cobalt = services.add_car(self.driver, 'Cobalt', 100000, img())
        self.malibu = services.add_car(self.driver, 'Malibu', 50000, img())

    def sent(self):
        return '\n'.join(str(c.args[1]) for c in self.runbot.bot.send_message.call_args_list)

    def test_text_goes_to_named_car_and_reduces_profit(self):
        self.assertTrue(self.runbot.handle_free_text(1, self.driver, "malibuga benzin quydim 20 ming so'mli"))
        rec = Record.objects.get()
        self.assertEqual((rec.car_id, rec.type, rec.amount), (self.malibu.id, 'benzin', 20000))
        self.assertIn('−20 000', self.sent())
        self.assertEqual(services.day_summary(self.driver, self.malibu)['profit'], -20000)
        self.assertEqual(services.day_summary(self.driver, self.cobalt)['profit'], 0)

    def test_no_car_named_uses_active_car(self):
        self.runbot.handle_free_text(1, self.driver, 'taksidan 10000 daromad')
        rec = Record.objects.get()
        self.assertEqual((rec.car_id, rec.type, rec.amount), (self.cobalt.id, 'taksi', 10000))
        self.assertIn('10 000', self.sent())

    def test_amount_without_kind_asks(self):
        self.assertTrue(self.runbot.handle_free_text(1, self.driver, '50 ming'))
        self.assertEqual(Record.objects.count(), 0)
        self.assertTrue(self.runbot.bot.send_message.call_args.kwargs['reply_markup'])

    def test_gibberish_not_handled(self):
        self.assertFalse(self.runbot.handle_free_text(1, self.driver, 'salom qalaysan'))

    @override_settings(STT_API_KEY='k')
    def test_voice_message(self):
        self.runbot.bot.get_file.return_value = SimpleNamespace(file_path='v.ogg')
        self.runbot.bot.download_file.return_value = b'ogg'
        m = SimpleNamespace(
            chat=SimpleNamespace(id=1),
            from_user=SimpleNamespace(id=7),
            voice=SimpleNamespace(file_id='f'),
            audio=None,
        )
        with patch('core.stt.transcribe', return_value="Cobaltga benzin quydim 20 ming so'mli") as tr:
            self.runbot.on_voice(m)
        self.assertEqual(tr.call_args.kwargs['hint_words'], ['Cobalt', 'Malibu'])
        rec = Record.objects.get()
        self.assertEqual((rec.car_id, rec.type, rec.amount), (self.cobalt.id, 'benzin', 20000))
        self.assertIn('Eshitdim', self.sent())

    @override_settings(STT_API_KEY='')
    def test_voice_without_stt_key_explains(self):
        m = SimpleNamespace(chat=SimpleNamespace(id=1), from_user=SimpleNamespace(id=7), voice=SimpleNamespace(file_id='f'), audio=None)
        self.runbot.on_voice(m)
        self.assertEqual(Record.objects.count(), 0)
        self.assertIn('STT_API_KEY', self.sent())

    def test_undo_callback_deletes_record(self):
        self.runbot.handle_free_text(1, self.driver, 'benzin 20000')
        rec = Record.objects.get()
        call = SimpleNamespace(
            id='c', data=f'undo:{rec.id}', from_user=SimpleNamespace(id=7),
            message=SimpleNamespace(chat=SimpleNamespace(id=1), message_id=5),
        )
        self.runbot.on_callback(call)
        self.assertEqual(Record.objects.count(), 0)

    def test_switch_car_callback(self):
        call = SimpleNamespace(
            id='c', data=f'car:{self.malibu.id}', from_user=SimpleNamespace(id=7),
            message=SimpleNamespace(chat=SimpleNamespace(id=1), message_id=5),
        )
        self.runbot.on_callback(call)
        self.assertEqual(self.driver.active_car.id, self.malibu.id)
