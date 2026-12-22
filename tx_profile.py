"""Пробное снижение по скоростям на стенде 2462 МГц, 20 МГц."""
import re

RATES = tuple(f'{s}Mbps' for s in '1 2 5.5 11 6 9 12 18 24 36 48 54'.split()) + tuple(
    f'HT20-{i}' for i in range(8))
EXTRA = tuple(f'HT40-{i}' for i in range(8))
GET = '/interface wireless manual-tx-power-table get [find where name=wlan1] manual-tx-powers'


def powers(monitor):
    if not re.search(r'(?m)^\s*channel:\s+2462/20/', monitor):
        raise ValueError('Изменился канал')
    rows = re.findall(r'(\S+):(\d+)\((\d+)/(\d+)\)', monitor)
    if tuple(row[0] for row in rows) != RATES:
        raise ValueError('Неполная таблица')
    if any(a != b or int(c) != int(a)+3 or not 3 <= int(a) <= 24 for _,a,b,c in rows):
        raise ValueError('Непроверенный профиль мощности')
    return {k:int(a) for k,a,_,_ in rows}


def trial(monitor, original):
    expected = ';'.join(k+':17' for k in RATES+EXTRA)
    if original != expected:
        raise ValueError('Изменена сохранённая таблица')
    target = {k:v-2 for k,v in powers(monitor).items()}
    if min(target.values()) < 3:
        raise ValueError('Шаг выходит за диапазон испытания')
    table = ';'.join(f'{k}:{target.get(k,17)}' for k in RATES+EXTRA)
    prefix = '/interface wireless manual-tx-power-table set [find where name=wlan1] manual-tx-powers='
    mode = '/interface wireless set wlan1 tx-power-mode='
    return target, table, [prefix+table.replace(';',','), mode+'manual-table',
                           mode+'default', prefix+original.replace(';',',')]


def probe(sender, receiver):
    """Явно возвращаем и плату запуска, и команду. Только изолированная звезда."""
    if type(sender) is not int or type(receiver) is not int or sender != 1 or receiver not in (2, 3):
        raise ValueError('Неверное направление стендовой пробы')
    return sender, (f':put [/ping address=198.18.0.{receiver} src-address=198.18.0.{sender} '
                    'interface=br-vpeer size=1400 interval=200ms count=40]')


def authorize(samples, monitor, original, *, manual_supported=False):
    """Одна проба межузловой связи, решение только о временном шаге на 01."""
    from radio_policy import tx_feedback
    if manual_supported is not True or len(samples) != 2:
        return None
    for sample in samples:
        if sample['mhz'] != 2462 or sample['received'] != {2:40, 3:40}:
            return None
    feedback = tx_feedback(samples, {1:[2,3], 2:[1], 3:[1]})
    if feedback.get(1, {}).get('action') != 'trial_lower':
        return None
    return trial(monitor, original)


def fixed_pair(monitor):
    """Пара для отдельного опыта RB951Ui. Не эквивалентна default минус 2."""
    baseline = powers(monitor)
    if min(baseline.values()) < 20:
        raise ValueError('20 дБм превышает штатную мощность одной из скоростей')
    return [f'/interface wireless set wlan1 tx-power-mode=all-rates-fixed tx-power={level}'
            for level in (20,18)]


def verify_fixed(monitor, level):
    if level not in (20,18) or set(powers(monitor).values()) != {level}:
        raise ValueError('Неверная мощность на одной или нескольких скоростях')
