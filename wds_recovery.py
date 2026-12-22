"""Резерв 03. Выбор пути по регистрации и подтверждённой доставке."""
from dataclasses import dataclass
import re

from radio_reserve import OPS

# При отсутствии выбора сначала выключаем, включаем только по новому снимку.
# Один такт — одна операция. Условия читаются слева направо.
RULES = (
    ('backup_off', 'both'),
    ('primary_on', 'closed', 'heard', '!preferAlt'),
    ('backup_on', 'closed'),
    ('primary_off', 'main', '!heard'),
    ('primary_off', 'main', 'failed'),
    ('backup_off', 'alt', 'heard', 'failed', 'retryAllowed'),
    ('backup_off', 'alt', 'probationOver', 'stable', 'verified', 'ok'),
)
AGE = 30
MAX_AGE = 240
ATTEMPT = 6
CONSECUTIVE = 3
STABLE = 5


@dataclass(frozen=True)
class Sample:
    main: bool
    alt: bool
    heard: bool
    delivered: bool

    @property
    def leg(self):
        return int(self.main) + 2*int(self.alt)


@dataclass
class State:
    leg: int = -1
    age: int = 0
    good: int = 0
    bad: int = 0
    seen: int = 0
    verified: bool = False
    prefer_alt: bool = False
    cooldown: int = AGE

    def tick(self, sample):
        if any(type(v) is not bool for v in vars(sample).values()):
            raise ValueError('Неполный снимок')
        if self.leg != sample.leg:
            self.age = self.good = self.bad = self.seen = 0
            self.verified = False
            self.leg = sample.leg
        if self.leg:
            self.prefer_alt = False
        ok = sample.delivered and (self.leg == 2 or (self.leg == 1 and sample.heard))
        self.age = min(MAX_AGE, self.age+1)
        self.seen = min(STABLE,self.seen+1) if sample.heard else 0
        self.good = min(CONSECUTIVE,self.good+1) if ok else 0
        self.bad = 0 if ok else min(CONSECUTIVE,self.bad+1)
        self.verified |= self.good == CONSECUTIVE
        if self.leg == 1 and self.verified and ok and self.age >= AGE:
            self.cooldown = AGE
        flags = dict(both=self.leg==3, closed=self.leg==0, main=self.leg==1,
                     alt=self.leg==2, heard=sample.heard, preferAlt=self.prefer_alt,
                     failed=(self.bad == CONSECUTIVE if self.verified else self.age >= ATTEMPT),
                     stable=self.seen==STABLE, probationOver=self.age>=self.cooldown,
                     retryAllowed=self.verified or self.age>=self.cooldown,
                     verified=self.verified, ok=ok)
        for op,*terms in RULES:
            if all(flags[t.lstrip('!')] != t.startswith('!') for t in terms):
                if op == 'primary_off' and not self.verified:
                    self.cooldown = min(MAX_AGE, 2*self.cooldown)
                self.prefer_alt = op == 'primary_off'
                return op
        return 'hold'


def simulate(scenario):
    if scenario not in ('stuck','outage','flap','both_down'):
        raise ValueError('Неизвестный сценарий')
    state = State()
    main, alt = True, False
    trace = []
    for t in range(145):
        heard = not (scenario == 'outage' and 5 <= t < 16)
        if scenario == 'flap' and 5 <= t < 46:
            heard = t%2 == 0
        broken = (scenario == 'stuck' and 5 <= t < 55) or (scenario=='both_down' and t >= 5)
        delivered = (main and heard and not broken) or (alt and not (scenario=='both_down' and t>=5))
        s = Sample(main,alt,heard,delivered)
        op = state.tick(s)
        status = [s.leg, state.verified and delivered, op]
        if not trace or status != trace[-1]['status']:
            trace.append(dict(tick=t,status=status))
        if op.startswith('primary'):
            main = op.endswith('_on')
        if op.startswith('backup'):
            alt = op.endswith('_on')
        if main and alt:
            raise AssertionError('Открыты обе ветви')
    return trace


def _addresses(macs):
    if len(macs)!=2 or len(set(macs))!=2 or any(
            not re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', x)
            or int(x[:2],16)&1 or x=='00:00:00:00:00:00' for x in macs):
        raise ValueError('Нужны два разных проверенных MAC field-l2')
    return macs


def probe(macs):
    """Только чтение. Возвращает leg, heard, ok, rx, bound, via."""
    a,b = _addresses(macs)
    p = '[/interface mesh port find where mesh=field-l2 and interface=fresh-wds01 and comment="FIELD-03-star-01"]'
    q = '[/interface mesh port find where mesh=field-l2 and interface=fresh-wds02 and comment="FIELD-03-triangle-02"]'
    guard = ('([/interface mesh port print count-only where mesh=field-l2 and disabled=no and '
             '(interface=ether1 or interface=ether2 or interface=ether5)]=0)')
    active = ('([/interface mesh port print count-only where mesh=field-l2 and active-port-type=WDS and !inactive and !disabled]=1) && '
              '([/interface mesh port print count-only where mesh=field-l2 and interface=$portName and active-port-type=WDS and !inactive and !disabled]=1)')
    return '; '.join([
        f':local fmDirect {p}', f':local fmOther {q}',
        ':if (([:len $fmDirect]!=1) || ([:len $fmOther]!=1)) do={ :error "binding" }',
        f':if ((!{guard}) || [/interface mesh port get $fmOther disabled] || '
        '([/interface wireless get wlan1 wds-mode]!="static-mesh") || '
        '([/interface wireless get wlan1 wds-default-bridge]!="none") || '
        '([/ip address print count-only where interface=field-l2 and address="10.77.33.13/24" and !disabled]!=1)) do={ :error "topology" }',
        ':local main (![/interface mesh port get $fmDirect disabled])',
        ':local alt (![/interface wireless wds get fresh-wds02 disabled])',
        ':local heard [/interface wireless wds get fresh-wds01 running]',
        ':local leg 0', ':if ($main) do={ :set leg 1 }', ':if ($alt) do={ :set leg ($leg+2) }',
        f':local addr 10.77.33.11; :local dest "{a}"; :local portName "fresh-wds01"',
        f':if ($alt) do={{ :set addr 10.77.33.12; :set dest "{b}"; :set portName "fresh-wds02" }}',
        ':local rx 0; :local bound false; :local via false; :local ok false',
        f':if (($main!=$alt) && ($alt || $heard) && {active}) do={{ '
        ':set rx [/ping address=$addr src-address=10.77.33.13 interface=field-l2 count=3 interval=300ms]; '
        ':set bound ([/ip arp print count-only where interface=field-l2 and address=$addr and mac-address=$dest and complete=yes]=1); '
        ':set via ([/interface mesh fdb print count-only where mesh=field-l2 and mac-address=$dest and active=yes and on-interface=$portName]=1); '
        f':set ok (($rx>=2) && $bound && $via && {active}) }}',
        f':if ((!{guard}) || ($main=[/interface mesh port get $fmDirect disabled]) || '
        '($alt=[/interface wireless wds get fresh-wds02 disabled]) || '
        '($heard!=[/interface wireless wds get fresh-wds01 running])) do={ :error "changed" }'
    ])


def query(macs):
    return '{ '+probe(macs)+'; :put ("WDS ".$leg." ".$heard." ".$ok." ".$rx." ".$bound." ".$via) }'


def decode(line):
    m = re.fullmatch(r'WDS ([0-3]) (true|false) (true|false) ([0-3]) (true|false) (true|false)',line)
    if not m:
        raise ValueError('Нет полного ответа WDS')
    leg, heard, ok, rx, bound, via = m.groups()
    valid = (leg in ('1','2') and (leg=='2' or heard=='true') and int(rx)>=2
             and bound=='true' and via=='true')
    if (ok=='true') != valid:
        raise ValueError('Противоречивые данные WDS')
    return Sample(bool(int(leg)&1),bool(int(leg)&2),heard=='true',valid)


def logic():
    """Только вычисления в текущей области RouterOS, операции возвращаются как текст."""
    lines = [
        ':if (([:typeof $fmLeg]!="num") || ($fmLeg!=$leg)) do={ '
        ':set fmAge 0; :set fmSeen 0; :set fmGood 0; :set fmBad 0; :set fmVerified false; :set fmLeg $leg }',
        ':if (($leg!=0) || ([:typeof $fmPrefer]!="bool")) do={ :set fmPrefer false }',
        f':if ([:typeof $fmWait]!="num") do={{ :set fmWait {AGE} }}',
        f':if ($fmAge<{MAX_AGE}) do={{ :set fmAge ($fmAge+1) }}',
        f':if (!$heard) do={{ :set fmSeen 0 }} else={{ :if ($fmSeen<{STABLE}) do={{ :set fmSeen ($fmSeen+1) }} }}',
        f':if ($ok) do={{ :set fmBad 0; :if ($fmGood<{CONSECUTIVE}) do={{ :set fmGood ($fmGood+1) }} }} '
        f'else={{ :set fmGood 0; :if ($fmBad<{CONSECUTIVE}) do={{ :set fmBad ($fmBad+1) }} }}',
        f':if ($fmGood={CONSECUTIVE}) do={{ :set fmVerified true }}',
        ':local verified $fmVerified; :local preferAlt $fmPrefer',
        ':local both ($leg=3); :local closed ($leg=0)',
        f':if ($main && (!$alt) && $verified && $ok && ($fmAge>={AGE})) do={{ :set fmWait {AGE} }}',
        f':local stable ($fmSeen={STABLE}); :local probationOver ($fmAge>=$fmWait)',
        ':local retryAllowed ($verified || $probationOver)',
        f':local failed (($verified && ($fmBad={CONSECUTIVE})) || ((!$verified) && ($fmAge>={ATTEMPT})))',
        ':local decision "hold"']
    for op,*terms in RULES:
        cond = ' && '.join(('!$' if t.startswith('!') else '$')+t.lstrip('!') for t in terms)
        lines.append(f':if (($decision="hold") && {cond}) do={{ :set decision "{op}" }}')
    lines.append(f':if (($decision="primary_off") && (!$verified)) do={{ :set fmWait ($fmWait*2); '
                 f':if ($fmWait>{MAX_AGE}) do={{ :set fmWait {MAX_AGE} }} }}')
    lines.append(':if ($decision!="hold") do={ :set fmPrefer ($decision="primary_off") }')
    return '; '.join(lines)


def preview(state, sample):
    """Один такт на синтетических входах, без обращения к интерфейсам."""
    values = dict(fmLeg=state.leg, fmAge=state.age, fmGood=state.good, fmSeen=state.seen,
                  fmBad=state.bad, fmVerified=state.verified, fmPrefer=state.prefer_alt, fmWait=state.cooldown,
                  leg=sample.leg, main=sample.main, alt=sample.alt, heard=sample.heard,
                  ok=sample.delivered and (sample.leg==2 or (sample.leg==1 and sample.heard)))
    if any(type(v) not in (int,bool) for v in values.values()):
        raise ValueError('Неверный тип состояния')
    inputs = '; '.join(f':local {k} {str(v).lower()}' for k,v in values.items())
    return '{ '+inputs+'; '+logic()+'; :put ($decision." ".$fmAge." ".$fmGood." ".$fmBad." ".$fmSeen." ".$fmVerified." ".$fmPrefer." ".$fmWait) }'


def candidate(macs):
    """Тело для отдельного испытания, не команда установки. Не запускать параллельно v1."""
    pre = [
        ':if ([/system resource get uptime]<20s) do={ :return false }',
        ':if ([/system scheduler print count-only where name=fresh-radio03 and disabled=yes]!=1) do={ :error "v1" }',
        ':if ([/system script job print count-only where script=fresh-recovery03]>1) do={ :return false }',
        ':if ([/interface wireless get fresh-wds01 disabled]) do={ :error "primary disabled" }',
        ':if ([/interface wireless wds print count-only where master-interface=wlan1]!=2) do={ :error "peers" }',
        probe(macs)]
    memory = [f':global fm{key}' for key in ('Leg','Age','Good','Bad','Seen','Verified','Prefer','Wait')]
    actions = [f':if ($decision="{op}") do={{ {cmd} }}' for op,cmd in OPS.items()]
    return '; '.join(pre+memory+[logic()]+actions)
