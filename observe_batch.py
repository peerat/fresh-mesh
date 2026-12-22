"""Два цикла наблюдения вместо четырёх. Только генерация проверяемого изменения."""
import peer_signals as radio
import edge_wire as edge

MARKER = 'fmBatchV1'


def branch(body, label):
    return f':do {{ {body} }} on-error={{ :log warning "FM-batch-v1 {label}" }}'


def bodies(n, radios):
    # Публикация и опрос остаются на разных таймерах. Никаких общих глобальных переменных.
    radio.validate(n)
    output = {}
    for name, first, second in [
            ('send',radio.publish(n,radios),edge.publish(n)),
            ('read',radio.poll(n,radios,trio=True),edge.poll(n))]:
        parts = [f':local {MARKER} true',
                 branch(first, 'wds-'+name),branch(second,'edge-'+name)]
        output[name]='; '.join(parts)
    return output


def changes(n,radios,*,restore=False):
    replacement=bodies(n,radios)
    original={'send':radio.publish(n,radios), 'read':radio.poll(n,radios)}
    steps=[]
    for name in ('send','read'):
        old=f'[find where name={edge.TAG}-{name} and comment={edge.TAG}]'
        main=f'[find where name={radio.TAG}-{name} and comment={radio.TAG}]'
        code=(original if restore else replacement)[name]
        replace=f'/system scheduler set {main} on-event={{ {code} }}'
        if restore:
            steps.extend([replace,f'/system scheduler enable {old}'])
        else:
            steps.extend([f'/system scheduler disable {old}',replace])
    return steps
