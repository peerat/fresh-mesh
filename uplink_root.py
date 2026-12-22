"""RSTP preference from a single DHCP responder on the common bridge."""
NAME = 'FM-root-v2'
ALERT = ('/ip dhcp-server alert add interface=br-fm-trunks alert-timeout=3m '
         'disabled=no comment=FM-root-v2')


def worker(*, active=False):
    action = ('''
      :if ($want="0x7000") do={ /interface bridge set $br priority=0x7000 } else={ /interface bridge set $br priority=0x8000 }
    ''' if active else ':put $want')
    report = (''':if ([/system scheduler get [find where name=FM-root-v2] run-count]=1) do={
      :log info ("FM-root-v2 stable " . $seen . " " . $want) };''' if active else ':put $seen; :put $want;')
    return ' '.join(('''
    :local br [/interface bridge find where name=br-fm-trunks and comment=FM-trunks-v1 and protocol-mode=rstp and disabled=no];
    :if (([:len $br]!=1) || ([/system resource get uptime]<1m)) do={:return 0};
    :local cur [:tostr [/interface bridge get $br priority]];
    :if (($cur!="0x7000") && ($cur!="0x8000")) do={:return 0};
    :local seen ""; :local prev ""; :local want "0x8000";
    :for step from=1 to=3 do={
      :if ($step>1) do={:delay 5s};
      :local a [/ip dhcp-server alert find where interface=br-fm-trunks and comment=FM-root-v2 and disabled=no];
      :if ([:len $a]!=1) do={:return 0};
      :local servers [/ip dhcp-server alert get $a unknown-server];
      :local id [:tostr $servers]; :local pick "neutral";
      :if (([:len $servers]=1) && ([:len $id]=17)) do={
        :local rows [/interface bridge host find where bridge=br-fm-trunks and mac-address=$id and dynamic=yes and local=no];
        :if ([:len $rows]=1) do={
          :local p [:tostr [/interface bridge host get $rows on-interface]];
          :if ([:len [/interface find where name=$p and running=yes]]=1) do={
            :if (($p="ether2") || ($p="ether3") || ($p="ether4")) do={:set pick $p; :set want "0x7000"} else={
              :if (($p="ether1") || ($p="ether5") || ($p~"^wds[0-9]+")) do={:set pick "remote"}
            }
          }
        }
      };
      :if (($step>1) && (($seen!=$pick) || ($prev!=$id))) do={:return 0};
      :set seen $pick; :set prev $id
    };
    ''' + report + '''
    :if (($cur!=$want) && ([:tostr [/interface bridge get $br priority]]=$cur)) do={''' + action + '}').split())


def migration():
    """After confirming v1 source, replace in place so there is only one writer."""
    return [ALERT,
            '/system scheduler set [find where name=FM-root-v1 and comment=FM-root-v1] '
            f'name={NAME} comment={NAME} interval=1m policy=read,write on-event={{ {worker(active=True)} }}']
