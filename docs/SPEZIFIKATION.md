# PocketAP – Spezifikation

Stand: Version 0.4.1 (Dezember 2026). Gilt für die Android-App und die Linux-Version (Raspberry Pi, BeagleBone, Debian).

## 1. Zweck

PocketAP ist ein Homelab für unterwegs: ein eigenes WLAN, in dem Laptop, Tablet und andere Handys
Dateien austauschen, Internet teilen, vor Werbung und Trackern geschützt sind, einen RTL-SDR-Stick
im Netz nutzen und über das verschlüsselte Mesh-Netz Reticulum Nachrichten austauschen – auch ohne Internet.

| Plattform | Rolle | Bedienung |
|---|---|---|
| Android 10+ (App) | Ohne Root, alles im App-Prozess; nichts an den Systemeinstellungen bleibt verändert | Compose-Oberfläche auf dem Handy; Web-GUI für Dateien |
| Linux (Paket `pocketap`) | Systemdienst `pocketapd` als root, voller Netzwerkzugriff | Web-GUI (Admin und Dateien) |

## 2. Funktionen

### 2.1 Access Point
| | Android | Linux |
|---|---|---|
| Technik | Wi-Fi-Direct-Gruppe (eigener Name `DIRECT-PA-…`, Passwort) oder Local-Only-Hotspot; Modus „Ohne AP“ | hostapd (2,4 oder 5 GHz, Ländercode), dnsmasq für DHCP; bei WLAN-Uplink virtuelle Schnittstelle `uap0` |
| Adresse | vom System, meist `192.168.49.1` | einstellbar, Standard `192.168.49.1/24` |
| IPv6 | Link-Local und System-Adressen | eigenes ULA-Präfix mit Router Advertisements |
| Internet teilen | HTTP/HTTPS-Proxy mit PAC-Datei (kein NAT ohne Root) | NAT für IPv4 und IPv6 (nftables) |
| Beitreten | QR-Code (WIFI:-Format) | QR-Code im Web-GUI |

Muss-Anforderungen:
- Das WLAN-Passwort hat 8–63 Zeichen; ohne Eingabe wird ein zufälliges erzeugt.
- Beim Stoppen werden AP, NAT, Firewall-Regeln, sysctl-Werte und die NetworkManager-Einstellung zurückgesetzt (Linux) bzw. alle Dienste beendet (Android).
- Dienste werden nur auf den PocketAP-Netzen angeboten (AP, USB, optional Ethernet), nie auf dem Uplink.

### 2.1a Netzwerk-Anschlüsse (Linux)
Pro Schnittstelle wählbar (Web-GUI → Geräte → Netzwerk-Anschlüsse):

| Rolle | Wirkung |
|---|---|
| Automatisch | bisheriges Verhalten (AP auf `wifiIface`, Dienste je nach „Über USB/Ethernet anbieten“) |
| WLAN-Access-Point | hostapd auf dieser Karte (z. B. `wlan0`) |
| Internet (WAN/Uplink) | NAT nur über diese Schnittstellen (z. B. `wlan1` im Hotel-WLAN); nie Dienste darauf |
| Eigenes Netz (DHCP + NAT) | feste Adresse (z. B. `eth1` = `10.7.0.1/24`), DHCP/DNS-Filter von dnsmasq, IPv6-ULA, NAT zum Uplink; Dienste darauf |
| Nur Dienste | Web, SMB, Mesh, rtl_tcp darauf anbieten, kein DHCP |
| Nicht verwenden | keine Dienste |

Die PocketAP-Netze (AP und LAN-Anschlüsse) dürfen untereinander kommunizieren; die Firewall lässt Verkehr nur zum Uplink
und zurück zu. Android: ohne Root entscheidet das System über das Routing, dort gibt es keine Rollen.

### 2.2 Dateien
| | Android | Linux |
|---|---|---|
| SMB | eigener SMB-2/3-Server, Port 4445, NTLMv2 und Signierung | Samba mit eigener Konfiguration, Port 445 (Fallback 4445) |
| Web | Web-GUI auf Port 8080 (Dateimanager), dazu `/f/…`-Pfade mit HTTP-Basic-Auth | Web-GUI auf Port 8080 |
| Ordner | `Android/data/com.pocketap/files/Share` | einstellbar, Standard `/srv/pocketap` |
| Rechte | Admin, Benutzerkonten, Freigabe-Benutzer; „Nur lesen“; optional Gastzugang | dito; Benutzerkonten gelten auch für Samba (Systemkonto `pa_<name>`) |

### 2.2a Anmeldung und Benutzer (Web-GUI, Linux und Android)
- `admin`: alles (Einstellungen, Benutzer, Mesh des Knotens). Passwort: Linux `pocketapd --info`, Android in der App.
- Benutzerkonten (vom Admin angelegt, max. 50): gemeinsame Freigabe plus eigene LXMF-Adresse mit eigenen Chats;
  eigenes Passwort änderbar. Passwörter nur als PBKDF2-SHA256-Hash gespeichert.
- Freigabe-Benutzer: nur Dateien (wie bisher, auch für SMB).
- Löschen oder Passwortwechsel beendet die Sitzungen des Benutzers sofort.

### 2.3 Sicherheit und Werbeblocker
- Eingebaute Sperrliste plus eigene Liste (eine Domain pro Zeile, hosts-Format erlaubt). Subdomains werden mitgesperrt.
- Android: Sperre im Proxy für andere Geräte und optional DNS-Filter-VPN für das Handy selbst (IPv4 und IPv6).
- Linux: dnsmasq beantwortet gesperrte Domains mit `0.0.0.0` und `::`; DNS-Anfragen pro Gerät im Log.

### 2.4 RTL-SDR-Server
- rtl_tcp-Protokoll (12-Byte-Header `RTL0`, 5-Byte-Befehle), Port 1234, ein Client gleichzeitig.
- Android: librtlsdr und libusb per JNI über USB-OTG. Linux: Programm `rtl_tcp` (`-a ::`).

### 2.5 Reticulum und LXMF
- Transport-Knoten (leitet für andere weiter), abschaltbar.
- Schnittstellen: AutoInterface im PocketAP-Netz, TCP-Server (Port 4242, 0 = aus), TCP-Verbindungen zu anderen Knoten, optional öffentliches Testnetz.
- LXMF: eigene Adresse, Chat (Sideband, NomadNet, MeshChat kompatibel), optional Propagation-Node.
- Jeder Web-GUI-Benutzer hat eine eigene LXMF-Identität (eigener Router, eigene Nachrichten), alle über denselben
  Transport-Knoten; Nachrichten an Offline-Teilnehmer laufen über den eigenen Propagation-Node.
- Linux zusätzlich: RNode-LoRa per USB (Frequenz, Bandbreite, Spreading-Faktor, Coding-Rate, Sendeleistung).
- Android: RNS und LXMF laufen unverändert in eingebettetem Python im eigenen Prozess `:mesh`.
- Änderungen an den Reticulum-Einstellungen starten den Knoten neu (Linux: der ganze Dienst).

### 2.6 Geräte und Log
- Schnittstellen und USB-Geräte, verbundene WLAN-Geräte, Netzwerkscan (nur IPv4) mit offenen Ports, Traffic pro Gerät.
- Ereignislog (je 400 Einträge) und Verbindungs- bzw. DNS-Log.

### 2.7 Designs und Updates
- Fünf Designs (Standard, Kontrast, Feuilleton, Magazin, Terminal), je hell/dunkel/System – gleich in App und Web-GUI (`webui/themes.js` wird aus `Theme.kt` erzeugt).
- Android: Update vom Branch `apk` (`version.json`, SHA-256). Linux: Update im Web-GUI (`linux-version.json`, SHA-256, Installation mit `apt-get`).

## 3. Ports

| Dienst | Android | Linux | Erreichbar von |
|---|---|---|---|
| Web-GUI | 8080 | 8080 | PocketAP-Netze |
| SMB | 4445 | 445 | PocketAP-Netze |
| Proxy | 8282 | – | PocketAP-Netze |
| DNS/DHCP | – | 53, 67 (dnsmasq) | AP |
| rtl_tcp | 1234 | 1234 | PocketAP-Netze |
| Reticulum TCP | 4242 | 4242 | Android: AP-Adresse (ohne AP alle Netze); Linux: PocketAP-Netze (nftables) |
| Reticulum intern | 127.0.0.1, zufällig, mit Token | 37438/37439 (Shared Instance) | nur lokal |

## 4. Sicherheitsanforderungen

- Web-GUI: Anmeldung mit Cookie-Sitzung (`HttpOnly`, `SameSite=Strict`); jede ändernde Anfrage braucht den Header `X-PocketAP: 1` (kein CSRF per Formular).
- Rollen: `admin` (nur Linux; alles) und `files` (nur Dateimanager). Abmelden macht die Sitzung auf dem Server ungültig; ein Passwortwechsel meldet auf Android alle Browser ab.
- Pfade werden kanonisch aufgelöst; Zugriffe ausserhalb der Freigabe ergeben 403.
- Downloads immer als Anhang (`Content-Disposition: attachment`, Linux zusätzlich `CSP: sandbox`): hochgeladenes HTML läuft nie im Ursprung des GUI.
- Content-Security-Policy `default-src 'self'` für das GUI; keine fremden Skripte.
- Linux: Einstellungen werden typ- und inhaltsgeprüft (keine Steuerzeichen, gültige Benutzer- und Freigabenamen, keine Systemordner als Freigabe), damit sie nicht in Konfigurationsdateien eingeschleust werden können. Dateien mit Geheimnissen: Modus 0600.
- Updates nur über HTTPS mit geprüfter SHA-256-Summe. Mitgelieferte Wheels (RNS, LXMF) sind per Hash festgelegt.

## 5. Nicht-Ziele und Grenzen

- Android ohne Root: kein NAT, SMB nicht auf Port 445, kein Admin-Zugang über das Web-GUI.
- Kein Netzwerkscan von IPv6-Netzen.
- Reticulum auf Android ohne RNode.
- Die Linux-Version braucht Root; sie ist für dedizierte Geräte gedacht, nicht für Desktop-Rechner im Alltag.

## 6. Qualitätssicherung

| Bereich | Tests |
|---|---|
| Android | Unit-, Netz-, SMB- (mit smbclient), IPv6-, Web-GUI- und UI-Tests mit Screenshots (Robolectric/Roborazzi) |
| Linux | Einheiten (Konfigurationen, Parser, Validierung), Web-API (Rollen, CSRF, Pfade, Nur lesen, Abmelden), Mesh-Integration mit zwei echten Reticulum-Knoten |
| Web-GUI | Durchklicken im Chromium (Demo-Modus `pocketapd --demo`) |
