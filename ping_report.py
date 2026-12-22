"""Оценка пауз по ping -D. Запоздалый ответ не считаем потерей."""
import re
from pathlib import Path


def measure(log):
    events = [(float(t), int(seq)) for t, seq in re.findall(
        r"^\[([0-9.]+)\] .*?icmp_seq=(\d+).*?time[=<]", log, re.M)]
    total = re.search(r"^(\d+) packets transmitted,", log, re.M)
    if not total or not events:
        raise ValueError("Нет итоговой строки или ответов ping")
    received = {seq for _, seq in events}
    sent = int(total[1])
    if min(received) < 1 or max(received) > sent or sent > 65535:
        raise ValueError("Нужен короткий одиночный замер без переполнения счётчика")
    return dict(sent=sent, received=len(received), duplicates=len(events)-len(received),
                lost=sorted(set(range(1, sent+1))-received),
                gaps=[round(b-a, 3) for (a, _), (b, _) in zip(events, events[1:]) if b-a > .65])


if __name__ == "__main__":
    import sys
    print(measure(Path(sys.argv[1]).read_text()))


def summarize_cycles(logs):
    """Для серий с двумя отдельными паузами, сначала радио, затем кабель."""
    from statistics import median
    reports = [measure(log) for log in logs]
    if not reports or any(len(r["gaps"]) != 2 for r in reports):
        raise ValueError("Сопоставьте паузы с журналом переключения вручную")
    result = {k: sum(r[k] for r in reports) for k in ("sent", "received", "duplicates")}
    result["cycles"] = len(reports)
    result["lost"] = result["sent"] - result["received"]
    for index, path in enumerate(("radio", "ethernet")):
        gaps = [r["gaps"][index] for r in reports]
        result[path] = dict(shortest=min(gaps), median=round(median(gaps), 3), longest=max(gaps))
    return result
