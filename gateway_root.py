"""Autonomous RSTP root preference for one enrolled, trusted L2 gateway."""
import re

NAME = 'FM-root-v1'


def worker(gateway, *, active=False):
    if (not isinstance(gateway, str) or not re.fullmatch(r'(?:[\dA-Fa-f]{2}:){5}[\dA-Fa-f]{2}', gateway, re.ASCII)
            or int(gateway[:2], 16) & 1 or int(gateway.replace(':', ''), 16) == 0):
        raise ValueError('Нужен индивидуальный MAC шлюза')
    action = ('/interface bridge set $br priority=$want'
              if active else ':put $want')
    report = (':if ([/system scheduler get [find where name=FM-root-v1] run-count]=1) do={:log info ("FM-root-v1 stable " . $seen . " " . $want)}'
              if active else ':put $seen; :put $want')
    return ' '.join(f'''
    :local seen ""; :local want "0x8000";
    :local now [/system resource get uptime];
    :local br [/interface bridge find where name=br-fm-trunks and comment=FM-trunks-v1 and protocol-mode=rstp and disabled=no];
    :if (([:len $br]!=1) || ($now<1m)) do={{:return 0}};
    :local cur [:tostr [/interface bridge get $br priority]];
    :if (($cur!="0x7000") && ($cur!="0x8000")) do={{:return 0}};
    :for step from=1 to=3 do={{ :if ($step>1) do={{:delay 5s}}; :local rows [/interface bridge host find where bridge=br-fm-trunks and mac-address={gateway.upper()} and dynamic=yes and local=no];
    :local pick "";
    :if ([:len $rows]>1) do={{:return 0}}; :if ([:len $rows]=0) do={{:set pick "absent"}};
    :if ([:len $rows]=1) do={{
      :local p [:tostr [/interface bridge host get $rows on-interface]];
      :if ([:len [/interface find where name=$p and running=yes]]=1) do={{
        :if (($p="ether2") || ($p="ether3") || ($p="ether4")) do={{
          :set pick $p; :set want "0x7000"
        }} else={{
          :if (($p="ether1") || ($p="ether5") || ($p~"^wds[0-9]+")) do={{
            :set pick "remote"
          }} else={{:return 0}}
        }}
      }}
    }};
    :if (($pick="") || (($step>1) && ($seen!=$pick))) do={{:return 0}};
    :set seen $pick
    }};
    {report};
    :if (($cur!=$want) && ([:tostr [/interface bridge get $br priority]]=$cur)) do={{{action}}}
    '''.split())


def install(gateway):
    # The deployment tool also compares current source before skipping an existing job.
    return (f'/system scheduler add name={NAME} comment={NAME} interval=1m start-time=startup '
            'policy=read,write disabled=no on-event={ ' + worker(gateway, active=True) + ' }')
