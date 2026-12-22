"""Явный переход ports-v2 к пассивному L2 без локальной выдачи."""
from island import WATCH, SERVER


def quiet(node):
    if node == 1:
        return [
            '/ip dhcp-server disable [find where name=field-dhcp and comment="FIELD-01-dhcp-server"]',
            '/ip address disable [find where interface=field-l2 and comment="FIELD-01-gateway-primary" and address="10.77.33.1/24"]',
            '/ip dns set allow-remote-requests=no',
        ]
    if node == 2:
        return [
            f'/system scheduler disable [find where name={WATCH}]',
            ':if ([:len [/system script job find where script="fresh-solo-check"]] > 0) do={ :error "island job" }',
            f'/ip dhcp-server disable [find where name={SERVER} and comment="FIELD-02-island"]',
            '/ip dns set allow-remote-requests=no',
        ]
    raise ValueError("Неизвестный узел")


def quiet_checks():
    return [
        '/ip dhcp-server print count-only where !disabled',
        '/ip dhcp-relay print count-only where !disabled',
        '/ipv6 dhcp-server print count-only where !disabled',
        '/ipv6 nd print count-only where !disabled',
        '/system scheduler print count-only where name=fresh-watch02 and !disabled',
        '/system script job print count-only where script=fresh-solo-check',
        '/ip address print count-only where address="10.77.33.1/24" and !disabled',
        '/interface ethernet print count-only where name=ether5 and running=yes',
        '/interface mesh port print count-only where interface=ether5',
        '/interface bridge port print count-only where interface=ether5',
    ]


def next_action(*, links, isolated, local_off, ready, stable_empty, verified):
    """Один шаг офлайн-модели пары. До следующего шага заново получить факты.

    links — физический линк ETH5 по порядку ID. isolated — ETH5 вне L2.
    local_off — подтверждено отключение всех локальных источников адресов,
    старого шлюза и механизмов их восстановления. ready — проверка внешнего
    стыка и управления. verified — обе платы доступны, данные актуальны.
    """
    for values in (links, isolated, local_off):
        if len(values) != 2 or any(type(value) is not bool for value in values):
            return "stop_and_isolate"
    if verified is not True:
        return "stop_and_isolate"
    if sum(links) > 1:
        return "stop_and_isolate"
    if not any(links):
        if not all(isolated):
            return "isolate_uplinks"
        if stable_empty is not True:
            return "hold"
        return "local_primary_only"
    owner = links.index(True)
    if not isolated[1 - owner] or (not all(isolated) and
                                    (not all(local_off) or ready is not True)):
        return "stop_and_isolate"
    if not all(local_off):
        return "stop_local_services"
    if ready is not True:
        return "wait_isolated"
    return f"external_{owner + 1:02}"
