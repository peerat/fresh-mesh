"""Выбор источника времени для действующего профиля 01–03. Только генерация."""
from peer_signals import IDS, IFACE, TAG as OBS, addr, validate
from mesh_time import TAG as OLD

TAG='FM-clock-v2'
READY=TAG+'-ready'
VOTE=TAG+'-vote'
SERVE=TAG+'-serve'
PEER=TAG+'-peer'
PROOF=TAG+'-proof'


def choose(eligible, center):
    """У трёх плат при отсутствии центра остаётся максимум пара равных кандидатов."""
    if any(type(n)!=int or n not in IDS for n in eligible):
        raise ValueError('Состав')
    return center if center in eligible else min(eligible,default=None)


def rules(n):
    validate(n)
    # Каждый новый фильтр перед предыдущим. Старые допуски перекрыты.
    items=['protocol=udp dst-port=123 action=drop']
    for p in IDS:
        if p==n:
            continue
        ip=f'in-interface={IFACE} src-address={addr(p)} dst-address={addr(n)}'
        udp=f'{ip} protocol=udp src-port=123 dst-port=123'
        items.extend([f'{udp} dst-address-list={SERVE} action=accept',
                      f'{udp} src-address-list={PEER} connection-state=established action=accept',
                      f'{ip} protocol=icmp icmp-options=8:0 dst-address-list={READY} action=accept'])
    return [f'/ip firewall filter add chain=input {item} '
            f'place-before=[:pick [/ip firewall filter find where !dynamic] 0] comment={TAG}'
            for item in items]


def find(tag,ip=None):
    return ('[/ip firewall address-list find where dynamic=yes and list='+tag+
            (' and address='+ip if ip else '')+']')


def clear(tag):
    return '/ip firewall address-list remove '+find(tag)


def add(tag,ip,ttl,comment):
    return f'/ip firewall address-list add list={tag} address={ip} timeout={ttl} comment={comment}'


def seed(n):
    validate(n)
    return add(READY,addr(n),'1d','[:tostr [/system resource get uptime]]')


def refresh(tag,ip,lifetime,renew):
    ids=find(tag,ip)
    return ('{ :local fmRow '+ids+'; :local fmRenew ([:len $fmRow] = 0); '
            ':if (!$fmRenew) do={ :set fmRenew (($fmUp - [:totime [/ip firewall address-list get $fmRow comment]]) >= '+renew+') }; '
            ':if ($fmRenew) do={ '+clear(tag)+'; '+add(tag,ip,lifetime,'[:tostr $fmUp]')+' } }')


def decision(n):
    """При потере снимка не считаем недоступного участника центром."""
    validate(n)
    lines=[':local fmUp [/system resource get uptime]',':local fmRoot 0',
           f':local fmMap [/ip firewall address-list find where dynamic=yes and list={OBS}-result and address={addr(n)}]',
           ':if ([:len $fmMap] = 1) do={ :local fmData [/ip firewall address-list get $fmMap comment]; '
           ':local fmSep [:find $fmData "|"]; :if ([:typeof $fmSep] = "num") do={ '
           ':local fmAge ($fmUp - [:totime [:pick $fmData 0 $fmSep]]); '
           ':if (($fmAge >= 0s) && ($fmAge <= 9s)) do={ :set fmRoot [:tonum [:pick $fmData ($fmSep + 1) ($fmSep + 2)]] } } }',
           ':local fmBest 0',':local fmAddr 0.0.0.0',
           f':local fmReady ([:len {find(READY,addr(n))}] = 1)']
    for p in IDS:
        ok='$fmReady' if p==n else (f'([/ping address={addr(p)} src-address={addr(n)} '
                                    f'interface={IFACE} count=2 interval=200ms] > 0)')
        lines.append(f':if {ok} do={{ :if (($fmBest = 0) || ($fmRoot = {p})) do={{ '
                     f':set fmBest {p}; :set fmAddr {addr(p)} }} }}')
    return '; '.join(lines)


def worker(n):
    validate(n)
    own=addr(n)
    # Cold start has neither permission nor previous votes. Require a new
    # selected peer, actual synchronization and two successive observations.
    # Recover a client interrupted during the one-time restart on promotion.
    lines=[':if (![/system ntp client get enabled]) do={ /system ntp client set enabled=yes }',
           decision(n),':local fmServer [/system ntp server get enabled]',
           ':local fmStatus [/system ntp client get status]',
           ':local fmSource [/system ntp client get synced-server]',
           ':local fmLevel [/system ntp client get synced-stratum]',
           f':local fmVoteOK ([:len {find(VOTE,"$fmAddr")}] = 1)',
           clear(VOTE),add(VOTE,'$fmAddr','14s','[:tostr $fmUp]'),
           ':if (!$fmVoteOK) do={ '+clear(PROOF)+'; :return false }',
           ':local fmList [:tostr [/system ntp client get servers]]',
           f':if ($fmBest = {n}) do={{ '
           +clear(PEER)+'; '+clear(PROOF)+'; '
           ':if ([:len $fmList] > 0) do={ /system ntp client set servers="" }; '
           ':if ((!$fmServer) || (![/system ntp server get use-local-clock]) || '
           '([/system ntp server get local-clock-stratum] != 8)) do={ '
           # Drop accumulated upstream dispersion before serving local time.
           ':if ($fmServer) do={ /system ntp server set enabled=no }; '
           '/system ntp client set enabled=no; :delay 1200ms; /system ntp client set enabled=yes; '
           '/system ntp server set enabled=yes use-local-clock=yes local-clock-stratum=8 }; '
           ':if (([/system ntp client get status] = "using-local-clock") && '
           '([:len [:tostr [/system ntp client get servers]]] = 0)) do={ '
           +refresh(SERVE,own,'30s','15s')+' } } else={ '
           +clear(SERVE)+'; '
           ':if ($fmServer || [/system ntp server get use-local-clock]) do={ '
           '/system ntp server set enabled=no use-local-clock=no }; '
           ':if ($fmBest = 0) do={ '+clear(PEER)+'; '+clear(PROOF)+' } else={ '
           ':if ($fmList != [:tostr $fmAddr]) do={ '+clear(PEER)+'; '+clear(PROOF)+'; '
           '/system ntp client set servers=$fmAddr }; '
           ':if ((!$fmReady) && (!$fmServer) && ($fmStatus = "synchronized") && '
           '($fmLevel = 9) && ($fmSource = $fmAddr) && '
           f'([:len {find(PEER,"$fmAddr")}] = 1)) do={{ '
           f':if ([:len {find(PROOF,"$fmAddr")}] = 1) do={{ '+seed(n)+'; :set fmReady true } else={ '
           +add(PROOF,'$fmAddr','14s','[:tostr $fmUp]')+' } } else={ '+clear(PROOF)+' }; '
           +refresh(PEER,'$fmAddr','30s','15s')+' } }',
           ':if ($fmReady) do={ '+refresh(READY,own,'1d','12h')+' }']
    return '; '.join(lines)


def schedule(n):
    return (f'/system scheduler add name={TAG} comment={TAG} interval=5s start-time=startup '
            'disabled=yes policy=read,write,test on-event={ '+worker(n)+' }')


def rollback(n):
    import mesh_time as mt
    validate(n)
    lines=[f'/system scheduler remove [find where name={TAG} and comment={TAG}]',
           '/system ntp server set enabled=no use-local-clock=no local-clock-stratum=5',
           '/system ntp client set servers=""']
    lines.extend(mt.configure(n))
    lines.extend(clear(k) for k in (SERVE,PEER,VOTE,PROOF,READY))
    lines.append(f'/ip firewall filter remove [find where comment={TAG}]')
    return lines
