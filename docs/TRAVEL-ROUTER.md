# PocketAP als Travel-Router – Vergleich und fehlende Funktionen

Verglichen mit [RaspAP](https://github.com/RaspAP/raspap-webgui) (R), GL.iNet-Firmware (G, OpenWrt-basiert),
OpenWrt [travelmate](https://github.com/openwrt/packages/tree/master/net/travelmate) (T) und
[linux-router](https://github.com/garywill/linux-router) (L). Stand: Dezember 2026, Linux-Version 0.7.0 – alle Punkte der Liste sind umgesetzt.

## Hat PocketAP schon

Eigenes WLAN (2,4/5 GHz, breite Kanäle, Ländercode, QR-Code) · WLAN-Client als Uplink (Repeater) · Ethernet-WAN ·
eigene LAN-Netze mit DHCP · Rollen pro Anschluss · Standorte (am Router erkannt) · Notfall-WLAN · NAT für IPv4 und IPv6 ·
DNS-Werbeblocker mit eigener Liste · DNS-Log pro Gerät · Geräte-Netzkarte und Netzwerkscan · Speedtest ·
Hardware-Status · Web-GUI mit Admin- und Benutzerrollen, 5 Designs · SMB- und Web-Dateiserver · RTL-SDR-Server ·
Reticulum/LXMF mit Chat-Seite · Update im Web-GUI und automatisch · Android-App mit derselben Oberfläche.

## Seit 0.7.0 (Mehr → Unterwegs / Regeln / System)

| Funktion | Umsetzung | Seite |
|---|---|---|
| Captive-Portal-Hilfe | Internet-Check alle 60 s (20 s während Login) über `generate_204`/`connecttest`; Banner mit „Login-Seite öffnen“; DNS kommt so lange vom fremden WLAN, Kill-Switch lässt den Login durch | Start, Netzwerk, Unterwegs |
| Uhrzeit / Zeitzone | Zeit aus NTP, sonst aus dem `Date`-Header des Internet-Checks oder dem Browser (Abweichung > 2 min); Zeitzone per `timedatectl` | Unterwegs |
| Mehrere bekannte WLANs | Liste mit Reihenfolge; wechselt nach 60 s ohne Verbindung oder 3 min ohne Internet zum nächsten WLAN in Reichweite; neue WLANs kommen von selbst dazu | Unterwegs |
| MAC-Klonen | pro Uplink „Original / zufällig (fest pro WLAN) / eigene“, Geräte im eigenen WLAN als Vorschlag | Netzwerk → Anschluss |
| WireGuard / OpenVPN + Kill-Switch | `.conf`/`.ovpn` hochladen (gefährliche Befehle werden entfernt), Kill-Switch in nftables | Unterwegs |
| Tailscale / ZeroTier | `tailscale up --advertise-routes`, `zerotier-cli join` (Programme selbst installieren) | Unterwegs |
| Handy / LTE als Uplink | Routen-Metrik Ethernet < WLAN < Mobilfunk (USB-Tethering, LTE-Stick) | Unterwegs |
| Gäste-WLAN, Client-Isolation | zweite BSS `pa-guest` mit eigenem Netz, nur Internet; `ap_isolate` | Regeln |
| Geräte sperren, Zeitpläne | pro MAC sperren, Zeitfenster (z. B. 20:00–07:00), Tageslimit | Regeln |
| Verschlüsseltes DNS | DNS über TLS mit stubby (Cloudflare, Quad9, Google, Mullvad) oder eigene Server; DNS-Zwang | Regeln |
| Datenverbrauch | Uplink-Summen heute/Monat, Warnung ab Monatslimit; pro Gerät per Firewall-Zähler | Regeln |
| WPA3, verstecktes WLAN, Sendeleistung | WPA2 / WPA2+WPA3 / WPA3, `ignore_broadcast_ssid`, `iw txpower` | Start → Access Point |
| HTTPS | eigener Port 8443, Zertifikat entsteht auf dem Gerät (nie im Git), Fingerabdruck im GUI | System |
| Sicherung / Reset | Einstellungen + Benutzer + VPN als eine Datei; Werkseinstellung behält Admin-Passwort | System |
| LEDs und Taster | BeagleBone USR1–3 = Internet, WLAN, VPN; Taster an GPIO: kurz = Notfall-WLAN, 10 s = Anschlüsse zurücksetzen | System |
| QoS | `tc cake` auf dem Uplink (Download über IFB) | Regeln |
| Port-Weiterleitung, UPnP | DNAT-Regeln, miniupnpd mit eigener nftables-Tabelle (nur aus den eigenen Netzen, Ports ab 1024) | Regeln |
| Tor | transparenter Proxy für alle Geräte (TCP + DNS) | Regeln |
| Benachrichtigungen | ntfy: Internet weg/da, Login-Seite, Datenlimit, Notfall-WLAN | System |
| Englische Oberfläche | Umschalter Deutsch/English (pro Browser) | System |
| SD-Karten-Image | `scripts/build-image.sh` (experimentell): legt das Paket in ein Debian-/Raspberry-Pi-OS-Image, Installation beim ersten Start mit Internet | – |
| Akku-Anzeige | `power_supply` Typ Battery (Prozent, Restzeit) | Hardware |

Fehlende Programme (wireguard-tools, openvpn, tor, stubby, miniupnpd-nftables) installiert ein Knopf im GUI per apt.

## Netzwerk-Sicherheit (seit 0.7.2, Unterwegs)

Prüft das verbundene fremde Netz bei jedem neuen Netz, alle 30 min und die Router-Adresse alle 30 s:

| Prüfung | Erkennt |
|---|---|
| WLAN-Verschlüsselung (`iw scan dump`) | offen, WEP, WPA/TKIP, WPA2, WPA3, Enterprise |
| Fake-Hotspot | zweites WLAN gleichen Namens mit schwächerer Sicherheit |
| Router (ARP) | Router-MAC ändert sich oder gehört mehreren Adressen (ARP-Spoofing) |
| DNS | falsche Antworten für `one.one.one.one`/`dns.google`, Umleitung nicht vorhandener Namen |
| HTTPS | ungültige Zertifikate bei Google, Cloudflare, Wikipedia (Abfangen); falsche Uhr wird erkannt |
| IPv6 | mehrere Router |
| Erreichbarkeit | andere Geräte im Netz, PocketAP-Dienste vom Uplink aus |

**Risiko-Stufen:** 1 Gering (bekanntes/gesichertes Netz) · 2 Mittel (fremdes verschlüsseltes Netz) · 3 Hoch (offen, schwach,
auffällig) · 4 Sehr hoch (Angriffszeichen). Zu jeder Stufe: VPN, Kill-Switch, verschlüsseltes DNS, Sperre und Tor als
„nötig / empfohlen / optional / nicht nötig / aktiv“, mit Knopf zum Einschalten. Tor ist nur für Anonymität nötig, gegen
unsichere WLANs reicht ein VPN. Bei Stufe 3–4 Warnung auf Start, bei neuen Angriffszeichen Log und ntfy.

**Sperre im fremden Netz** (`uplinkShield`): Web-GUI, HTTPS und SMB vom Uplink aus gesperrt – automatisch bei offenem
WLAN, Login-Seite oder unbekanntem Standort (wenn Standorte gespeichert sind), oder immer/nie.

## Von linux-router (lnxrouter) übernommen (0.8.3)

Stromsparen des WLAN-Sticks aus (mehr Tempo, weniger Aussetzer), IPv6-Adresse erst nach dem Start von hostapd (der nimmt sie
beim Wechsel in den AP-Modus weg), eigene MAC für das zweite Netz auf demselben Stick (eigenes neben fremdem WLAN).
Anders als dort: Weiterleitung mit nftables-Flowtable statt iptables, Umschalten ohne Neustart.

## Grenzen

- DNS über HTTPS (DoH) gibt es nicht, nur DoT; Geräte mit eigenem DoH umgehen den Filter.
- Datenverbrauch pro Gerät schaltet die Flowtable ab (Zähler sehen sonst nur das erste Paket).
- Tailscale und ZeroTier kommen nicht aus Debian: Installation nach Anleitung der Anbieter.
- Gäste-WLAN braucht einen Stick mit mehreren BSS (`iw phy` → „valid interface combinations“); sonst startet das WLAN ohne Gäste und das GUI zeigt den Grund.
