"""Сравнение логики 01 на синтетических входах без управления службами."""
import edge_live as live
import edge_router as r


def instrument(compact):
    if compact:
        code = live.compact_primary()
    else:
        neutral = '; '.join([r.CLOSE, live.STOP, r.RESET])
        primary = r.primary().replace(r.STOP, live.STOP).replace(r.START, live.START)
        code = r.when('($fmAck != 1) || $fmGap', neutral, primary)
    for op, token in [(r.CLOSE,'C'), (r.OPEN,'O'), (live.STOP,'S'),
                      (live.START,'D'), (r.send(1,3),'G')]:
        code = code.replace(op, f':set trace ($trace."{token}")')
    code = (code.replace(r.SAFE,'$safeTest').replace(r.ISOLATED,'$isolTest')
            .replace('[/interface ethernet get ether5 running]', '$againTest'))
    if '/' in code or ':global' in code or '[' in code:
        raise ValueError('Внешняя операция в модели')
    return code


def query():
    fields = ['fmGap','fmDown','fmUp','fmLink','safeTest','isolTest','againTest']
    inputs = '; '.join(f':local {name} (($mask & {1<<i}) != 0)' for i,name in enumerate(fields))
    blocks = []
    for compact, target in [(False,'beforeTest'), (True,'afterTest')]:
        blocks.append(':do { :local trace ""; :local fmGoal $initialTest; :local fmSince 1s; ' +
                      instrument(compact) + f'; :set {target} ($trace."|".$fmGoal."|".$fmSince) }}')
    return (':local tested 0; :local mismatch 0; :for mask from=0 to=127 do={ ' + inputs +
            '; :foreach fmAck in={0;1} do={ :foreach initialTest in={"closed";"first";"second";"local"} do={ '
            ':foreach fmNow in={2s;3s;10s;11s} do={ :local beforeTest ""; :local afterTest ""; ' +
            '; '.join(blocks) +
            '; :if ($beforeTest != $afterTest) do={:set mismatch ($mismatch+1)}; '
            ':set tested ($tested+1) } } }; :delay 50ms }; :put ($tested."|".$mismatch)')
