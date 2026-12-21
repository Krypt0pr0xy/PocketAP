# PocketAP – Menüs und Bildschirme

Alle Bilder entstehen automatisch: App-Bilder in den UI-Tests (`UiTest`, Roborazzi), Web-Bilder im Demo-Modus
(`pocketapd --demo`). Gezeigte Adressen und Passwörter sind Testdaten.

## Android-App

Aufbau: obere Leiste mit **Einstellungen** (Zahnrad: Design, Version, Updates) und **Beenden** (rot),
unten sechs Tabs.

```
PocketAP
├── Übersicht   Start/Stopp, WLAN beitreten (QR), Zugriff pro Schnittstelle, RTL-SDR, AP- und Dienst-Einstellungen
├── Dateien     Freigabeordner: importieren, öffnen, teilen, exportieren, löschen
├── Sicherheit  Werbe-/Tracker-Blocking, eigene Sperrliste, DNS-Filter-VPN fürs Handy, Upstream-SOCKS5
├── Geräte      Schnittstellen & USB, verbundene Geräte, Netzwerkscan, Traffic pro Gerät
├── Mesh        Reticulum-Knoten, Schnittstellen, Unterhaltungen, gehörte Teilnehmer, Chat, Einstellungen
└── Log         Verbindungen (Proxy) und Ereignisse
```

### Übersicht

| Gestoppt | Laufend | Fehler | Einstellungen |
|---|---|---|---|
| ![](menus/app_01_overview_stopped.png) | ![](menus/app_03_overview_running.png) | ![](menus/app_04_overview_error.png) | ![](menus/app_02_overview_settings.png) |

| Element | Funktion |
|---|---|
| Status, Start/Stopp | Startet den Vordergrund-Dienst mit AP und allen Servern; Uplink-Anzeige (WLAN, Mobilfunk, Ethernet) |
| WLAN beitreten | Name, Passwort, IP und IPv6 zum Kopieren, QR-Code, Anzahl verbundener Geräte |
| Zugriff über … | Pro Schnittstelle (AP, USB-Tethering, Ethernet): Browser-, SMB- und Proxy-Adressen, IPv6 |
| RTL-SDR-Server | Freigabe ein/aus, Stick-Status, verbundener Client, Datenrate, Port |
| Access-Point-Einstellungen | Modus (Wi-Fi Direct, Local-Only, Ohne AP), Name, Passwort, 5 GHz |
| Dienste | SMB, Web, Proxy, USB/Ethernet anbieten, Nur lesen, Benutzer/Passwort, Gastzugang, Web-Login, Ports |

### Dateien, Sicherheit, Geräte, Mesh, Log

| Dateien | Sicherheit | Geräte |
|---|---|---|
| ![](menus/app_05_files.png) | ![](menus/app_06_security.png) | ![](menus/app_07_devices.png) |

| Mesh | Log: Verbindungen | Log: Ereignisse |
|---|---|---|
| ![](menus/app_09_mesh.png) | ![](menus/app_08_log_connections.png) | ![](menus/app_09_log_events.png) |

| Tab | Elemente |
|---|---|
| Dateien | Importieren (Android-Dateiauswahl), Liste mit Grösse/Datum; pro Datei Öffnen, Teilen, In Downloads speichern, Löschen (mit Rückfrage) |
| Sicherheit | Domain-Blocking, eingebaute Liste, eigene Sperrliste, DNS-Filter-VPN für das Handy, Upstream-SOCKS5 (z. B. Tor) |
| Geräte | Schnittstellen mit Adressen, USB-Geräte (OTG), Link zu den USB-Tethering-Einstellungen, verbundene Geräte, Netzwerkscan mit Ports, Traffic pro Gerät |
| Mesh | Reticulum aktiv, LXMF-Adresse, Neue Nachricht, Announce senden, Schnittstellen mit Datenmenge, Unterhaltungen (ungelesen), gehörte Teilnehmer, Chat mit Zustellstatus, Einstellungen (Transport, AutoInterface, Propagation, Testnetz, Anzeigename, andere Knoten, TCP-Port) |
| Log | Umschalter Verbindungen/Ereignisse; Verbindungen mit Gerät, Ziel, Bytes, blockiert |

### Einstellungen-Dialog (Zahnrad)
Design (5 Stile × System/Hell/Dunkel), Version, „Nach Updates suchen“, Update installieren.

### Grosse Bildschirme (Tablet, ChromeOS/DeX/Desktop-Fenster)
Ab 840 dp Breite steht die Navigation als Leiste links, die Übersicht hat zwei Spalten, die übrigen Tabs sind
zentriert mit lesbarer Breite. Auf sehr schmalen Handys (< 360 dp) zeigt die untere Leiste nur beim gewählten Tab
einen (kurzen) Text.

| Desktop-Fenster | Tablet |
|---|---|
| ![](menus/app_desktop.png) | ![](menus/app_tablet.png) |

## Web-GUI (Linux und Android)

Gleiche Oberfläche in beiden Versionen (`webui/`), auch auf Android mit allen Admin-Tabs. Admin sieht alle Tabs,
Benutzerkonten sehen Dateien und Mesh (eigene Adresse, eigene Chats), der Freigabe-Benutzer nur Dateien.
Zeilen für Einstellungen, die eine Plattform nicht hat, fehlen (z. B. NAT auf Android, Proxy auf Linux).

```
Web-GUI
├── Anmelden     Benutzer + Passwort („admin“, Benutzerkonto oder Freigabe-Benutzer)
├── Übersicht    Status, Start/Stopp, WLAN beitreten (QR), Zugriff, RTL-SDR, AP-Einstellungen, Dienste   (Admin)
├── Dateien      Hochladen (auch Drag & Drop), Neuer Ordner, Navigation, Download, Löschen
├── Sicherheit   Blocking, eigene Sperrliste, Benutzer (anlegen, Passwort, löschen)                   (Admin)
├── Geräte       Netzwerk-Anschlüsse (Rollen, Linux), Schnittstellen & USB, verbundene Geräte,
│                Netzwerkscan, DNS-Anfragen pro Gerät                                                 (Admin)
├── Mesh         Reticulum-Knoten bzw. eigene Adresse, Chat, RNode-LoRa (Linux), Einstellungen         (Admin, Benutzer)
├── Log          DNS-Anfragen, Ereignisse                                                              (Admin)
└── Zahnrad      Design, Version, Updates (Linux), Admin- bzw. eigenes Passwort ändern, Abmelden
```

| Anmelden | Übersicht | Dateien | Mesh |
|---|---|---|---|
| ![](menus/web_login.png) | ![](menus/web_overview.png) | ![](menus/web_files.png) | ![](menus/web_mesh.png) |

| Chat | Sicherheit | Log | Einstellungen |
|---|---|---|---|
| ![](menus/web_chat.png) | ![](menus/web_security.png) | ![](menus/web_log.png) | ![](menus/web_settings.png) |

| Benutzer | Netzwerk-Anschlüsse | Benutzer-Ansicht (Mesh) |
|---|---|---|
| ![](menus/web_users.png) | ![](menus/web_roles.png) | ![](menus/web_user_mesh.png) |

Ab 1100 px Breite: Navigation links, Karten in so vielen Spalten wie Platz ist (Dateien und Log einspaltig breit).

![](menus/web_desktop.png)

Tastatur: `Esc` schliesst Dialoge, `Ctrl+Enter` sendet im Chat, Eingabefelder übernehmen Werte mit `Enter`.
