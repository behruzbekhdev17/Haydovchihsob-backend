"""
Matn/ovozdan buyruq ajratish. Django'ga bog'liq emas, shuning uchun alohida test qilish oson.

    parse_command("cobaltga benzin quydim 20 ming so'mli", ['Cobalt', 'Malibu'])
    -> Parsed(kind='benzin', amount=20000, car='Cobalt')

Tushunadi: lotin va kirill o'zbekcha, "20 ming", "20000", "20 000", "yigirma ming",
"bir yarim million", "1.5 mln", "20k".
"""
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

# ---------------------------------------------------------------- normallashtirish
_CYR = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'j', 'з': 'z',
    'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r',
    'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'x', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh',
    'щ': 'sh', 'ъ': "'", 'ы': 'i', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
    'ў': "o'", 'қ': 'q', 'ғ': "g'", 'ҳ': 'h',
}


def normalize(text: str) -> str:
    """Kichik harf, kirill -> lotin, apostroflar olib tashlanadi: "so'm" -> "som"."""
    text = (text or '').lower()
    text = ''.join(_CYR.get(ch, ch) for ch in text)
    text = re.sub(r"[ʻʼ’‘`´']", '', text)
    return text


# ---------------------------------------------------------------- yozuv turlari
# Har bir tur uchun so'z boshlanishlari (qo'shimchalar: benzinga, moyni, taksidan ...)
KIND_WORDS = {
    'benzin': ('benzin', 'benzeni', 'benzen', 'benzinani', 'benzinga', 'benzinni', 'bensin', 'bensinni', 'bensinga', 'petrol', 'yoqilgi', 'yoqilg', 'yogilgi', 'yogilg', 'yonilg', 'zapravka', 'zaprafka', 'zapravit'),
    'gaz': ('gaz', 'gazga', 'gazni', 'gazeti', 'metan', 'propan', 'gas'),
    'moy': ('moy', 'moyi', 'moyni', 'moyga', 'maslo', 'moi', 'moslo', 'motor moy', 'moylamoq', 'moylash'),
    'taksi': ('taksi', 'taxi', 'taksa', 'taksidan', 'taksiga', 'daromad', 'topdim', 'topdi', 'ishladim', 'yolkira', 'yol kira', 'kirim', 'tushum', 'aylanma', 'pul oldim'),
    'wash': ('yuvish', 'yuvishdi', 'yuvdirish', 'yuvdik', 'yuvdim', 'yuving', 'avtoyuv', 'avto yuv', 'moyka', 'myka', 'mashina yuv'),
    'repair': ('tamirlash', 'tamir', 'tamirladim', 'tamirga', 'tamirladi', 'ta\'mir', 'ta\'mirlash', 'remont', 'nostroi', 'chiqit', 'buzildi'),
    'food': ('ovqat', 'ovqatga', 'ovkat', 'taom', 'oshxona', 'oshhona', 'non', 'lanch', 'kofe', 'qahva', 'tushlik'),
    'parking': ('parkovka', 'parking', 'to\'xtash', 'toxtash', 'avtoturargoh', 'avto turargoh', 'garaj', 'joy haqi'),
    'toll': ('tolovli', 'to\'lovli', 'tolov', 'pullik', 'yolhaq', 'yo\'lhaq', 'proyezd', 'proezd', 'trassa', 'platon', 'yol puli'),
    'parts': ('ehtiyot', 'extiyot', 'ehtiyotqism', 'ehtiyot qism', 'zapchast', 'zapchasti', 'qism', 'detal', 'detalcha', 'shinomontaj', 'rezina', 'balon'),
}

# ---------------------------------------------------------------- sonlar
_UNITS = {
    'nol': 0, 'bir': 1, 'ikki': 2, 'uch': 3, 'tort': 4, 'besh': 5, 'olti': 6, 'yetti': 7,
    'sakkiz': 8, 'sakiz': 8, 'toqqiz': 9, 'tokkoz': 9, 'on': 10, 'bitta': 1,
}
_TENS = {
    'yigirma': 20, 'jigirma': 20, 'yigirna': 20,
    'ottiz': 30, 'uttiz': 30,
    'qirq': 40, 'qiriq': 40, 'ellik': 50, 'ellic': 50,
    'oltmish': 60, 'oltish': 60, 'yetmish': 70, 'yetimish': 70,
    'sakson': 80, 'sakisan': 80, 'toqson': 90, 'toqsan': 90, 'toqqson': 90,
}
_THOUSAND = {'ming', 'k', 'tysyach', 'tisyach', 'tisach', 'tyisach', 'mingta', 'minglik'}
_MILLION = {'million', 'mln', 'milyon', 'millon', 'mlyon', 'milliona'}
_HALF = {'yarim', 'yarimta'}
_SKIP = {'som', 'soml', 'somli', 'sum', 'suml', 'sumli', 'somga', 'sumga', 'soum', 'uzs', 'ta', 'pul', 'puli', 'qarz'}
MIN_AMOUNT = 1000


def _token_value(tok: str):
    """('num', qiymat) | ('mul', 'yuz'|'ming'|'million') | ('half', 0.5) | None"""
    if re.fullmatch(r'\d+(?:[.,]\d+)?', tok):
        return 'num', float(tok.replace(',', '.'))
    if tok in _UNITS:
        return 'num', _UNITS[tok]
    if tok in _TENS:
        return 'num', _TENS[tok]
    if tok == 'yuz':
        return 'mul', 'yuz'
    if tok in _THOUSAND:
        return 'mul', 'ming'
    if tok in _MILLION:
        return 'mul', 'million'
    if tok in _HALF:
        return 'half', 0.5
    return None


def _run_value(run):
    total = 0.0
    cur = 0.0
    for kind, val in run:
        if kind in ('num', 'half'):
            cur += val
        elif val == 'yuz':
            cur = (cur or 1) * 100
        elif val == 'ming':
            total += (cur or 1) * 1000
            cur = 0
        elif val == 'million':
            total += (cur or 1) * 1_000_000
            cur = 0
    return int(round(total + cur))


def _prepare_numbers(text: str) -> str:
    """20 000 / 20.000 / 20,000 -> 20000;  20ming -> 20 ming."""
    # "20 000", "1 250 000"
    text = re.sub(r'(?<!\d)(\d{1,3})((?:\s\d{3})+)(?!\d)', lambda m: m.group(1) + m.group(2).replace(' ', ''), text)
    # "20.000", "1,250,000" (ming ajratgich), lekin "1.5" yoki "1,5" o'nlik kasr bo'lib qoladi
    text = re.sub(r'(?<!\d)(\d{1,3})((?:[.,]\d{3})+)(?!\d)', lambda m: m.group(1) + re.sub(r'[.,]', '', m.group(2)), text)
    # "20ming", "20k" -> "20 ming"
    text = re.sub(r'(\d)([a-z])', r'\1 \2', text)
    return text


def extract_amount(text: str) -> Optional[int]:
    """Matndagi eng katta summani qaytaradi (yoki None)."""
    text = _prepare_numbers(normalize(text))
    tokens = re.findall(r"[a-z]+|\d+(?:[.,]\d+)?", text)

    runs, run = [], []
    for tok in tokens:
        if tok in _SKIP:
            if run:
                runs.append(run)
                run = []
            continue
        v = _token_value(tok)
        if v is None:
            if run:
                runs.append(run)
                run = []
        else:
            run.append(v)
    if run:
        runs.append(run)

    # 1000 so'mdan kam summa deyarli yo'q ("bir marta" -> 1 ni summa deb olmaslik uchun)
    values = [v for v in (_run_value(r) for r in runs) if v >= MIN_AMOUNT]
    return max(values) if values else None


# ---------------------------------------------------------------- tur va mashina
# Qisqa so'zlar boshqa so'zning boshi bo'lib qolmasin ("gazeta" != "gaz"): faqat shu qo'shimchalar bilan
_STRICT_STEMS = {'gaz', 'gas', 'moy', 'moi'}
_SUFFIXES = {'', 'ga', 'da', 'dan', 'ni', 'ning', 'i', 'im', 'ini', 'imni', 'lar'}


def _word_has_stem(word: str, stem: str) -> bool:
    if stem in _STRICT_STEMS:
        return word.startswith(stem) and word[len(stem):] in _SUFFIXES
    return word.startswith(stem)


def detect_kind(text: str) -> Optional[str]:
    words = re.findall(r'[a-z]+', normalize(text))
    for w in words:  # birinchi uchragan kalit so'z yutadi
        for kind, stems in KIND_WORDS.items():
            if any(_word_has_stem(w, s) for s in stems):
                return kind
    return None


def detect_car(text: str, car_names) -> Optional[str]:
    """Matnda tilga olingan mashina nomini topadi (kobalt/cobalt, malibuga, ...)."""
    # kobalt/cobalt, kirill "к" va lotin "c" farqi tovush jihatdan bir xil: ikkalasini bir xil qilamiz
    fold = lambda s: s.replace('k', 'c')  # noqa: E731
    words = [fold(w) for w in re.findall(r'[a-z0-9]+', normalize(text))]
    best, best_score = None, 0.0
    for name in car_names:
        n = fold(normalize(name).strip())
        if not n:
            continue
        for w in words:
            if w.startswith(n):  # "malibuga", "cobaltdan"
                score = 1.0
            elif len(n) >= 4:
                score = max(SequenceMatcher(None, w, n).ratio(), SequenceMatcher(None, w[: len(n) + 1], n).ratio())
            else:
                score = 0.0
            if score > best_score:
                best, best_score = name, score
    return best if best_score >= 0.8 else None


@dataclass
class Parsed:
    kind: Optional[str]
    amount: Optional[int]
    car: Optional[str]


def parse_command(text: str, car_names=()) -> Parsed:
    return Parsed(kind=detect_kind(text), amount=extract_amount(text), car=detect_car(text, car_names))
