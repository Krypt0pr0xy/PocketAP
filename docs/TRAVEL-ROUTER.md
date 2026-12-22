# PocketAP als Travel-Router – Vergleich und fehlende Funktionen

Verglichen mit [RaspAP](https://github.com/RaspAP/raspap-webgui) (R), GL.iNet-Firmware (G, OpenWrt-basiert),
OpenWrt [travelmate](https://github.com/openwrt/packages/tree/master/net/travelmate) (T) und
[linux-router](https://github.com/garywill/linux-router) (L). Stand: Dezember 2026, Linux-Version 0.6.13.

## Hat PocketAP schon

Eigenes WLAN (2,4/5 GHz, breite Kanäle, Ländercode, QR-Code) · WLAN-Client als Uplink (Repeater) · Ethernet-WAN ·
eigene LAN-Netze mit DHCP · Rollen pro Anschluss · Standorte (am Router erkannt) · Notfall-WLAN · NAT für IPv4 und IPv6 ·
DNS-Werbeblocker mit eigener Liste · DNS-Log pro Gerät · Geräte-Netzkarte und Netzwerkscan · Speedtest ·
Hardware-Status · Web-GUI mit Admin- und Benutzerrollen, 5 Designs · SMB- und Web-Dateiserver · RTL-SDR-Server ·
Reticulum/LXMF mit Chat-Seite · Update im Web-GUI und automatisch · Android-App mit derselben Oberfläche.

## Fehlt noch

| Prio | Funktion | Wozu unterwegs | Bei |
|---|---|---|---|
| 1 | **Captive-Portal-Hilfe** | Hotel- und Flughafen-WLAN mit Login-Seite: Portal erkennen, Login-Seite im Web-GUI öffnen, danach Internet für alle | R G T |
| 1 | **VPN-Client WireGuard / OpenVPN** mit Kill-Switch | Sicher im fremden WLAN, `.conf`/`.ovpn` hochladen, ohne VPN kein Verkehr | R G |
| 1 | **Mehrere gespeicherte Uplink-WLANs** mit Priorität und Internet-Check | Automatisch das beste bekannte WLAN nehmen, bei Ausfall wechseln (statt nur einem WLAN pro Standort) | T G |
| 1 | **MAC-Klonen / zufällige MAC** am Uplink | Hotel erlaubt nur ein Gerät: MAC des Laptops übernehmen; Privatsphäre | R G L |
| 1 | **Uhrzeit / NTP und Zeitzone** im Web-GUI | Boards ohne Echtzeituhr (BeagleBone): falsche Zeit lässt HTTPS, Updates und Logs scheitern | G R |
| 2 | **Handy-Tethering / LTE-Stick als WAN** erkannt und bevorzugt | Mobilfunk als Uplink, wenn kein WLAN da ist (Rückfall-Reihenfolge) | G |
| 2 | **Fernzugriff (Tailscale / ZeroTier)** | Daheim auf PocketAP oder durch PocketAP ins Heimnetz | R G |
| 2 | **Gäste-WLAN / Client-Isolation** | Zweites WLAN ohne Zugriff auf Dateien und GUI, Geräte sehen sich nicht | G L R |
| 2 | **Geräte sperren (MAC-Liste)**, Kindersicherung, Zeitpläne | Einzelne Geräte vom Internet trennen | G L |
| 2 | **Verschlüsseltes DNS** (DoH/DoT) und eigene DNS-Server | Fremder Router sieht und fälscht keine DNS-Anfragen | G L |
| 2 | **Datenverbrauch pro Tag und Gerät**, Limit | Begrenzte mobile Daten im Blick | G R |
| 2 | **WPA3 (SAE)**, verstecktes WLAN, Sendeleistung | Moderne Sicherheit, weniger Funk in Nachbarschaft | L |
| 2 | **HTTPS für das Web-GUI** | Passwort nicht im Klartext im eigenen WLAN | R G |
| 2 | **Sicherung / Wiederherstellung** der Einstellungen, Werkseinstellung | Neues Gerät schnell einrichten, Reset bei Fehlkonfiguration | G |
| 3 | **Status-LEDs und Taster** (BeagleBone USR-LEDs, GPIO-Knopf) | Zustand ohne Handy sehen; Knopf für Notfall-WLAN oder Reset | G |
| 3 | **QoS / SQM** | Videocalls flüssig, wenn andere Geräte laden | G |
| 3 | **Port-Weiterleitung, UPnP** | Spielkonsolen, Server hinter PocketAP | G R |
| 3 | **Tor / transparenter Proxy** für alle Geräte | Anonym surfen (heute nur SOCKS-Kette auf Android) | G L |
| 3 | **Benachrichtigungen** (Mail, ntfy) | Uplink gewechselt, Update installiert, USB-Strom fehlt | T |
| 3 | **Englische Oberfläche** | Mitreisende ohne Deutsch | R G |
| 3 | **Fertiges SD-Karten-Image** | Ohne Konsole: Image flashen, einstecken, fertig | R |
| 3 | **Akku-Anzeige** (USB-Powerbank-HAT, UPS) | Restlaufzeit unterwegs | G |

Empfohlene Reihenfolge: Captive-Portal-Hilfe, NTP/Zeitzone, mehrere Uplink-WLANs, MAC-Klonen, WireGuard-Client.
