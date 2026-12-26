# PocketAP – Menüs und Bildschirme

Die Android-App und die Linux-Version zeigen **dasselbe Web-GUI** (`webui/`): in der App in einem WebView
(lokaler Server nur auf 127.0.0.1, kein Login nötig), sonst im Browser unter `http://<PocketAP>:8080`.
Alle Bilder entstehen automatisch im Oberflächen-Test (`linux/tests/test_webui.py`, Demo-Daten) –
gezeigte Adressen und Passwörter sind Testdaten.

## Aufbau

Admins sehen vier Hauptmenüs, am Handy unten, ab 960 px Breite als Seitenleiste links. Oben rechts:
**Einstellungen** (Design, Version, Update, Passwort; in der App „App beenden“) und **Stoppen**.

```
PocketAP
├── Start      Status, Starten/Stoppen, Hinweise (neuer Anschluss, Assistent), WLAN beitreten (QR), Zugriff, RTL-SDR, Einstellungen
├── Netzwerk   Standort, Internet → PocketAP → Netze, „wofür?“ pro Anschluss, USB-Geräte, Strom-Warnung
│   └── Einrichtung   Standort-Assistent (5 Schritte)
├── Geräte     Netzkarte, Geräte-Erkennung, Gerätedetails, Liste aller Geräte
└── Mehr
    ├── Dateien     Freigabe: hochladen, Ordner, herunterladen, löschen
    ├── Sicherheit  Werbe-/Tracker-Blocking, Benutzer; in der App: DNS-Filter-VPN fürs Handy
    ├── Mesh        Reticulum-Knoten, Teilnehmer, LXMF-Chat (wenn eingeschaltet)
    └── Log         DNS-Anfragen und Ereignisse
```

Benutzerkonten sehen nur Dateien und Mesh, Freigabe-Benutzer nur Dateien – ohne „Mehr“.

## Start

| Handy | Desktop |
|---|---|
| ![](menus/web_overview_phone.png) | ![](menus/web_overview_desktop.png) |

| Element | Funktion |
|---|---|
| Status | Aktiv/Gestoppt/Fehler, Internet-Uplink, Starten/Stoppen, Fehlermeldung in Klartext (z. B. WLAN-Stick ohne Strom) |
| Neuer Anschluss | erscheint, wenn eine Netzwerkkarte ohne Rolle steckt: „Eigenes Subnetz“, „Internet“ oder „Ignorieren“ |
| Kacheln | Geräte im WLAN, aktive Anschlüsse, SMB-Sitzungen, Mesh – antippen öffnet das Menü |
| WLAN beitreten | Name, Passwort, IP zum Kopieren und QR-Code |

## Netzwerk

| Handy | Desktop | Anschluss gewählt |
|---|---|---|
| ![](menus/web_ports_phone.png) | ![](menus/web_ports_desktop.png) | ![](menus/web_ports_sheet_desktop.png) |

- **Standort**: gespeicherte Standorte; ein Standort mit „Automatisch wiedererkennen“ wird beim Start am Router (MAC) erkannt und lädt seine Rollen. „Assistent“ und „+ Neuer Standort“ öffnen die Einrichtung.
- **Suche**: beim Öffnen und Neuladen sucht PocketAP nach neuen Anschlüssen und Geräten (eigene Netze und die einmal unter „Geräte“ gewählten). „Neu suchen“ startet die Suche erneut.
- **Fluss**: links „Internet kommt von“ (WAN, WLAN-Client), Mitte PocketAP, rechts „Geräte hängen an“ (eigenes WLAN, eigene Netze, Nur Dienste), darunter „Nicht zugeordnet“. Jede Kachel: Zustand, Adresse, Anzahl Geräte.
- **„wofür?“** (Kachel antippen): kabelgebunden *Internet holen / Eigenes Netz / Aus / Automatisch*, WLAN *Eigenes WLAN / Mit WLAN verbinden / Aus / Automatisch*. Beim eigenen Netz die Adresse, beim WLAN-Client WLAN-Name, Passwort und Suche. „Technische Details“: Treiber, Bus, MAC, Geschwindigkeit, „Nur Dienste“.
- **Übernehmen** (Leiste unten) startet PocketAP mit den neuen Rollen neu; „Verwerfen“ nimmt alles zurück.
- **Notfall-WLAN** (Schalter bei den Access-Point-Einstellungen, Standard an): Ist das fremde WLAN 3 Minuten nicht erreichbar und läuft kein eigenes WLAN, öffnet der Stick das eigene WLAN; der Status oben erklärt es. Alle 15 Minuten neuer Versuch, wenn niemand verbunden ist.
- **USB**: Warnung „zu wenig Strom“, wenn der Kernel einen abgeschalteten USB-Anschluss oder ein unterversorgtes Gerät meldet; Liste der angeschlossenen USB-Geräte (steht ein Gerät dort, aber nicht oben, fehlt Treiber/Firmware).
- Android: das System legt die Rollen fest; die Seite zeigt Schnittstellen und USB-Geräte.

### Betriebsart WLAN → USB und Anmeldeseite

| Betriebsart | Hinweis bei WLAN mit Anmeldeseite (auf jeder Seite) |
|---|---|
| ![](menus/web_tether_phone.png) | ![](menus/web_login_phone.png) |

### Einrichtung (Standort-Assistent)

| Handy | Desktop |
|---|---|
| ![](menus/web_setup_phone.png) | ![](menus/web_setup_desktop.png) |

1. **Standort** – Name, automatisch am Router wiedererkennen.
2. **Eigenes WLAN** – welcher WLAN-Stick den Access Point macht, Name und Passwort.
3. **Internet** – Anschluss mit Internet (vorgewählt: der mit Standard-Route), WLAN-Client mit Suche, Weitergabe (NAT).
4. **Weitere Anschlüsse** – USB-Direkt zum PC (`usb0`, 192.168.7.2/24) als PC-Netz, weitere Netzwerkkarten als eigenes Subnetz (10.10.0.1/24, 10.11.0.1/24 …), Nur Dienste, Aus.
5. **Zusammenfassung** – „Speichern und starten“.

Beim allerersten Start ohne Einstellungen wendet PocketAP den Vorschlag sofort an und öffnet nach dem Login den Assistenten.

## Geräte

| Handy | Desktop |
|---|---|
| ![](menus/web_map_phone.png) | ![](menus/web_map_desktop.png) |

- **Netzkarte**: PocketAP in der Mitte, Netze als Knoten, Geräte daran, Router und Internet. Ziehen, zoomen, Zeigen hebt Nachbarn hervor; Namen erscheinen nur, wo Platz ist.
- **Geräte-Erkennung** (Linux): ARP-Scan, Namen über mDNS, NetBIOS, UPnP und DNS, Hersteller aus der MAC, offene Ports. Netze wählbar; fremde Netze (Uplink) nur nach Wahl.
- **Gerät antippen**: Details, Ports prüfen, Wake-on-LAN, Web-Oberfläche öffnen.
- **Alle Geräte**: Liste mit Suche (Name, IP, MAC, Hersteller).

## Mehr

| Mehr | Dateien | Log |
|---|---|---|
| ![](menus/web_more_phone.png) | ![](menus/web_files_phone.png) | ![](menus/web_log_phone.png) |

| Sicherheit | Sicherheit in der App | Einstellungen |
|---|---|---|
| ![](menus/web_security_phone.png) | ![](menus/web_security_android_phone.png) | ![](menus/web_settings_phone.png) |

| Speedtest | Hardware |
|---|---|
| ![](menus/web_speed_phone.png) | ![](menus/web_hw_phone.png) |

- **Speedtest:** „Dieses Gerät ↔ PocketAP“ misst im Browser Antwortzeit, Download und Upload über WLAN/Kabel (je 7 s, 2 Verbindungen). „Internet von PocketAP“ misst den Internet-Anschluss des Geräts selbst. Mit beiden Werten sagt die Seite, ob WLAN oder Internet bremst.
- **Hardware:** Modell, System, Laufzeit, Last; Prozessor-Auslastung, Takt, Temperaturen; Arbeitsspeicher und Speicherplatz; je WLAN-Stick Kanal, Breite, Sendeleistung, Treiber und verbundene Geräte (Signal, Bitrate); Anschlüsse mit aktuellem Verkehr; Warnungen bei USB-Strommangel, Hitze oder Unterspannung (Raspberry Pi). Aktualisiert alle 5 s; die Auslastung ist der Durchschnitt seit der letzten Messung. Der BeagleBone hat keinen auslesbaren Temperatursensor im Prozessor.

| Unterwegs | Regeln | System |
|---|---|---|
| ![](menus/web_travel_phone.png) | ![](menus/web_rules_phone.png) | ![](menus/web_system_phone.png) |

- **Unterwegs:** Netzwerk-Sicherheit mit Risiko-Stufe 1–4 und Empfehlungen (VPN, Kill-Switch, DNS, Sperre, Tor) – siehe ![](menus/web_netcheck_phone.png); Internet-Zustand mit Login-Banner, Uplink-Vorrang, Uhrzeit/Zeitzone, bekannte WLANs (Reihenfolge, löschen, hinzufügen), VPN (Datei hochladen, Kill-Switch), Fernzugriff.
- **Regeln:** Gäste-WLAN und Isolation, Geräte sperren (Zeitfenster, Tageslimit), Datenverbrauch, DNS, Port-Weiterleitung und UPnP, QoS und Tor.
- **System:** HTTPS, Sicherung/Wiederherstellung/Werkseinstellung, LEDs und Taster, Benachrichtigungen, Zusatzprogramme, Sprache.

Untermenüs haben oben links einen Zurück-Pfeil zu „Mehr“.

## Chat-Seite (Port 8081)

| Handy: Liste | Handy: Unterhaltung | Desktop |
|---|---|---|
| ![](menus/web_chat_list_phone.png) | ![](menus/web_chat_phone.png) | ![](menus/web_chat_desktop.png) |

Eigene Seite nur für den Reticulum-Chat, z. B. `http://192.168.49.1:8081` – der Link steht auf „Start“ unter „Zugriff“.
Anmelden oder „Neues Konto“ (nur Chat). Links: eigene Adresse (kopieren), „Sichtbar machen“ (Announce), Unterhaltungen
mit Ungelesen-Zähler, „In der Nähe gehört“ (andere Knoten, „hier“ = auf diesem PocketAP). Rechts bzw. am Handy als eigene
Ansicht: Nachrichten mit Status (wird gesendet, zugestellt, nicht zugestellt), Enter sendet, Shift+Enter neue Zeile.
