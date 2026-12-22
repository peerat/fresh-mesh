"""Контроль одного выбранного источника и разрешений NTP на 01–03."""
from clock_election import TAG, READY, PEER, SERVE, VOTE, find
from peer_signals import IDS, addr


def query():
    fields=[f'[:len [/system scheduler find where name={TAG} and comment={TAG}]]',
            f'[:len [/system scheduler find where name={TAG} and !disabled and start-time=startup]]',
            f'[:len [/ip firewall filter find where comment={TAG} and !disabled]]',
            '[/system ntp server get enabled]']
    for key in (READY,SERVE,PEER,VOTE):
        fields.extend(f'[:len {find(key,addr(n))}]' for n in IDS)
    return ':put ('+'."|".'.join(fields)+')'


def parse(line,n):
    fields=line.split('|')
    if len(fields)!=16 or fields[3] not in ('true','false'):
        raise ValueError('Неполный снимок времени')
    if fields[0]=='0' and fields[2]=='0':
        return None
    def selected(start):
        row=fields[start:start+3]
        if not set(row)<={'0','1'} or row.count('1')>1:
            raise ValueError('Повтор допуска')
        return row.index('1')+1 if '1' in row else None
    ready,serve,peer,vote=[selected(i) for i in range(4,16,3)]
    return dict(configured=fields[:3]==['1','1','7'],ready=ready==n,
                serving=serve==n,server=fields[3]=='true',peer=peer,vote=vote)


def review(nodes):
    if not any(v.get('election') for v in nodes.values()):
        return None
    leaders=[n for n,row in nodes.items() if row.get('election',{}).get('serving')]
    leader=leaders[0] if len(leaders)==1 else None
    for n,row in nodes.items():
        e=row.get('election',{})
        valid=(leader is not None and e.get('configured') and e['ready'] and
               e['vote']==leader and row.get('startup')==2)
        if valid and n==leader:
            valid=(e['server'] and not e['peer'] and row['state']=='using-local-clock'
                   and row['stratum']==8)
        elif valid:
            valid=(not e['server'] and e['peer']==leader and row['state']=='synchronized'
                   and row['source_node']==leader and row['stratum']==9)
        row['ok']=bool(valid)
    return dict(leader=leader,serving=leaders)
