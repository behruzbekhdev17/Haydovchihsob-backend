import logging
import os
from urllib.parse import urlparse

import requests
from django.conf import settings

log = logging.getLogger(__name__)


class STTError(Exception):
    """Ovozni matnga aylantirishda xato. Matni foydalanuvchiga ko'rsatiladi."""


AISHA_DEFAULT_URL = 'https://back.aisha.group'
TIMEOUT = 60


def _get(name, default=''):
    """settings dan oladi; bo'sh bo'lsa STT_* o'rniga VOICELAB_* muhit o'zgaruvchisiga qaraydi."""
    value = getattr(settings, name, '') or ''
    if not value and name.startswith('STT_'):
        value = os.environ.get('VOICELAB_' + name[4:], '')
    return str(value or default).strip()


def is_configured():
    return bool(_get('STT_API_KEY'))


def transcribe(audio, hint_words=None):
    """Telegram ovozini (ogg/opus bytes) matnga aylantiradi."""
    if not is_configured():
        raise STTError("STT_API_KEY sozlanmagan.")

    provider = _get('STT_PROVIDER', 'aisha').lower()
    if provider == 'aisha':
        text = _aisha(audio)
    elif provider == 'elevenlabs':
        text = _elevenlabs(audio)
    elif provider == 'openai':
        text = _openai(audio, hint_words)
    else:
        raise STTError(f"Noma'lum STT provayder: {provider}")

    text = (text or '').strip()
    if not text:
        raise STTError("Ovozdan matn chiqmadi.")
    return text


def _post(url, **kwargs):
    try:
        return requests.post(url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as e:
        log.error('STT ulanish xatosi: %s (%s)', url, e)
        raise STTError("Ovoz xizmatiga ulanib bo'lmadi.")


def _json(resp):
    try:
        return resp.json()
    except ValueError:
        raise STTError("Ovoz xizmati noto'g'ri javob qaytardi.")


def _aisha_base():
    """Faqat https://host qismini oladi: STT_BASE_URL ichidagi ortiqcha yo'l (/api/v1 va h.k.) kesiladi."""
    raw = _get('STT_BASE_URL') or AISHA_DEFAULT_URL
    if '://' not in raw:
        raw = 'https://' + raw
    p = urlparse(raw)
    return f'{p.scheme}://{p.netloc}'


def _aisha(audio):
    url = f'{_aisha_base()}/api/v1/stt/post/'
    resp = _post(
        url,
        headers={'X-Api-Key': _get('STT_API_KEY'), 'Accept-Language': 'uz'},
        files={'audio': ('voice.ogg', audio, 'audio/ogg')},
        data={'language': _get('STT_LANGUAGE', 'uz'), 'has_diarization': 'false'},
    )
    if resp.status_code != 200:
        # aniq sababni terminalda ko'rish uchun
        log.error('AISHA URL: %s', resp.url)
        log.error('AISHA XATO: %s %s', resp.status_code, resp.text[:500])
    if resp.status_code == 402:
        raise STTError("Aisha balansida mablag' yetarli emas.")
    if resp.status_code == 401:
        raise STTError("Aisha API kaliti noto'g'ri.")
    if resp.status_code == 403:
        raise STTError("Aisha: ruxsat yo'q yoki limit tugagan.")
    if resp.status_code == 404:
        raise STTError("Ovoz xizmati manzili topilmadi (404). STT_BASE_URL ni tekshiring.")
    if resp.status_code == 503:
        raise STTError("Ovoz xizmati vaqtincha ishlamayapti.")
    if resp.status_code != 200:
        raise STTError(f"Ovoz xizmati xatosi ({resp.status_code}).")
    return _json(resp).get('transcript', '')


def _elevenlabs(audio):
    base = (_get('STT_BASE_URL') or 'https://api.elevenlabs.io').rstrip('/')
    lang = _get('STT_LANGUAGE', 'uz')
    lang = {'uz': 'uzb', 'ru': 'rus', 'en': 'eng'}.get(lang, lang)
    resp = _post(
        f'{base}/v1/speech-to-text',
        headers={'xi-api-key': _get('STT_API_KEY')},
        files={'file': ('voice.ogg', audio, 'audio/ogg')},
        data={'model_id': _get('STT_MODEL', 'scribe_v1'), 'language_code': lang},
    )
    if resp.status_code != 200:
        raise STTError(f"Ovoz xizmati xatosi ({resp.status_code}).")
    return _json(resp).get('text', '')


def _openai(audio, hint_words=None):
    base = (_get('STT_BASE_URL') or 'https://api.openai.com/v1').rstrip('/')
    data = {
        'model': _get('STT_MODEL', 'whisper-1'),
        'language': _get('STT_LANGUAGE', 'uz'),
    }
    if hint_words:
        data['prompt'] = ', '.join(hint_words)
    resp = _post(
        f'{base}/audio/transcriptions',
        headers={'Authorization': f"Bearer {_get('STT_API_KEY')}"},
        files={'file': ('voice.ogg', audio, 'audio/ogg')},
        data=data,
    )
    if resp.status_code != 200:
        raise STTError(f"Ovoz xizmati xatosi ({resp.status_code}).")
    return _json(resp).get('text', '')