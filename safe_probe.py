"""Контроль уже открытого интерактивного Safe Mode без изменения конфигурации."""
import re
import secrets


def probe(session, timeout=5):
    """Одноразовый ответ и новое приглашение Safe Mode в том же терминале."""
    if not session.isalive():
        raise ConnectionError('Терминал Safe Mode закрыт.')
    nonce = secrets.randbelow(90000000) + 10000000
    session.send(f':put ({nonce}+1)\r'.encode('ascii'))
    # Эхо команды и приглашение от предыдущей команды не являются ответом.
    session.expect(rb'[\r\n]+' + str(nonce + 1).encode('ascii') + rb'[\r\n]+', timeout=timeout)
    session.expect(re.escape(b'<SAFE>'), timeout=timeout)
    if not session.isalive():
        raise ConnectionError('Терминал отключился после ответа.')
