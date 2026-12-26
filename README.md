<p align="center">
  <img src="docs/icon.png" width="96" alt="PocketAP-Icon">
</p>

<h1 align="center">PocketAP</h1>

<p align="center">
  <b>Dein Homelab für unterwegs: eigenes WLAN, Dateiserver, Internet teilen, Werbeblocker und RTL-SDR-Server.</b><br>
  Ohne Root, ohne Konto, ohne Cloud. Beim Schliessen der App bleibt keine Android-Einstellung verändert.
</p>

<p align="center">
  <a href="https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.apk"><img src="https://img.shields.io/badge/Download-APK-2EA66F?style=for-the-badge&logo=android&logoColor=white" alt="APK herunterladen"></a>
  <a href="https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.deb"><img src="https://img.shields.io/badge/Download-.deb%20(Pi%20%2F%20BeagleBone)-C51A4A?style=for-the-badge&logo=raspberrypi&logoColor=white" alt="Linux-Paket herunterladen"></a>
  <a href="https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.pkg.tar.zst"><img src="https://img.shields.io/badge/Download-Arch%20Linux-1793D1?style=for-the-badge&logo=archlinux&logoColor=white" alt="Arch-Paket herunterladen"></a>
  <img src="https://img.shields.io/badge/Android-10%2B-3DDC84?style=for-the-badge&logo=android&logoColor=white" alt="Android 10+">
  <img src="https://img.shields.io/badge/Kotlin-Jetpack%20Compose-7F52FF?style=for-the-badge&logo=kotlin&logoColor=white" alt="Kotlin">
  <img src="https://img.shields.io/badge/IPv4%20%2B%20IPv6-✓-2EC4B6?style=for-the-badge" alt="IPv4 und IPv6">
</p>

<p align="center">
  <img src="docs/screens.png" alt="Start mit WLAN-QR-Code, Netzwerk, Netzkarte der Geräte, Standort-Assistent, Sicherheit">
</p>

## Funktionen

| | |
|---|---|
| 📶 **Eigener Access Point** | Wi-Fi-Direct-Gruppe mit eigenem Namen und Passwort, QR-Code zum Beitreten. Läuft parallel zum Hotel-WLAN und komplett offline. Alternativ Local-Only-Hotspot |
| 🔌 **USB & Ethernet** | Dienste auch über USB-Tethering (PC am Kabel) und USB-Netzwerkkarten. Nie auf dem Hotel-WLAN oder Mobilfunk |
| 📁 **Dateien teilen** | SMB-2/3-Server (Port 4445, NTLMv2 + Signierung) und Web-Dateiserver (Port 8080, für jeden Browser, auch iPhone). Import und Export in der App |
| 🌍 **Internet teilen** | HTTP/HTTPS-Proxy (Port 8282) mit PAC-Datei: Laptop und Tablet surfen über das WLAN oder den Mobilfunk des Handys |
| 🛡️ **Werbe- & Tracker-Blocker** | Domain-Blocking für alle Geräte am Proxy und per DNS-Filter-VPN für das Handy selbst. Eigene Sperrliste im hosts-Format |
| 📻 **RTL-SDR-Server** | RTL-SDR-Stick per USB-OTG anstecken: die App macht daraus einen rtl_tcp-Server (Port 1234). Andere Handys oder PCs empfangen über SDR++, SDR#, GQRX oder rtl_tcp-Apps |
| 🌐 **IPv4 und IPv6** | Alle Server lauschen auch auf IPv6, der Proxy versteht IPv6-Ziele, der DNS-Filter arbeitet über beide Protokolle |
| 🔍 **Netzwerk im Blick** | Netzwerkscan mit offenen Ports, Traffic pro Gerät, Verbindungs- und Ereignislog |
| 🔗 **VPN-Kette** | Optional ein Upstream-SOCKS5-Server, z. B. Tor oder ein eigener Server |
| 🎨 **5 Designs** | Standard, Kontrast, Feuilleton, Magazin, Terminal, jeweils hell und dunkel, gleich wie in allen Pocket-Apps |
| 🕸️ **Reticulum & LXMF** | Das Handy wird zum Reticulum-Knoten: verschlüsseltes Mesh-Netz auch ohne Internet, Chat mit Sideband, NomadNet und MeshChat, findet andere Knoten im PocketAP-WLAN automatisch (RNS und LXMF laufen unverändert in eingebettetem Python) |
| 🖥️ **Web-GUI** | Dieselbe Oberfläche wie die Linux-Version im Browser (Port 8080): Admin (`admin`, Passwort in der App) verwaltet alles, dazu Dateimanager mit Upload, Ordnern und Download, alle Designs |
| 👥 **Benutzer** | Admin legt Benutzer an: jeder sieht die gemeinsame Freigabe und hat eine eigene LXMF-Adresse mit eigenen Chats |
| ⬆️ **Update in der App** | Die App sucht beim Start nach neuen Versionen, *Einstellungen → Nach Updates suchen* lädt sie direkt herunter |

## So verbindest du dich

| Gerät | Weg |
|---|---|
| Laptop, Tablet, Handy | WLAN per QR-Code beitreten, dann im Browser `http://192.168.49.1:8080` |
| macOS, Linux, Android-Dateimanager | `smb://192.168.49.1:4445/share` mit Benutzer und Passwort aus der App |
| PC am USB-Kabel | USB-Tethering in Android einschalten, die Adresse zeigt die App an |
| Internet für andere Geräte | Proxy `192.168.49.1:8282` eintragen oder PAC-URL `http://192.168.49.1:8080/proxy.pac` |
| SDR-Software | Quelle *RTL-TCP*, Adresse `192.168.49.1`, Port `1234` |

Alle Adressen zeigt die App zum Kopieren an, auch die IPv6-Adressen.

## Designs

<p align="center">
  <img src="docs/themes.png" alt="Die fünf Designs in hell und dunkel">
</p>

## iPhone und iPad

Eine eigene iPhone-App gibt es nicht: iOS erlaubt Apps keinen eigenen Hotspot, keine WLAN-Verwaltung und keine Server
im Hintergrund. Das iPhone steuert ein Linux-PocketAP (Raspberry Pi, BeagleBone) aber vollständig über das Web-GUI; bei der
Android-App kommt es aus dem WLAN an die Dateien (verwalten lässt sich die Android-App nur auf dem Handy selbst):

1. iPhone ins WLAN „PocketAP“ (QR-Code auf der Start-Seite)
2. Safari: `http://192.168.49.1:8080` öffnen, anmelden
3. **Teilen → Zum Home-Bildschirm**: PocketAP öffnet dann wie eine App im Vollbild mit eigenem Symbol (auch der Chat auf Port 8081)

Dateien: in der Dateien-App „Mit Server verbinden“ → `smb://192.168.49.1`.

## Installation

1. [**PocketAP.apk**](https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.apk) auf dem Handy herunterladen und öffnen.
2. Falls gefragt: *Installation aus unbekannten Quellen* erlauben.
3. Spätere Versionen bietet die App selbst an.

## Linux-Version (Raspberry Pi, BeagleBone)

<p align="center">
  <img src="docs/webui.png" alt="Web-GUI: Netzwerk-Anschlüsse, Netzkarte der Geräte, Standort-Assistent, Dateien">
</p>

PocketAP läuft auch headless auf Raspberry Pi, BeagleBone und jedem anderen Debian-System
(Raspberry Pi OS, Debian, Ubuntu; arm64, armhf, x86). Bedient wird es über das Web-GUI, das genau
so aussieht wie die App. Als Systemdienst gibt es dort keine Grenzen wie auf dem Handy:

| | |
|---|---|
| 📶 **Echter Access Point** | hostapd mit DHCP, NAT für IPv4 und IPv6 (eigenes ULA-Netz mit Router Advertisements). Ist WLAN der Uplink, läuft der AP als zweite Schnittstelle `uap0` |
| 📁 **SMB auf Port 445** | Samba mit eigener Konfiguration, damit funktioniert auch der Windows-Explorer direkt |
| 🛡️ **DNS-Filter für alle** | dnsmasq beantwortet gesperrte Domains mit 0.0.0.0 und ::, Anfragen pro Gerät im Log |
| 📻 **rtl_tcp** | RTL-SDR-Stick anstecken, Server auf Port 1234 (IPv4 und IPv6) |
| 🕸️ **Reticulum-Knoten** | Transport-Knoten für das [Reticulum](https://reticulum.network)-Netz: findet Geräte im PocketAP-Netz automatisch, TCP-Server für andere Knoten, optional Testnetz |
| 📡 **LoRa per RNode** | RNode-Funkmodul per USB anstecken: Frequenz, Bandbreite, Spreading-Faktor und Sendeleistung im Web-GUI |
| 💬 **LXMF-Chat** | Eigene LXMF-Adresse, Nachrichten an Sideband, NomadNet und MeshChat direkt im Browser; Propagation-Node speichert Nachrichten für Teilnehmer, die gerade offline sind |
| 🔀 **Netzwerk-Anschlüsse** | Pro Schnittstelle wählen: z. B. `wlan0` als Access Point, `wlan1` als Internet-Uplink (WAN), `eth1` als eigenes Netz mit DHCP und NAT, oder nur Dienste |
| 👥 **Benutzer** | Admin und beliebig viele Benutzer mit gemeinsamer Freigabe (Web und SMB) und eigener LXMF-Adresse mit eigenen Chats |
| 🔒 **Sicher** | Web-GUI mit Admin-Passwort, Freigabe-Benutzer sieht nur die Dateien. rtl_tcp und Reticulum-TCP sind nur aus den PocketAP-Netzen erreichbar. Beim Stoppen wird alles zurückgesetzt |
| 🚀 **Schnell** | Breite Kanäle (40 MHz auf 2,4 GHz, 80 MHz auf 5 GHz) je nach Chip, Weiterleitung per nftables-Flowtable |
| 🛟 **Notfall-WLAN** | Ist das fremde WLAN nicht erreichbar, öffnet der Stick nach 3 Minuten das eigene WLAN: PocketAP bleibt immer erreichbar. Startet das WLAN nicht, laufen LAN und USB weiter |
| 🧭 **Standorte** | Assistent erkennt Hotel, Büro oder Zuhause am Router und lädt die passenden Anschluss-Rollen |
| 🗺️ **Netzkarte** | Alle Geräte im PocketAP-Netz und im Uplink mit Hersteller, Namen und offenen Ports |
| ⏱️ **Speedtest & Hardware** | Unter *Mehr*: Geschwindigkeit Gerät ↔ PocketAP und Internet; Board, CPU, Temperatur, Speicher, WLAN-Stick, Strom-Warnungen |
| 💬 **Chat-Seite** | Eigene Reticulum-Chat-Seite auf Port 8081; Gäste im PocketAP-Netz können sich selbst ein Chat-Konto anlegen |
| 🧳 **Travel-Router** | Netzwerk-Sicherheit mit Risiko-Stufen (Fake-Hotspot, ARP-Spoofing, DNS- und HTTPS-Manipulation), Hotel-Login-Seiten erkennen, mehrere bekannte WLANs, MAC-Klonen, WireGuard/OpenVPN mit Kill-Switch, Tailscale/ZeroTier, Gäste-WLAN, Geräte sperren mit Zeitplan und Limit, DNS über TLS, Datenverbrauch, Port-Weiterleitung/UPnP, QoS, Tor, HTTPS, Sicherung, LEDs/Taster, ntfy, Englisch – siehe [Travel-Router](docs/TRAVEL-ROUTER.md) |
| ⬆️ **Update im Web-GUI** | *Einstellungen → Nach Updates suchen* installiert die neue Version (SHA-256 geprüft); automatisch: alle 6 Stunden suchen, nachts um 3 Uhr installieren |

**Installation**

```bash
wget https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.deb
sudo apt install --no-install-recommends ./PocketAP.deb   # hostapd, dnsmasq, samba, nftables …, startet den Dienst
sudo pocketapd --info               # WLAN-Passwort und Zugang zum Web-GUI
```

Arch Linux (auch Arch Linux ARM, Manjaro, EndeavourOS):

```bash
wget https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP.pkg.tar.zst
sudo pacman -U PocketAP.pkg.tar.zst  # holt hostapd, dnsmasq, samba, nftables …, startet den Dienst
sudo pocketapd --info
```

`--no-install-recommends` spart auf kleinen Boards Platz und Zeit (sonst kommt mit Samba ein ganzer AD-Server mit).
Ohne Echtzeituhr (BeagleBone) muss die Uhrzeit stimmen, sonst schlägt der Download per HTTPS fehl: `sudo date -s "…"`
oder NTP. WLAN-Sticks dürfen später angesteckt werden: der Access Point startet, sobald der Stick da ist.
Realtek-Sticks mit dem Treiber `rtw88` (z. B. TP-Link Archer T3U) trennen sich an USB-2-Anschlüssen ständig; dann
hilft `printf "options rtw_usb switch_usb_mode=n\noptions rtw88_usb switch_usb_mode=n\n" | sudo tee /etc/modprobe.d/rtw88.conf`
und ein Neustart (der Modulname ist je nach Kernel `rtw_usb` oder `rtw88_usb`).

Danach im Browser `http://<IP des Pi>:8080` öffnen (Benutzer `admin`). Aus den PocketAP-Netzen (WLAN,
USB, LAN) geht auch die Adresse ohne Port, z. B. `http://192.168.7.2` – selbst wenn dort ein anderer Webserver läuft (nginx im BeagleBone-Image). Der Dienst heisst `pocketapd`
(`systemctl status pocketapd`); die Einstellungen liegen in `/etc/pocketap/settings.json`.
Fertiges SD-Karten-Image (experimentell): `scripts/build-image.sh raspios-lite.img.xz PocketAP.deb` legt das Paket
in ein Debian- oder Raspberry-Pi-OS-Image; beim ersten Start mit Internet (Ethernet/USB) installiert es sich selbst.
Ausprobieren ohne Systemänderungen: `pocketapd --demo --port 8080 --config /tmp/pa.json --state /tmp/pa --run /tmp/pa-run`.

### WLAN → USB: Internet für den Laptop (Plug and Play)

Board per USB an den Laptop, WLAN-Stick direkt ans Board, fertig: Das Board verbindet sich mit einem bekannten WLAN und gibt dem
Laptop über das USB-Kabel Internet. Kein Netzteil, keine Handarbeit nach dem Einstecken.

```bash
sudo pocketap mode tether                 # einmal einschalten, bleibt nach Neustart und Stromausfall
sudo pocketap wifi connect WIFIonICE      # WLAN merken (Vorrang = zuletzt verbunden); weitere mit „wifi add“
sudo pocketap status                      # sucht, verbunden, Anmeldung nötig, online, Passwort falsch, Stick hängt …
```

Oder im Web-GUI: *Netzwerk → Betriebsart → WLAN → USB* (`http://192.168.7.2`).

- **Der Laptop bleibt ungestört:** Er bekommt Gateway und DNS erst, wenn das Board wirklich online ist, und verliert sie wieder, wenn
  das WLAN länger als etwa 30 s weg ist. Dabei geht der USB-Anschluss kurz (2 s) aus, damit der Laptop es sofort merkt – ausser es
  ist gerade eine SSH-Verbindung offen, dann dauert es bis zu 1 Minute.
- **WLAN mit Anmeldeseite** (Bahn, Hotel): Das Web-GUI zeigt auf jeder Seite „Anmeldung nötig“. *Jetzt anmelden* gibt dem Laptop das
  Gateway und öffnet dann `http://neverssl.com`, das zur Anmeldeseite führt. Bestätigen musst du selbst. Im Terminal: `pocketap login`.
- **Strom sparen** (Standard, für Strom nur vom Laptop): 2,4 GHz mit schmalen Kanälen, 10 dBm, Prozessortakt „powersave“,
  Netzwerkbuchse ohne Kabel aus. Mit eigenem Netzteil ausschalten: `pocketap mode --low-power off`.
- **„Stick hängt – bitte neu einstecken“:** Der Treiber kann den Stick nicht mehr starten. PocketAP fasst ihn dann nicht weiter an.
- Den Stick direkt ans Board stecken. An einem Hub ohne eigenes Netzteil bricht die Spannung ein.

### Handy per USB als Internetquelle

Handy in die USB-Buchse des Boards stecken – es wird ohne Einstellung zur Internetquelle, auch neben WLAN und Kabel.

- **Android:** USB-Tethering am Handy einschalten. Keine Zusatzprogramme nötig.
- **iPhone:** Einmal die Programme installieren – mit Internet `sudo pocketap packages --install iphone`, ohne Internet das
  [iPhone-Paket](https://github.com/Krypt0pr0xy/PocketAP/raw/apk/PocketAP-iPhone-armhf.deb) (Debian 13, BeagleBone) im Web-GUI unter
  *Einstellungen → Aus Datei* oder mit `pocketap update install`. Dann iPhone entsperren, „Vertrauen“ antippen (nur beim ersten Mal)
  und den persönlichen Hotspot einschalten. Web-GUI und `pocketap status` zeigen, was gerade fehlt.
- **Laptop und LAN-Buchse gleichzeitig:** `sudo pocketap role eth0 lan`. Ohne diese Rolle gibt `eth0` nie Adressen aus, damit kein
  fremdes Netz gestört wird.
- **Mehrere Quellen:** Reihenfolge mit `sudo pocketap mode --order handy,wlan,kabel` oder im Web-GUI. Fällt eine aus, übernimmt die
  nächste; ist die bevorzugte wieder da, geht es zurück.
- **Strom:** Das Handy lädt am Board. Wie viel es zieht, bestimmt das Handy; der BeagleBone kann das nicht begrenzen. Meldet PocketAP
  einen Stromeinbruch, hilft ein USB-Hub mit eigenem Netzteil.

### Bedienung im Terminal: `pocketap`

Alle Funktionen des Web-GUI gehen auch auf der Kommandozeile – über SSH oder die serielle Konsole, auch wenn das Web-GUI
oder das Netz nicht erreichbar ist. Der Befehl spricht über einen lokalen Socket (nur root) mit dem laufenden Dienst.

```bash
sudo pocketap status                      # Zustand, Internet, Adressen
sudo pocketap ports                       # Anschlüsse mit Rolle und Zustand
sudo pocketap role eth1 lan               # wan | lan | ap | sta | off | auto
sudo pocketap wifi scan
sudo pocketap wifi connect "Hotel Gast"   # fragt das Passwort unsichtbar ab
sudo pocketap wifi disconnect
sudo pocketap mode tether                 # Betriebsart: normal | tether (WLAN → USB)
sudo pocketap login                       # WLAN mit Anmeldeseite
sudo pocketap start                       # startet auch den Dienst, wenn er nicht läuft
sudo pocketap stop
sudo pocketap logs -f                     # laufende Meldungen, Ende mit Strg+C
sudo pocketap update check
sudo pocketap update install PocketAP.deb # ohne Internet, die Signatur wird geprüft
sudo pocketap settings get ssid
sudo pocketap settings set ssid "Reise-WLAN"
sudo pocketap settings set adminPassword  # Passwort wird abgefragt
```

Dazu `devices`, `sites`, `setup`, `users`, `security`, `vpn`, `packages`, `usage`, `hardware`, `speed`, `mesh`, `files`,
`backup`, `restore`, `reset`, `internet`, `wol`, `notify-test` und `api` (jeder Aufruf der [Web-API](docs/WEB-API.md)).
`--help` gibt es zu jedem Befehl.

- **Passwörter** werden nie als Argument angenommen und nie angezeigt (ausser mit `--show-secrets`). In Skripten kommen sie über
  die Standardeingabe: `pocketap wifi connect Hotel < passwort.txt`.
- **Skripte:** `--json` für die Ausgabe, `--yes` für Rückfragen. Exit-Codes: 0 ok · 1 abgelehnt/fehlgeschlagen · 2 falscher Aufruf ·
  3 Dienst nicht erreichbar · 4 WLAN-Passwort falsch · 5 Zeitüberschreitung. `status` liefert 0, wenn PocketAP läuft, sonst 1.

### Update ohne Internet

Die `.deb` an einem anderen Gerät laden und im Web-GUI unter *Einstellungen → Update aus Datei* wählen oder mit
`pocketap update install` einspielen. PocketAP installiert nur Pakete mit gültiger Signatur (Ed25519, ab Version 0.9.0).

## Funktionsweise und Grenzen

Android: Alles läuft in der App selbst: Wird sie beendet oder weggewischt, verschwinden Access Point, Server und VPN.
Ohne Root gibt es Grenzen:

- Internet teilen geht nur per Proxy, nicht per NAT. Apps, die keinen Proxy nutzen, gehen nicht ins Internet.
- SMB läuft auf Port 4445 statt 445. Unter Windows deshalb besser den Browser verwenden.
- Der Netzwerkscan durchsucht nur IPv4-Netze (IPv6-Netze sind zu gross).
- Der RTL-SDR-Server bedient einen Client gleichzeitig, wie das Original rtl_tcp.

## Dokumentation

| Dokument | Inhalt |
|---|---|
| [Spezifikation](docs/SPEZIFIKATION.md) | Funktionen, Ports, Sicherheitsanforderungen, Grenzen |
| [Menüs und Bildschirme](docs/MENUES.md) | Alle Menüs des Web-GUI (App und Linux) mit Bildern, Handy und Desktop |
| [Architektur](docs/ARCHITEKTUR.md) | Komponenten, Prozesse, Reticulum auf Android, Build und Veröffentlichung |
| [Web-API](docs/WEB-API.md) | Alle Endpunkte und Einstellungen |
| [Tests](docs/TESTS.md) | Testplan: Unit-Tests, Oberflächen-Test aller Menüs, Hardware-Checkliste |
| [Code-Review](docs/CODE-REVIEW.md) | Befunde, Korrekturen, bewusste Entscheidungen |
| [Travel-Router-Vergleich](docs/TRAVEL-ROUTER.md) | Was RaspAP, GL.iNet, travelmate und linux-router bieten und was PocketAP noch fehlt |

## Für Entwickler

```bash
./gradlew testDebugUnitTest           # Unit-, SMB- (benötigt smbclient), IPv6- und UI-Tests (Screenshots in app/build/outputs/roborazzi)
./gradlew assembleRelease             # -> app/build/outputs/apk/release/app-release.apk
scripts/publish-apk.sh                # bauen und auf Branch apk veröffentlichen (version.json fürs Update)
python3 scripts/make-docs.py          # Bilder dieser Seite aus den DocsTest-Screenshots
scripts/build-deb.sh                  # Linux-Paket -> linux/build/pocketap_<version>_all.deb
scripts/build-arch.sh                 # Arch-Paket -> linux/build/pocketap-<version>-1-any.pkg.tar.zst
cd linux && python3 -m unittest discover -s tests -t .   # Linux-Tests inkl. Web-GUI im Chromium (Mesh-Test braucht rns + lxmf)
cd linux && PA_SHOTS=../docs/menus python3 -m unittest tests.test_webui && python3 ../scripts/make-web-docs.py   # Doku-Bilder
python3 scripts/make-web-themes.py    # webui/themes.js aus Theme.kt (gleiche Designs wie die App)
```

```
app/src/main/java/com/pocketap/
  core/      Einstellungen und Zustand
  net/       Access Point, Proxy, Netzwerkscan, Schnittstellen, rtl_tcp-Server
  smb/       SMB-2/3-Server mit NTLMv2
  files/     Web-Dateiserver
  security/  Sperrliste, DNS-Filter-VPN
  service/   Vordergrund-Dienst, Server pro Schnittstelle
  ui/        MainActivity (WebView mit dem Web-GUI, Brücke für VPN/Update/Beenden), Update-Dialog
  update/    Update vom Branch apk
app/src/main/python/ Reticulum-Brücke (Chaquopy, Prozess :mesh); RNS/LXMF-Wheels holt der Build mit SHA-256-Prüfung
app/src/main/cpp/   JNI-Brücke zu librtlsdr
third_party/        librtlsdr, libusb
webui/              Web-GUI (HTML/JS ohne Build-Schritt), von App und Linux-Version ausgeliefert
linux/pocketapd/    Linux-Dienst: hostapd/dnsmasq/nftables, Samba, rtl_tcp, Reticulum + LXMF, Web-API
linux/packaging/    systemd-Unit und Paket-Skripte
```

## Lizenz

Enthält `third_party/rtl-sdr` (GPL-2.0-or-later) und `third_party/libusb` (LGPL-2.1).
Die App steht deshalb unter GPL-2.0-or-later.
App und Linux-Paket enthalten unverändert [Reticulum](https://github.com/markqvist/Reticulum) und
[LXMF](https://github.com/markqvist/LXMF) von Mark Qvist (Reticulum License) sowie qrcode-generator (MIT).
