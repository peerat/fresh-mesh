"""Только проект команд для проверки на изолированном стенде. Не импортировать."""

from fleet import PROFILES


def build(row: dict, peers=()) -> list[tuple[str, str, str]]:
    n = row["id"]
    if (type(n) is not int or not 1 <= n <= 89 or row["role"] != "mesh"
            or row["driver"] != "wireless" or row["model"] not in PROFILES
            or row["poe_out"] != PROFILES[row["model"]][-1]):
        raise ValueError("Нужна проверка профиля mesh")
    dual = PROFILES[row["model"]][2] == 2
    result = []

    def add(menu, label, args):
        tag = f"FIELD-{n:02}-{stage}-{label}"
        command = f"{menu} add {args} comment={tag}"
        # До ручного удаления сверить единственность, владельца и все свойства.
        undo = f'{menu} remove [find where comment="{tag}"]'
        result.append((stage, command, undo))

    def change(command):
        result.append((stage, command, ""))

    def port(name):
        add("/interface mesh port", name, f"mesh=field-l2 interface={name} path-cost=10")

    stage = "lan"
    add("/interface mesh", "l2", "name=field-l2 disabled=no")
    for name in ("ether3", "ether4"):
        port(name)
    add("/ip address", "node", f"address=10.77.33.{10+n}/24 interface=field-l2")

    stage = "wifi"
    for key in ("CLIENT", "TRANSIT"):
        add("/interface wireless security-profiles", key,
            f"name=field-{key.lower()} mode=dynamic-keys authentication-types=wpa2-psk "
            f'unicast-ciphers=aes-ccm group-ciphers=aes-ccm wpa2-pre-shared-key="<{key}_PSK>"')
    radio = ('mode=ap-bridge wireless-protocol=802.11 channel-width=20mhz '
             'frequency-mode=regulatory-domain country="<COUNTRY>" wps-mode=disabled')
    change(f"/interface wireless set wlan1 {radio} band=2ghz-b/g/n frequency=<FREQ24> "
           'ssid="fresh mesh-link" hide-ssid=yes security-profile=field-transit default-authentication=no '
           "default-forwarding=no wds-mode=disabled disabled=yes")
    client = ('ssid="fresh mesh" hide-ssid=no security-profile=field-client default-authentication=yes '
              "default-forwarding=yes wds-mode=disabled disabled=yes")
    add("/interface wireless", "vap",
        f"name=field-ap master-interface=wlan1 mode=ap-bridge wps-mode=disabled {client}")
    port("field-ap")
    if dual:
        change(f"/interface wireless set wlan2 {radio} band=5ghz-a/n/ac frequency=<FREQ5> {client}")
        port("wlan2")

    stage = "firewall"
    for label, rule in (
        ("reply", "chain=input connection-state=established,related action=accept"),
        ("wan-lease", "chain=input in-interface=ether5 protocol=udp src-port=67 dst-port=68 action=accept"),
        ("wan-deny", "chain=input in-interface=ether5 action=drop"),
        ("engineer", "chain=input in-interface=field-l2 src-address=<ENGINEER_IP>/32 "
                     "protocol=tcp dst-port=22,8291 action=accept"),
        ("lease", "chain=input in-interface=field-l2 protocol=udp src-port=68 dst-port=67 action=accept"),
        ("ping", "chain=input in-interface=field-l2 protocol=icmp action=accept"),
        ("input", "chain=input action=drop"),
        ("invalid", "chain=forward connection-state=invalid action=drop"),
        ("return", "chain=forward in-interface=ether5 out-interface=field-l2 "
                   "connection-state=established,related action=accept"),
        ("egress", "chain=forward in-interface=field-l2 out-interface=ether5 "
                   "src-address=10.77.33.0/24 action=accept"),
        ("forward", "chain=forward action=drop"),
        ("no-offer", "chain=output out-interface=ether5 protocol=udp src-port=67 action=drop"),
    ):
        add("/ip firewall filter", label, rule)
    for chain in ("input", "forward", "output"):
        add("/ipv6 firewall filter", "v6-" + chain, f"chain={chain} action=drop")
    change("/ipv6 nd set [ find where default=yes ] disabled=yes")
    change("/tool mac-server set allowed-interface-list=none")
    change("/tool mac-server mac-winbox set allowed-interface-list=none")
    change("/tool mac-server ping set enabled=no")
    change("/tool romon set enabled=no")
    change("/ip neighbor discovery-settings set discover-interface-list=none")

    # Сначала ограничить управление и проверить кабельный доступ.
    for name in ("wlan1", "field-ap", *(("wlan2",) if dual else ())):
        change(f"/interface wireless set {name} disabled=no")

    stage = "wan"
    add("/ip firewall nat", "nat",
        "chain=srcnat src-address=10.77.33.0/24 out-interface=ether5 action=masquerade")
    add("/ip dhcp-client", "uplink",
        "interface=ether5 add-default-route=yes use-peer-dns=no use-peer-ntp=no disabled=no")

    stage = "transport"
    for name in ("ether1", "ether2"):
        port(name)
    for peer in sorted(set(peers)):
        if type(peer) is not int or not 1 <= peer <= 89 or peer == n:
            raise ValueError("Проверь ID соседа")
        match = f"interface=wlan1 mac-address=<PEER_{peer:02}_MAC>"
        add("/interface wireless access-list", f"access-{peer:02}",
            match + " authentication=yes forwarding=no")
        add("/interface wireless connect-list", f"connect-{peer:02}",
            match + " connect=yes security-profile=field-transit")
    change("/interface wireless set wlan1 wds-mode=dynamic-mesh wds-default-bridge=field-l2 "
           "wds-default-cost=100 wds-cost-range=50-150")

    if n == 1:
        stage = "gateway"
        add("/ip address", "primary", "address=10.77.33.1/24 interface=field-l2")
        stage = "dhcp"
        add("/ip pool", "pool", "name=field-pool ranges=10.77.33.100-10.77.33.249")
        add("/ip dhcp-server network", "network",
            "address=10.77.33.0/24 gateway=10.77.33.1 dns-server=<APPROVED_DNS>")
        add("/ip dhcp-server", "server",
            "name=field-dhcp interface=field-l2 address-pool=field-pool lease-time=1h "
            "authoritative=no conflict-detection=yes disabled=no")
    return result
