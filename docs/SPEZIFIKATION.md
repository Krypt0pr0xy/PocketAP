# PocketAP – Spezifikation

Stand: Version 0.6.4 (Dezember 2026). Gilt für die Android-App und die Linux-Version (Raspberry Pi, BeagleBone, Debian).

## 1. Zweck

PocketAP ist ein Homelab für unterwegs: ein eigenes WLAN, in dem Laptop, Tablet und andere Handys
Dateien austauschen, Internet teilen, vor Werbung und Trackern geschützt sind, einen RTL-SDR-Stick
im Netz nutzen und über das verschlüsselte Mesh-Netz Reticulum Nachrichten austauschen – auch ohne Internet.

| Plattform | Rolle | Bedienung |
|---|---|---|
| Android 10+ (App) | Ohne Root, alles im App-Prozess; nichts an den Systemeinstellungen bleibt verändert | Dasselbe Web-GUI in einem WebView (lokaler Server nur auf 127.0.0.1, App-Sitzung als Admin); Browser im WLAN |
| Linux (Paket `pocketap`) | Systemdienst `pocketapd` als root, voller Netzwerkzugriff | Web-GUI (Admin und Dateien) |

Ein einziges Web-GUI (`webui/`, HTML/JS ohne Build) für App, Browser und Linux: gleiche Menüs, gleiches Aussehen
(siehe [Menüs](MENUES.md)). Plattform-Unterschiede kommen über Feature-Flags der API (`/api/info`).

## 2. Funktionen

### 2.1 Access Point
| | Android | Linux |
|---|---|---|
| Technik | Wi-Fi-Direct-Gruppe (eigener Name `DIRECT-PA-…`, Passwort) oder Local-Only-Hotspot; Modus „Ohne AP“ | hostapd (2,4 oder 5 GHz, Ländercode; breite Kanäle 40 MHz auf 2,4 GHz und 80 MHz auf 5 GHz je nach Chip, sonst 20 MHz), dnsmasq für DHCP; bei WLAN-Uplink virtuelle Schnittstelle `uap0`; Notfall-WLAN, wenn das fremde WLAN fehlt |
| Adresse | vom System, meist `192.168.49.1` | einstellbar, Standard `192.168.49.1/24` |
| IPv6 | Link-Local und System-Adressen | eigenes ULA-Präfix mit Router Advertisements |
| Internet teilen | HTTP/HTTPS-Proxy mit PAC-Datei (kein NAT ohne Root) | NAT für IPv4 und IPv6 (nftables) |
| Beitreten | QR-Code (WIFI:-Format) | QR-Code im Web-GUI |

Muss-Anforderungen:
- Das WLAN-Passwort hat 8–63 Zeichen; ohne Eingabe wird ein zufälliges erzeugt.
- Beim Stoppen werden AP, NAT, Firewall-Regeln, sysctl-Werte und die NetworkManager-Einstellung zurückgesetzt (Linux) bzw. alle Dienste beendet (Android).
- Dienste werden nur auf den PocketAP-Netzen angeboten (AP, USB, optional Ethernet), nie auf dem Uplink.

### 2.1a Netzwerk-Anschlüsse (Linux)
Pro Schnittstelle wählbar (Web-GUI → Netzwerk → Anschluss antippen → „wofür?“):

| Rolle | Anzeige | Wirkung |
|---|---|---|
| `auto` | Automatisch | bisheriges Verhalten (AP auf `wifiIface`, Dienste je nach „Über USB/Ethernet anbieten“) |
| `ap` | Eigenes WLAN | hostapd auf dieser Karte (z. B. `wlan0`); höchstens eine |
| `wan` | Internet holen | NAT nur über diese Schnittstellen; nie Dienste darauf |
| `sta` | Mit WLAN verbinden | WLAN-Client als Uplink (SSID 1–32 Bytes, Passwort leer oder 8–63): NetworkManager oder wpa_supplicant + DHCP-Client |
| `lan` | Eigenes Netz / PC-Netz | feste private Adresse (z. B. `eth1` = `10.10.0.1/24`, `usb0` = `192.168.7.2/24`), DHCP/DNS-Filter, IPv6-ULA, NAT zum Uplink; Dienste darauf |
| `services` | Nur Dienste | Web, SMB, Mesh, rtl_tcp darauf anbieten, kein DHCP |
| `off` | Aus | keine Dienste |

- systemd-networkd und NetworkManager lassen verwendete Anschlüsse in Ruhe (Laufzeit-Datei `/run/systemd/network/00-pocketap-<if>.network`), beim Stoppen wird das zurückgenommen.
- Fällt nur der Access Point aus (Stick fehlt, zu wenig Strom), laufen Internet-Weitergabe, LAN und USB weiter; neuer Versuch alle 2 Minuten. Die Fehlermeldung nennt die Ursache in Klartext (USB-Strom aus dem Kernel-Log).

### 2.1b Standorte und Assistent (Linux)
- Ein Standort (max. 20) speichert Name und Rollen, optional die MAC des Routers am Uplink. Beim Start lädt PocketAP den Standort, dessen Router gerade erreichbar ist.
- Erster Start ohne Einstellungen: PocketAP wendet den Vorschlag sofort an (`setupDone` bleibt falsch, das Web-GUI öffnet den Assistenten).
- Vorschlag: erste AP-fähige WLAN-Karte = eigenes WLAN; Anschluss mit Standard-Route (sonst der erste kabelgebundene mit Adresse) = Internet; USB-Gadget (`usb0`, BeagleBone) = PC-Netz 192.168.7.2/24; weitere Netzwerkkarten = eigenes Subnetz `10.<x>.0.1/24` (erstes freies ab 10.10).
- Wird eine Netzwerkkarte ohne Rolle eingesteckt, fragt das Web-GUI („Neuer Anschluss“) und speichert die Antwort im aktuellen Standort.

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
- Linux: eigene **Chat-Seite** auf Port 8081 (`chatPort`, 0 = aus) – nur Anmeldung und LXMF-Chat, keine Verwaltung und
  keine Dateien, eigenes Sitzungs-Cookie (`pachat`). Wer im PocketAP-Netz ist (WLAN, LAN, USB, nicht der Uplink), kann dort
  ein eigenes Konto anlegen (`chatSignup`, abschaltbar): es bekommt eine eigene LXMF-Adresse, gilt aber nur für den Chat
  (kein Login im Haupt-GUI, kein Samba, „nur Chat“ in der Benutzerliste). Benutzer und Admin (Knotenadresse) können sich
  dort ebenfalls anmelden. Konten auf demselben PocketAP sehen sich in „In der Nähe gehört“ (Markierung „hier“) und
  schreiben sich direkt.

### 2.6 Geräte und Log
- Linux, Geräte-Erkennung wie PocketNETScan: ARP-Scan (AF_PACKET), Namen über mDNS, NetBIOS, UPnP/SSDP und Reverse-DNS, Hersteller aus der MAC (OUI-Liste), zufällige MACs erkannt, offene TCP-Ports, WLAN-Signal aus `iw station dump`, DNS-Anfragen pro Gerät; Wake-on-LAN.
- Gescannt werden die eigenen Netze; fremde Netze (Uplink) nur, wenn der Admin sie unter „Geräte“ wählt – diese Wahl wird gespeichert (`scan-nets.json`) und von der automatischen Suche beim Öffnen der Netzwerk-Seite wiederverwendet.
- Netzkarte (Kraft-Layout): PocketAP, Netze, Geräte, Router, Internet; Beschriftungen nur, wo Platz ist.
- Android: verbundene Geräte und Netzwerkscan (Ping/TCP) mit offenen Ports, Traffic pro Gerät.
- Ereignislog (je 400 Einträge) und Verbindungs- bzw. DNS-Log.

### 2.6a Hardware und USB-Strom (Linux)
- Treiber kommen aus dem Kernel; das Paket empfiehlt die Firmware-Pakete `firmware-realtek`, `firmware-mediatek`, `firmware-atheros`, `firmware-misc-nonfree`.
- Meldet der Kernel einen abgeschalteten USB-Anschluss (`VBUS_ERROR`, Überstrom) oder ein unterversorgtes Gerät (`mac power on failed`, Fehler `-71`) nach dem letzten erfolgreich erkannten Gerät, zeigt die Netzwerk-Seite „USB: zu wenig Strom“. Die Seite listet alle USB-Geräte (Gerät gelistet, aber kein Anschluss = Treiber/Firmware fehlt).

- Weiterleitung mit NAT nutzt eine nftables-Flowtable (`flowtable fast`, Software-Fast-Path): bestehende TCP/UDP-Verbindungen
  zwischen PocketAP-Netzen und Uplink umgehen den Regelsatz – weniger CPU pro Paket. Kann der Kernel das nicht, gilt der normale Weg.
- Hardware-Seite: Auslastung = Durchschnitt seit der letzten Abfrage (alle 5 s), Kernel-Log höchstens alle 30 s.
  Temperatur aus `/sys/class/thermal` und `hwmon`; der AM335x des BeagleBone hat keinen vom Kernel unterstützten Sensor
  (`ti-soc-thermal` kennt ihn nicht), externe I²C-Sensoren mit Kernel-Treiber (LM75, TMP102 …) erscheinen automatisch.

### 2.7 Designs und Updates
- Fünf Designs (Standard, Kontrast, Feuilleton, Magazin, Terminal), je hell/dunkel/System – gleich in App und Web-GUI (`webui/themes.js` wird aus `Theme.kt` erzeugt).
- Android: Update vom Branch `apk` (`version.json`, SHA-256). Linux: Update im Web-GUI (`linux-version.json`, SHA-256, Installation mit `apt-get`).
- Linux: automatisches Update (`autoUpdate`, Standard an): sucht 10 min nach dem Start und dann alle 6 Stunden, installiert
  eine neue Version in der Stunde `autoUpdateHour` (Standard 3 Uhr, Ortszeit), damit der kurze Neustart nicht stört.
- Linux: Notfall-WLAN (`rescueAp`, Standard an): Ist kein eigenes WLAN aktiv und das fremde WLAN (Rolle „Mit WLAN
  verbinden“) 3 Minuten nicht erreichbar, öffnet dieser Stick vorübergehend das eigene WLAN (gespeicherte Rollen bleiben).
  Alle 15 Minuten neuer Versuch mit dem fremden WLAN, wenn niemand verbunden ist; neue Rollen beenden es sofort.
  Startet das eigene WLAN nicht, laufen LAN und USB trotzdem (neuer Versuch alle 2 Minuten).
  Schalter in Einstellungen; Fehler stehen im Log.

### 2.8 Travel-Router (Linux)

Login-Seiten fremder WLANs erkennen, Uhrzeit ohne Echtzeituhr, mehrere bekannte WLANs mit automatischem Wechsel,
MAC-Klonen, VPN mit Kill-Switch, Tailscale/ZeroTier, Uplink-Vorrang Kabel > WLAN > Mobilfunk, Gäste-WLAN, Geräte-Regeln
(Sperre, Zeitfenster, Tageslimit), DNS über TLS, Datenverbrauch, WPA3/verstecktes WLAN/Sendeleistung, HTTPS,
Sicherung/Reset, LEDs und Taster, QoS, Port-Weiterleitung/UPnP, Tor, ntfy, englische Oberfläche. Details in
[TRAVEL-ROUTER.md](TRAVEL-ROUTER.md).

### 2.9 Home-Bildschirm-App (iPhone, iPad, Android-Browser)

Web-GUI und Chat-Seite haben je ein Web-App-Manifest (`manifest.webmanifest`, `chat.webmanifest`), Icons ohne Transparenz
(`img/apple-touch-icon.png` 180 px, 192/512 px, maskierbar) und laufen vom Home-Bildschirm im Vollbild mit Abstand zu Notch
und Gestenleiste. Auf iPhone/iPad in Safari zeigt die Start-Seite einmal den Hinweis „Teilen → Zum Home-Bildschirm“.
Die Statusleiste übernimmt die Farbe des Designs. Kein Service Worker: Updates kommen ohne Zwischenspeicher sofort an.

## 3. Ports

| Dienst | Android | Linux | Erreichbar von |
|---|---|---|---|
| Web-GUI | 8080 | 8080 | PocketAP-Netze |
| Chat-Seite | – | 8081 | alle Netze; Konto anlegen nur aus den PocketAP-Netzen |
| SMB | 4445 | 445 | PocketAP-Netze |
| Proxy | 8282 | – | PocketAP-Netze |
| DNS/DHCP | – | 53, 67 (dnsmasq) | AP |
| rtl_tcp | 1234 | 1234 | PocketAP-Netze |
| Reticulum TCP | 4242 | 4242 | Android: AP-Adresse (ohne AP alle Netze); Linux: PocketAP-Netze (nftables) |
| Web-GUI HTTPS | – | 8443 | PocketAP-Netze |
| Gäste-WLAN | – | nur DHCP/DNS zu PocketAP | Gäste |
| Reticulum intern | 127.0.0.1, zufällig, mit Token | 37438/37439 (Shared Instance) | nur lokal |

## 4. Sicherheitsanforderungen

- Web-GUI: Anmeldung mit Cookie-Sitzung (`HttpOnly`, `SameSite=Strict`); jede ändernde Anfrage braucht den Header `X-PocketAP: 1` (kein CSRF per Formular).
- Rollen: `admin` (alles), `user` (Dateien und eigene Mesh-Chats) und `files` (nur Dateimanager). In der Android-App bekommt nur das eigene WebView eine Admin-Sitzung, über einen Server, der ausschliesslich auf 127.0.0.1 lauscht und nur Verbindungen von dort annimmt; Starten mit Berechtigungen, VPN, Update und Beenden laufen über eine JavaScript-Brücke der App. Abmelden macht die Sitzung auf dem Server ungültig; ein Passwortwechsel meldet auf Android alle Browser ab.
- Pfade werden kanonisch aufgelöst; Zugriffe ausserhalb der Freigabe ergeben 403.
- Downloads immer als Anhang (`Content-Disposition: attachment`, Linux zusätzlich `CSP: sandbox`): hochgeladenes HTML läuft nie im Ursprung des GUI.
- Content-Security-Policy `default-src 'self'` für das GUI; keine fremden Skripte.
- Linux: Einstellungen werden typ- und inhaltsgeprüft (keine Steuerzeichen, gültige Benutzer- und Freigabenamen, keine Systemordner als Freigabe), damit sie nicht in Konfigurationsdateien eingeschleust werden können. Dateien mit Geheimnissen: Modus 0600.
- VPN-Dateien werden bereinigt (keine Skripte), liegen mit Modus 0600 im Statusordner; Kill-Switch blockt Verkehr am VPN vorbei. HTTPS-Schlüssel entsteht auf dem Gerät (0600) und wird nie verteilt. Gäste erreichen nur DHCP/DNS von PocketAP.
- Updates nur über HTTPS mit geprüfter SHA-256-Summe. Mitgelieferte Wheels (RNS, LXMF) sind per Hash festgelegt.

## 5. Nicht-Ziele und Grenzen

- Android ohne Root: kein NAT, keine Rollen pro Anschluss, SMB nicht auf Port 445; Admin-Zugang nur in der App selbst, nicht aus dem WLAN.
- Kein Netzwerkscan von IPv6-Netzen.
- Reticulum auf Android ohne RNode.
- Die Linux-Version braucht Root; sie ist für dedizierte Geräte gedacht, nicht für Desktop-Rechner im Alltag.

## 6. Qualitätssicherung

| Bereich | Tests |
|---|---|
| Android | Unit-, Netz-, SMB- (mit smbclient), IPv6- und Web-Server-Tests; Beenden über die App-Brücke |
| Linux | Einheiten (Konfigurationen, Parser, Validierung, Assistent, Standorte, Geräte-Erkennung, USB-Strom), Web-API (Rollen, CSRF, Pfade, Nur lesen, Abmelden), Mesh-Integration mit zwei echten Reticulum-Knoten |
| Web-GUI | Automatischer Test im Chromium: jedes Menü und Untermenü am Handy und Desktop (JS-Fehler, Titel, nichts abgeschnitten, kein gequetschter Text, Screenshots), Netzwerk-Seite, Assistent, Einstellungen, Netzkarte, App-Modus |

Details und Hardware-Checkliste: [Tests](TESTS.md).
