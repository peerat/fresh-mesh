"""Модель тройки, без команд RouterOS и без переноса профиля FM-live-v1.

Один кадр — согласованные свежие показания всех трёх плат одного поколения.
Компоненты отражают проверенный клиентский L2, а не список видимых радио.
Разделение допустимо лишь при подтверждённом закрытии стыка и DHCP одиночки.
Без независимого доказательства изоляции неполный кадр запрещает выдачу.
Модель не реализует протокол сбора доказательств или аппаратное отключение.
"""
from dataclasses import dataclass
from math import isfinite

# Последние октеты 10.77.33.0/24. Узел 03 всегда имеет соседа с меньшим ID.
# Для нового профиля 01 и 02 получают независимые диапазоны одинаковой ёмкости.
POOLS = {1: range(100, 175), 2: range(175, 250)}
NODES = frozenset((1, 2, 3))


@dataclass(frozen=True)
class View:
    members: frozenset[int]  # вместе с собой
    link: bool              # физический линк ETH5
    opened: bool            # стык включён в L2
    dhcp: bool              # собственная выдача
    verified: bool          # свежесть, взаимное подтверждение и профиль проверены


@dataclass(frozen=True)
class Decision:
    reason: str
    eth5: int | None = None
    dhcp: int | None = None


def target(frame):
    """Желаемое состояние после сходимости. Остальные стыки и DHCP выключены."""
    if (type(frame) is not dict or set(frame) != NODES
            or any(type(n) is not int for n in frame)):
        return Decision("incomplete")
    for n, v in frame.items():
        if (type(v) is not View or v.verified is not True
                or any(type(x) is not bool for x in (v.link, v.opened, v.dhcp))
                or type(v.members) is not frozenset or n not in v.members
                or not v.members <= NODES or any(type(i) is not int for i in v.members)):
            return Decision("unverified")
    for v in frame.values():
        if any(frame[i].members != v.members for i in v.members):
            return Decision("inconsistent")
    group = max((v.members for v in frame.values()), key=len)
    if len(group) < 2:
        return Decision("isolated")
    links = [n for n in group if frame[n].link]
    if len(links) > 1:
        return Decision("multiple_links")
    if links:
        return Decision("external", eth5=links[0])
    # Только для нового комплекта с раздельными пулами. При переносе с
    # FM-live-v1 сначала требуется миграция действующих аренд .100–249.
    return Decision("local", dhcp=min(group))


class Controller:
    """Один вызов на свежий кадр. now — секунды локального монотонного таймера."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.last = self.since = self.key = self.active = None

    def observe(self, frame, now):
        if (type(now) not in (int, float) or now < 0
                or (type(now) is float and not isfinite(now))
                or (self.last is not None and not 0 < now - self.last <= 3)):
            self.reset()
            return Decision("clock")
        goal = target(frame)
        if goal.eth5 is None and goal.dhcp is None:
            self.reset()
            return goal

        key = tuple((frame[n].members, frame[n].link) for n in sorted(NODES))
        opened = {n for n in frame if frame[n].opened}
        servers = {n for n in frame if frame[n].dhcp}
        if opened or servers:
            if (self.active == goal and key == self.key
                    and opened == ({goal.eth5} if goal.eth5 else set())
                    and servers == ({goal.dhcp} if goal.dhcp else set())):
                self.last = now
                return goal
            self.reset()
            return Decision("close_first")

        # При отсутствии подтверждения предыдущего включения заново
        # выдерживаем паузу с момента подтверждённого закрытия всех стыков.
        if key != self.key or self.active is not None:
            self.since = now
            self.key = key
            self.active = None
        self.last = now
        if now - self.since < (10 if goal.dhcp else 2):
            return Decision("wait")
        self.active = goal
        return goal
