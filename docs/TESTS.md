# PocketAP – Testplan

Drei Ebenen: **Unit-Tests** (Logik ohne Hardware), **Oberflächen-Test** (jedes Menü im echten Browser,
Handy und Desktop, mit Screenshots) und **Hardware-Checkliste** (BeagleBone/Raspberry Pi, Android-Handy).
Vor jeder Veröffentlichung laufen die beiden automatischen Ebenen; die Checkliste bei Änderungen an
Netzwerk, Treibern oder der App-Hülle.

## 1. Automatisch

```bash
cd linux && python3 -m unittest discover -s tests -t .     # Linux: Units, Web-API, Web-GUI (Chromium), Mesh
./gradlew testDebugUnitTest                                # Android: Logik, SMB, IPv6, Web-Server, UI
```

### 1.1 Linux-Unit-Tests (`linux/tests/test_units.py`)

| Bereich | Was geprüft wird |
|---|---|
| Einstellungen | Standardwerte, Typ- und Inhaltsprüfung, Rollen (`ap`, `wan`, `sta`, `lan`, `services`, `off`), Standorte (max. 20, eindeutige Namen, MAC-Format) |
| Access Point | hostapd- und dnsmasq-Konfiguration, NAT-Regeln (nftables), IPv6-ULA, WLAN-Client (wpa_supplicant-Konfiguration) |
| Assistent | Vorschlag: erstes WLAN = AP, Anschluss mit Internet = WAN, `usb0` = PC-Netz 192.168.7.2/24, weitere Karten = 10.x-Subnetze; ohne Standard-Route; erster Start wendet den Vorschlag an; Standort am Router erkannt |
| Geräte-Erkennung | Parser für ARP, NetBIOS, mDNS, SSDP, `iw station dump`; Hersteller aus der OUI-Liste; die automatische Suche scannt den Uplink nur, wenn er einmal gewählt wurde |
| USB-Strom | `VBUS_ERROR` → „Anschluss abgeschaltet“, `mac power on failed`/`-71` → „zu wenig Strom“, nach Neu-Einstecken keine Warnung mehr |
| Standort behält Änderungen | Rollen von der Netzwerk-Seite landen im aktiven Standort und bleiben nach dem Neustart (Router erkannt) |
| Umbenannter WLAN-Stick | Stick meldet sich neu als `wlan12` statt `wlan0` → Rolle „Eigenes WLAN“ wandert mit (Start und laufend), Standort aktualisiert; kein Wechsel, wenn der alte Name da ist, kein freier Stick oder nur ein WLAN-Client-Stick; Status nennt den fehlenden Stick |
| Notfall-WLAN | Fremdes WLAN 3 min weg → Stick öffnet das eigene WLAN, Rollen bleiben gespeichert; mit verbundenem Gerät kein Rückwechsel, sonst nach 15 min neuer Versuch; verbunden / ausgeschaltet / eigenes WLAN läuft → nichts; neue Rollen beenden es; eigenes WLAN scheitert → LAN und USB laufen weiter |
| Automatisches Update | Erste Suche 10 min nach dem Start, dann alle 6 h; tagsüber gefunden → nachts um 3 Uhr installiert, nicht doppelt; ausgeschaltet → nichts; Suche ohne Internet nur geloggt; Stunde 0–23 geprüft |
| Schnelle Weiterleitung | Flowtable mit allen PocketAP- und Uplink-Anschlüssen, Regel vor dem Accept; nicht ohne NAT oder ohne Uplink; Syntax mit `nft -c` geprüft |
| CPU-Auslastung | Durchschnitt zwischen zwei Abfragen (12,5 %, 100 %) statt kurzer Stichprobe während der Anfrage |
| Breite Kanäle | `iw phy`-Fähigkeiten → 2,4 GHz mit HT40 (hostapd fällt bei Nachbar-WLANs selbst auf 20 MHz zurück), 5 GHz mit 80 MHz (VHT); 20 MHz bei unbekanntem Chip oder WLAN-Uplink; abgelehnter breiter Kanal → neuer Versuch mit 20 MHz |
| Stick-Reset im Betrieb | Stick verschwindet unter Last (USB-Reset), hostapd läuft weiter → AP wird auf dem neuen Namen neu gestartet |
| Hardware | Werte aus nachgebautem `/proc` und `/sys` eines BeagleBone (Modell, CPU, Takt, Temperatur, Speicher, Strom, Anschlüsse); `iw`-Ausgaben (Kanal, Breite, Signal, Bitrate); Internet-Speedtest mit Testserver-Attrappe |
| SMB, RTL, Mesh, Sperrliste | Konfigurationen und Parser |

`SwitchTest`: Umschalten ohne Neustart (Stick aus/an, LAN aus, WLAN-Name, eigenes ↔ fremdes WLAN, Repeater, Rückfall auf
Neustart, Aufräumen); unveränderte Anschlüsse, Samba und hostapd bleiben unberührt. `WifiScanTest`: Suche auf dem Stick mit
eigenem WLAN und auf einem ausgeschalteten Stick.

`UsbGadgetTest` (usb0 behält 192.168.7.2), `GentleStickTest` (Suchabstände, kein unnötiges Aus/Ein, ein Programm pro Stick),
`UsbProblemTest` (Stromeinbruch und stummer Stick getrennt), `WrongPasswordTest` (WLAN-Passwort falsch).

### 1.2 Web-API (`linux/tests/test_web.py`)
Rollen (admin, user, files), CSRF-Header, Pfade ausserhalb der Freigabe, „Nur lesen“, Abmelden, Benutzerverwaltung.
Chat-Port: liefert nur die Chat-Seite und die Chat-API (Status, Dateien → 404), Freigabe-Benutzer abgewiesen, Konto anlegen
(Name vergeben, ungültig, zu kurzes Passwort, abschaltbar), Chat-Konto im Haupt-GUI abgewiesen und ohne Samba, Konto anlegen
nur aus den PocketAP-Netzen (IPv4, IPv6-ULA, nicht der Uplink).
Speedtest und Hardware nur für Admin, Datenmengen stimmen, Fehler ohne Internet in Klartext; ein nicht gelesener Anfrage-Inhalt verdirbt nicht die nächste Anfrage auf derselben Verbindung.

Web-API zusätzlich: `test_home_screen_app` – Manifest, Icons (Grössen, iOS-Icon ohne Transparenz) und Meta-Tags ohne Anmeldung, eigenes Manifest auf dem Chat-Port.

### 1.3 Oberflächen-Test (`linux/tests/test_webui.py`)

Startet `pocketapd` mit Demo-Daten und Chromium (headless). Jede Prüfung läuft am **Desktop (1440×900)** und am **Handy (412×900)**.

| Test | Ablauf und Erwartung |
|---|---|
| `test_all_menus` | Genau 4 Hauptmenüs. Start, Netzwerk, Geräte, Mehr, dann über „Mehr“ Dateien, Sicherheit, Log (mit Zurück-Pfeil). |
| `test_network_page` | Fluss mit „Internet kommt von“, `usb0 · PC-Netz`, `wlan0 · Eigenes WLAN`; Kachel antippen → „wofür?“; Rolle ändern → Speicherleiste und Netz-Feld; Verwerfen. |
| `test_assistant_keeps_theme` | Netzwerk → Assistent: 5 Schritte, Hintergrund und Design unverändert (Fehler aus 0.6.2). |
| `test_settings_dialog` | Dialog öffnet; Design-Wechsel wird gespeichert; Schliessen. |
| `test_map` | Netzkarte zeigt Knoten. |
| `test_role_problems_and_apply` | WLAN-Client ohne Name → Problem in der Leiste, Übernehmen gesperrt, Kachel rot; gültige Änderung → Leiste weg, bleibt nach Neuladen. |
| `test_roles_lan_checks` | Eigenes Netz: falsches Format, /8, öffentliches Netz, Überschneidung mit WLAN oder `usb0` → Klartext, gesperrt; gültiges Netz wird übernommen. |
| `test_roles_wifi_client` | WLAN-Client (Handy): Passwort zu kurz → Hinweis (nicht gequetscht), vollständig → übernommen. |
| `test_roles_move_ap` | Eigenes WLAN auf anderen Stick: alter wird frei, kein Konflikt. |
| `test_roles_unplugged_port` | Gespeicherter, nicht eingesteckter Anschluss wird als „nicht eingesteckt“ gezeigt und lässt sich entfernen. |
| `test_search_and_usb_warning` | USB-Stromwarnung erscheint; „Neu suchen“ ohne Fehler. |
| `test_more_back_button` | Zurück-Pfeil auf Seiten hinter „Mehr“. |
| `test_wizard_save_once` | Erster Start: Assistent öffnet einmal, Speichern → `setupDone`, öffnet danach nicht wieder. |
| `test_speedtest` | Speedtest im Browser: Messwerte für Download, Upload, Antwortzeit; Internet-Test zeigt Ergebnis (Handy und Desktop). |
| `test_hardware_page` | Hardware-Seite mit Gerät, Prozessor, Speicher, Anschlüssen; zweite Messung zeigt Verkehr in Mbit/s. |
| `test_details_stay_open` | Aufgeklappte „Angeschlossene USB-Geräte“ und „Technische Details“ bleiben nach der Aktualisierung (2,5 s) offen, zugeklappte zu (Fehler aus 0.7.0). |
| `test_network_security` | Unterwegs: Risiko-Stufe, Prüfungen, „Was du brauchst“ (VPN, Tor …), erneut prüfen, Sperre per Knopf; Stufe 4 → Warnung auf Start mit Sprung zu Unterwegs. |
| `test_iphone_home_screen_hint` | iPhone-Safari: Hinweis „Zum Home-Bildschirm“ auf Start, nach „Ok“ weg (auch nach Neuladen); Statusleisten-Farbe = Design. |
| `test_wifi_scan_on_the_own_wlan_stick` | WLAN-Suche auf dem Stick mit eigenem WLAN: Rückfrage bei verbundenen Geräten, danach Liste. |
| `test_show_password` | Auge im Passwortfeld: anzeigen/verbergen, Text und Fokus bleiben, bleibt nach der Aktualisierung offen, gross genug zum Tippen. |
| `test_dialog_fits_the_screen` | Einstellungsfenster in der App: nicht zusammengefallen (Fehler bis 0.8.3), auch auf niedrigen Bildschirmen ganz erreichbar. |
| `test_travel_page` | Unterwegs: bekannte WLANs hinzufügen (zu kurzes Passwort abgewiesen), nach oben schieben, löschen; Login-Seite des Hotels → Banner mit Link auf Unterwegs und Start. |
| `test_rules_page` | Regeln: Gerät sperren (landet in der Firewall), Zeitfenster mit Ende 07:00, Tageslimit, Regel löschen; Port-Weiterleitung anlegen, öffentliche Ziel-IP abgewiesen, löschen. |
| `test_system_page_and_english` | System: Sicherungs-Link; Sprache English → Menüs und Netzwerk-Seite englisch; zurück auf Deutsch. |
| `test_mac_clone` | Netzwerk → `eth0` → MAC „eigene“: leer gesperrt, Gerät aus dem WLAN antippen → übernommen, gespeichert als `{"role":"wan","mac":…}`. |
| `test_android_app_mode` | Mit der App-Brücke (`window.PocketAndroid`): DNS-Filter-Schalter ruft die App, kein „Abmelden“, „App beenden“ ruft die App. |

Auf **jeder** Seite gilt:
- kein JavaScript-Fehler,
- richtiger Titel, Inhalt vorhanden, kein „Lade …“,
- nichts seitlich abgeschnitten (keine horizontale Scrollleiste),
- kein **gequetschter Text** (Text mit mehr als 25 Zeichen in einer Spalte unter 120 px über mehr als 3 Zeilen – z. B. neben Knöpfen),
- Screenshot `web_<menü>_<desktop|phone>.png`.

Screenshots in die Dokumentation übernehmen:

```bash
cd linux && PA_SHOTS=../docs/menus python3 -m unittest tests.test_webui
python3 ../scripts/make-web-docs.py      # docs/screens.png, docs/webui.png
```

Die Bilder werden bei jeder Änderung am Web-GUI angesehen (Review), bevor sie eingecheckt werden.

### 1.3b Travel-Router (`linux/tests/test_travel.py`, 42 Tests)

Internet-/Login-Check (204, Weiterleitung, falsche Seite, kein Netz, Uhrzeit aus `Date`), bekannte WLANs (Reihenfolge,
Wechsel nach 60 s bzw. 3 min, MAC pro WLAN fest), MAC-Validierung, Firewall-Varianten mit echtem `nft -c` (Kill-Switch,
Gäste, Sperren, Weiterleitung, Tor, DNS-Zwang, Zähler, UPnP-Tabelle), hostapd mit WPA3/verstecktem WLAN/Gäste-BSS,
VPN-Dateien bereinigt (PostUp, `up`, `script-security` entfernt; 0600), DoT/eigene DNS, Geräte-Regeln und Verbrauch,
Tor/UPnP/QoS-Befehle, Routen-Metriken, LEDs und Taster, ntfy, Sicherung/Wiederherstellung/Reset (Admin-Passwort bleibt),
alle neuen API-Endpunkte inkl. echtem HTTPS mit `openssl`.

### 1.3c Netzwerk-Sicherheit (`linux/tests/test_netcheck.py`, 19 Tests)

WLAN-Sicherheit aus `iw`-Ausgabe (offen/WEP/WPA2/WPA3/Enterprise/TKIP), Fake-Hotspot, DNS-Pakete und echter UDP-Resolver
gegen einen lügenden DNS-Server, HTTPS-Abfangen mit echtem selbst signiertem Zertifikat, falsche Uhr, Risiko-Stufen 1–4
mit Empfehlungen, ARP-Spoofing (Router-MAC wechselt → Alarm einmal, ntfy), doppelte Router-MAC, mehrere IPv6-Router,
DoT schützt trotz lügendem DNS, Login-Seite, Kabel, Sperre (auto/on/off, Standort) bis in die Firewall (mit `nft -c`), API.

### 1.3d Update-Datei (`tests/test_update.py`) und Kommandozeile (`tests/test_cli.py`)

Update: Signatur (fremd, fehlend, jedes veränderte Byte, angehängte und eingeschobene Teile), echtes `dpkg-deb`, nur Admin, vertauschte
Datei, ältere Version, kein privater Schlüssel im Repository. Kommandozeile: das echte Programm gegen einen simulierten Dienst über den
Socket, jede Seite des Web-GUI, Exit-Codes, unsichtbare Eingabe an einem echten Terminal (pty), keine Passwörter in Ausgabe und Log,
`logs -f`, Zugriff nur für root, Betrieb bei belegtem Web-Port. Ein Test meldet neue API-Funktionen, die dem Befehl fehlen.

### 1.3e WLAN → USB (`tests/test_tether.py`, `tests/test_tether_real.py`)

Rollen, Vorrang, Strom sparen, Stick unter jedem Namen, alle Zustände, hängender Stick, Gateway-Freigabe, Anmeldung; mit echtem dnsmasq,
nft und DHCP-Client in getrennten Netzen: DHCP-Optionen, IPv6-Router, Erreichbarkeit von 192.168.7.2 bei Absturz und Neustart. Der
Gesamttest baut PC, Board und fremdes WLAN mit Anmeldeseite nach (nur der Funk ist ersetzt) und verändert den Testrechner nicht.

`tests/test_phone.py`: Android an allen drei Treibern und unter jedem Namen, Netzwerkkarten sind keine Handys, iPhone-Kopplung mit den
echten Meldungen von `idevicepair`, Reihenfolge und Wechsel der Quellen. Der Gesamttest prüft Laptop und Gerät an `eth0` gleichzeitig,
Tethering aus und ein und den Wechsel auf das WLAN mit echter Weiterleitung.

### 1.3a Mesh mit echtem Reticulum (`linux/tests/test_mesh.py`)

Braucht `rns` und `lxmf` (Build-Server: dieselben Wheels wie im Paket, `pip install --no-deps linux/build/cache/*.whl`).
Startet zwei `pocketapd` (Alpha, Beta), Beta verbindet sich per TCP mit Alpha.

| Test | Ablauf und Erwartung |
|---|---|
| `test_lxmf_between_two_nodes` | Announce mit Namen, Nachricht Knoten → Knoten „zugestellt“, Benutzerkonto mit eigener Adresse und eigenen Chats. |
| `test_chat_page_between_two_nodes` | Konten auf den Chat-Seiten beider Knoten; Max ↔ Erika hin und zurück; Moritz auf demselben PocketAP erscheint mit „hier“ und bekommt Nachrichten; jeder sieht nur die eigenen Chats; Chat-Port liefert nur den Chat; Chat-Konto im Haupt-GUI abgewiesen. |
| `test_chat_page_in_browser` | Chromium, Handy und Desktop: „Neues Konto“, eigene Adresse erscheint, Erika unter „In der Nähe gehört“, Nachricht senden → „zugestellt“, Antwort erscheint, nichts abgeschnitten, Abmelden. Screenshots `web_chat_*`. |

### 1.4 Android (`app/src/test`)
Logik (Einstellungen, Benutzer, QR-Code, Beenden über die App-Brücke stoppt Dienst und VPN), SMB-Server mit `smbclient`,
IPv6, Web-Server (Sitzungen, Rollen, Pfade), Proxy, rtl_tcp, Sperrliste.

## 2. Hardware-Checkliste

### 2.1 Linux (BeagleBone Black / Raspberry Pi)

| # | Schritt | Erwartung |
|---|---|---|
| 1 | Paket installieren (`apt install ./PocketAP.deb`) | Dienst `pocketapd` aktiv, Web-GUI auf Port 8080 |
| 2 | Erster Start ohne Einstellungen | Log „Erster Start: …“, nach Login öffnet der Assistent |
| 3 | LAN-Kabel mit Internet an `eth0` | Assistent schlägt `eth0` als Internet vor („hat Internet“) |
| 4 | PC per Micro-USB | PC bekommt 192.168.7.x und Internet; Netzwerk-Seite zeigt `usb0 · PC-Netz` mit Gerät |
| 5 | WLAN-Stick (über Hub **mit Netzteil**) | `wlan0 · Eigenes WLAN`, Handy kann beitreten (QR), hat Internet |
| 6 | Zweite USB-Netzwerkkarte | Hinweis „Neuer Anschluss“, „Eigenes Subnetz“ → 10.10.0.1/24, Laptop daran bekommt Adresse und Internet |
| 7 | WLAN-Stick abziehen | Internet-Weitergabe, LAN und USB laufen weiter; Fehlermeldung in Klartext; neuer Versuch nach 2 min |
| 8 | Zu viele Geräte am Hub ohne Netzteil | Warnung „USB: zu wenig Strom“ auf der Netzwerk-Seite |
| 9 | Standort speichern, an anderem Router starten, zurück | Fremder Router: Vorschlag; eigener Router: Standort wird geladen |
| 10 | Netzwerk-Seite öffnen | Suche startet, Geräteanzahl pro Anschluss, Netzkarte gefüllt |
| 10a | Update über Einstellungen → „Nach Updates suchen“ → installieren | Dienst startet mit neuer Version neu (getestet 0.6.9 → 0.6.10 auf dem BeagleBone) |
| 11 | Stoppen | NAT, Firewall, Adressen und networkd-Einstellungen zurückgesetzt |
| 12 | Hotel-WLAN mit Login als Uplink | Banner „verlangt eine Anmeldung“, Login-Seite öffnet, danach „online“ für alle Geräte |
| 13 | Zwei bekannte WLANs, das erste ausschalten | nach etwa 1 min verbunden mit dem zweiten |
| 14 | WireGuard-Datei hochladen, VPN an, Kill-Switch | Geräte surfen mit VPN-IP; VPN-Server weg → kein Internet |
| 15 | Gäste-WLAN | Gast hat Internet, erreicht 192.168.49.1:8080 nicht |
| 16 | Gerät sperren / Zeitfenster | Gerät bleibt im WLAN, hat aber kein Internet |
| 17 | HTTPS-Port 8443 | Browser zeigt den Fingerabdruck wie im GUI |
| 18 | LEDs / Taster | USR1–3 zeigen Internet, WLAN, VPN; kurzer Druck öffnet das Notfall-WLAN |
| 18a | Offenes WLAN als Uplink, Unterwegs → Netzwerk-Sicherheit | Stufe 3–4, VPN „nötig“, Web-GUI aus dem fremden Netz gesperrt |
| 18b | WLAN → USB: Kaltstart mit gestecktem Stick | Laptop hat ohne Eingriff Internet (bei Anmeldeseite nach der Bestätigung) |
| 18c | Stick im Betrieb ab- und anstecken | kommt von selbst zurück |
| 18d | Kein WLAN in Reichweite | Internet des Laptops über andere Wege bleibt ungestört |
| 18e | 60 Minuten unter Last | kein Eingriff nötig |
| 18f | Android mit USB-Tethering | Laptop (usb0) und Gerät an eth0 haben gleichzeitig Internet; aus/ein und ab/an: kommt von selbst zurück |
| 18g | iPhone mit Hotspot | nach einmaligem „Vertrauen“ wie 18f, auch nach Neustart ohne erneute Frage |
| 18h | Je 60 Minuten mit Android und iPhone, Strom vom Laptop | kein Neustart, kein Stromeinbruch |
| 19 | Sicherung herunterladen, Werkseinstellung, Sicherung einspielen | alles wieder wie vorher |

Bekannt: Der USB-Port des BeagleBone liefert wenig Strom. WLAN-Sticks (z. B. RTL8812BU) und mehrere Adapter
brauchen einen USB-Hub mit eigenem Netzteil; sonst schaltet der Port ab (`VBUS_ERROR`) und die Geräte erscheinen nicht.

### 2.2 Android

| # | Schritt | Erwartung |
|---|---|---|
| 1 | App öffnen | Web-GUI wie im Browser, ohne Login; obere und untere Leiste nicht abgeschnitten (Gestenleiste, Notch) |
| 2 | Starten | Berechtigungen werden abgefragt, Access Point läuft |
| 3 | Sicherheit → DNS-Filter-VPN | VPN-Abfrage, danach aktiv |
| 4 | Dateien hochladen / herunterladen | Dateiauswahl öffnet; Download landet in „Downloads“ |
| 5 | Drehen, Hell/Dunkel | Seite bleibt, kein Neuladen |
| 6 | Einstellungen → App beenden | AP, Server und VPN aus, App geschlossen |
| 7 | Update | „Nach Updates suchen“ zeigt den Update-Dialog, wenn eine neuere Version da ist |
