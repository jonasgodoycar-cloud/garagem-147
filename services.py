from decimal import Decimal, InvalidOperation
from datetime import datetime
from pathlib import Path
import json, uuid

WORK = ['Higienização', 'Lavagem Detalhada', 'Polimento', 'Restauração de Plástico', 'Polimento de farol', 'Enceramento']
DAMAGE = {
 'lataria': ['Risco', 'Amassado', 'Queimado/descascado', 'Ponto de ferrugem'],
 'vidros': ['Trincado', 'Riscado', 'Retrovisor frouxo/quebrado'],
 'parachoques': ['Ralado', 'Trincado', 'Lâmpada queimada'],
 'rodas': ['Roda ralada', 'Pneu gasto/careca', 'Calota faltando'],
 'interior': ['Mancha', 'Rasgado/descosturado', 'Odor forte'],
}
ALLOWED = {'image/jpeg': (b'\xff\xd8\xff',), 'image/png': (b'\x89PNG\r\n\x1a\n',), 'image/webp': (b'RIFF',)}


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def parse_money(value):
    if value is None or str(value).strip() == '':
        return None
    s = str(value).strip().replace(' ', '')
    if any(c not in '0123456789,.' for c in s) or s.count(',') > 1 or s.count('.') > 1:
        raise ValueError('Valor inválido. Use, por exemplo, 120,50 ou 1.200,50.')
    if ',' in s and '.' in s:
        decimal_sep = ',' if s.rfind(',') > s.rfind('.') else '.'
        thousands_sep = '.' if decimal_sep == ',' else ','
        whole, fraction = s.rsplit(decimal_sep, 1)
        if len(fraction) not in (1, 2) or thousands_sep in fraction or not whole.replace(thousands_sep, '').isdigit():
            raise ValueError('Formato de valor ambíguo. Confira os separadores.')
        whole = whole.replace(thousands_sep, '')
    elif ',' in s or '.' in s:
        sep = ',' if ',' in s else '.'
        whole, fraction = s.split(sep)
        if not whole.isdigit() or not fraction.isdigit() or len(fraction) not in (1, 2, 3):
            raise ValueError('Formato de valor inválido.')
        if len(fraction) == 3:
            whole, fraction = whole + fraction, ''
        elif not fraction:
            fraction = '0'
    else:
        if not s.isdigit():
            raise ValueError('Informe somente números.')
        whole, fraction = s, ''
    try:
        amount = (Decimal(whole + ('.' + fraction if fraction else '')) * 100).quantize(Decimal('1'))
    except (InvalidOperation, ValueError):
        raise ValueError('Valor inválido.')
    return int(amount)


def money(cents):
    if cents is None:
        return '—'
    n = int(cents)
    return 'R$ ' + f'{n // 100:,}'.replace(',', '.') + ',' + f'{n % 100:02d}'


def save_photo(data, folder):
    if len(data) > 15 * 1024 * 1024:
        raise ValueError('Cada foto pode ter no máximo 15 MB.')
    mime = None
    if data.startswith(b'\xff\xd8\xff'):
        mime = 'image/jpeg'
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        mime = 'image/webp'
    if mime not in ALLOWED:
        raise ValueError('Arquivo inválido: envie uma imagem JPEG, PNG ou WEBP.')
    ext = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}[mime]
    Path(folder).mkdir(parents=True, exist_ok=True)
    name = str(uuid.uuid4()) + ext
    Path(folder, name).write_bytes(data)
    return name


def json_value(value):
    if isinstance(value, str):
        try: return json.loads(value)
        except Exception: return []
    return value or []
