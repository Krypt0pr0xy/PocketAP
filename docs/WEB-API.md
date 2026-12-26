# PocketAP – Web-API

JSON über HTTP auf dem Web-Port (Standard 8080), IPv4 und IPv6. Das Web-GUI benutzt ausschliesslich diese API.

## Grundregeln

| Regel | Details |
|---|---|
| Anmeldung | `POST /api/login` setzt das Cookie `pa` (`HttpOnly`, `SameSite=Strict`, Linux 7 Tage, Android 12 h) |
| Ändernde Anfragen | `POST`, `PUT`, `DELETE` brauchen den Header `X-PocketAP: 1`, sonst `403` |
| Rollen | `admin` (Benutzer `admin`) darf alles; `user` (vom Admin angelegte Konten) die Freigabe, `/api/mesh/*` mit eigener LXMF-Adresse und `/api/me/password`; `files` (Freigabe-Benutzer) nur `/api/files`, `/api/file`, `/api/mkdir`; ohne Web-Login (`webAuth = false`) ist jeder ohne Anmeldung `files` |
| Fehler | `{"error": "Text"}` mit `400` (ungültig), `401` (Anmeldung nötig), `403` (verboten / ausserhalb der Freigabe), `404`, `409` (Konflikt / Reticulum aus) |
| Pfade | `path` ist relativ zur Freigabe, `/` als Trenner; `..` und Symlinks nach draussen ergeben `403` |

## Sitzung

| Methode und Pfad | Antwort |
|---|---|
| `GET /api/info` | `{"platform": "linux"\|"android", "version", "name", "features": {"ap","nat","smb","rtl","mesh","dnsFilter","proxy","update","scan"}, "defaultUser"?}` |
| `GET /api/me` | `{"role": "admin"\|"user"\|"files"\|null, "user", "webAuth", "theme", "themeMode"}` |
| `POST /api/login` `{"user","password"}` | `{"role", "user"}` + Cookie; geprüft wird admin → Benutzerkonten → Freigabe-Benutzer; falsches Passwort: `401` nach 1 s |
| `POST /api/me/password` `{"old","password"}` | eigenes Passwort ändern (Rolle `user`); beendet die eigenen Sitzungen |
| `POST /api/logout` | `{"ok": true}`; die Sitzung ist danach auf dem Server ungültig |

## Dateien (Rollen `files`, `user`, `admin`)

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/files?path=Ordner` | `{"path", "files": [{"name","dir","size","mtime"}], "readOnly", "free", "total"}` (Ordner zuerst, versteckte Dateien ausgeblendet) |
| `GET /api/file?path=a/b.jpg` | Download, immer als Anhang |
| `PUT /api/file?path=a/b.jpg` | Rohdaten im Body, `Content-Length` nötig; legt fehlende Ordner an; schreibt erst in `.part` |
| `DELETE /api/file?path=a` | Datei oder Ordner rekursiv; die Freigabe selbst nicht (`403`) |
| `POST /api/mkdir?path=a/b` | Ordner anlegen (auch verschachtelt) |

Bei „Nur lesen“ sind `PUT`, `DELETE` und `mkdir` für `files` und `user` gesperrt (`403`), der Admin darf weiterhin.

## Verwaltung (Rolle `admin`, Linux und Android)

Android liefert dieselben Pfade (Einstellungen mit den Android-Schlüsseln, siehe unten); Updates laufen dort
über die App (`features.update = false`). `start` startet PocketAP nur aus dem WebView der App (Berechtigungen),
`stop` beendet PocketAP.

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/status` | Zustand (`STOPPED`, `STARTING`, `RUNNING`, `ERROR`), AP (SSID, Passwort, Schnittstelle, Clients), Endpunkte, SMB, RTL, Mesh, Uplink |
| `GET /api/settings` | alle Einstellungen |
| `POST /api/settings` `{Schlüssel: Wert, …}` | `{"changed": [...], "settings"}`; ungültige Werte werden ignoriert (nicht in `changed`) |
| `POST /api/start`, `POST /api/stop` | Dienste starten / stoppen und alles zurücksetzen |
| `GET /api/logs` | `{"logs", "conns" (DNS-Anfragen), "traffic" (pro Gerät)}` |
| `GET /api/interfaces` | `{"interfaces": [Adressen], "ports": [{"name","kind","label","up","ips","role","roleIp","ssid","psk","wireless","driver","bus","speed","carrier","apCapable","link"}], "roles": true\|false, "usb", "wifi", "usbProblems"}` – `ports`/`roles`/`usbProblems` (`[{"kind": "power"\|"stick"\|"device", "title", "text"}]`) nur Linux |
| `GET /api/setup` (Linux) | Assistent: `{"ports", "suggestion", "reasons", "gateway": {"ip","mac","iface"}, "knownSite", "setupDone", "site", "sites", "ssid", "passphrase", "nat", "apNet"}` |
| `POST /api/setup` `{"name","roles","ssid","passphrase","nat","remember"}` (Linux) | Standort speichern und mit diesen Rollen starten; `remember` merkt die Router-MAC |
| `POST /api/sites/activate` `{"name"}`, `DELETE /api/sites?name=…` (Linux) | Standort laden / löschen |
| `GET /api/devices`, `POST /api/devices/scan` `{"ifaces"?}` (Linux) | Geräte-Erkennung: `{"nets","hosts","gateway","progress","scanned","scannedNets","self"}`; ohne `ifaces` die eigenen und die früher gewählten Netze |
| `POST /api/devices/probe` `{"ip"}`, `POST /api/devices/wol` `{"mac","iface"}` (Linux) | Ports eines Geräts prüfen, Wake-on-LAN |
| `GET /api/wifi/networks?iface=…` (Linux) | WLAN-Suche für den WLAN-Client: `{"networks": [{"ssid","signal","freq","secure"}]}` |
| POST | `/api/wifi/networks` | `{"iface","pause":true}`: Suche, bei der das eigene WLAN auf diesem Stick einige Sekunden ausgehen darf (GET meldet sonst `needPause`, `clients`) |
| `GET /api/users` | `{"users": [{"name","display","address"}]}` (ohne Passwort-Hash; `address` = LXMF-Adresse) |
| `POST /api/users` `{"name","password"?,"display"?}` | Benutzer anlegen oder ändern (Name `a–z0–9_-`, max. 24; Passwort ≥ 8; max. 50 Benutzer); Passwortwechsel meldet ihn ab |
| `DELETE /api/users?name=…` | Benutzer löschen inkl. LXMF-Adresse, Chats und (Linux) Samba-Konto; seine Sitzungen enden sofort |
| `GET /api/scan`, `POST /api/scan` `{"target"?}` | Netzwerkscan (Fortschritt, Hosts mit offenen Ports) |
| `GET /api/update`, `POST /api/update/check`, `POST /api/update/install` | Update suchen und installieren |
| `GET /api/hardware` (Linux) | Hardware-Status: `board` (Modell, System, Kernel, Laufzeit, Last), `cpu` (Typ, Kerne, Takt, Auslastung %), `temps`, `mem`, `disk`, `power`, `rpi` (Unterspannung), `net` (Anschlüsse mit Byte-Zählern), `wifi` (Kanal, Breite, Sendeleistung, verbundene Geräte mit Signal/Bitrate), `usbProblems` (`[{"kind": "power"\|"stick"\|"device", "title", "text"}]`) |
| `GET /api/speed/ping`, `GET /api/speed/down?mb=…` (max. 500), `POST /api/speed/up` (Rohdaten, Antwort `{"bytes","seconds"}`) (Linux) | Speedtest zwischen Browser und PocketAP |
| `POST /api/speed/internet` (Linux) | PocketAP misst sein Internet (Cloudflare): `{"down","up","ping"}` in Mbit/s bzw. ms; 409 wenn schon ein Test läuft, 502 ohne Internet |

### Reticulum / LXMF (Rollen `admin` und `user`)

Der Admin benutzt die Adresse des Knotens, jeder Benutzer seine eigene LXMF-Adresse (eigene Identität und
eigene Unterhaltungen, gemeinsamer Transport-Knoten).

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/mesh/status` | Status mit `address` (eigene Adresse), `nodeAddress`, Schnittstellen, Pfaden |
| `GET /api/mesh/conversations` | `{"conversations": [{"peer","name","last","time","count","unread"}], "address"}` |
| `GET /api/mesh/messages?peer=HEX` | `{"messages": [{"id","peer","dir":"in"\|"out","time","content","title","state"}], "name"}` – markiert als gelesen |
| `GET /api/mesh/peers` | `{"peers": [{"hash","name","heard","local"}]}` (`local` = Konto auf diesem Gerät) |
| `POST /api/mesh/send` `{"to","content","title"?}` | Nachricht senden; unbekannter Empfänger: `400` |
| `POST /api/mesh/announce` | eigene Adresse bekannt machen |

Ist Reticulum aus (oder das Konto noch nicht erstellt), antworten diese Pfade mit `409`.

### Chat-Seite (Linux, Port `chatPort`, Standard 8081)

Eigener Server mit eigener Sitzung (Cookie `pachat`). Er liefert `chat.html` und kennt nur: `GET /api/info`, `GET /api/me`
(zusätzlich `chat`, `signup`, `display`), `POST /api/login` (Admin und Benutzer, nicht der Freigabe-Benutzer), `POST /api/logout`,
`POST /api/me/password` und die Reticulum-Pfade oben. Alles andere: `404`.

| Methode und Pfad | Beschreibung |
|---|---|
| `POST /api/chat/signup` `{"name","password","display"?}` | Chat-Konto anlegen und anmelden (nur aus den PocketAP-Netzen, nur wenn `chatSignup`); Name vergeben: `409`; ungültig: `400` |

Chat-Konten (`chatOnly` in `GET /api/users`) werden im Haupt-GUI mit `403` abgewiesen und bekommen kein Samba-Konto.

### Betriebsart WLAN → USB und Anmeldeseite (Linux)

Einstellungen: `mode` (`"normal"` | `"tether"`), `lowPower` (true). `GET /api/status` liefert dazu `mode`, `usbInternet` (der PC am
USB-Kabel bekommt Gateway und DNS), `net` (`state`, `portal`, `ssid`) und `wifi` = `{"state","text","ssid","iface"}` mit `state`:
`none` (kein Stick) · `setup` (kein WLAN gewählt) · `search` · `password` · `connected` · `captive` · `online` · `stuck` (neu einstecken).

Handy und Quellen: `phones` = `[{"kind": "android"|"iphone", "name", "state", "text", "iface"}]`, `source` (Anschluss, über den das
Internet gerade kommt), Einstellung `uplinkOrder` (`["cable","phone","wifi"]`), `stickAwake` (true: rtw88-Sticks nie in den Leerlauf).

| Methode | Pfad | Inhalt |
|---|---|---|
| POST | `/api/wifi/connect` | `{"ssid","psk"?}`: WLAN speichern, bevorzugen und verbinden (nur `mode` = `tether`; ohne `psk` das gespeicherte) |
| POST | `/api/login/page` | „Jetzt anmelden“: Gateway für den PC am USB-Kabel 10 Minuten freigeben |
| GET | `/api/login/page` | `{"url","ready","state"}`; `ready` = dieses Gerät hat das Gateway übernommen |

### Update aus Datei und lokaler Socket (Linux)

| Methode | Pfad | Inhalt |
|---|---|---|
| POST | `/api/update/upload` | `.deb` als Inhalt (max. 60 MB); prüft Signatur und Paketname → `{"version","installed","older"}`, sonst 400 |
| POST | `/api/update/install` | leer: Version aus dem Internet; `{"file": true, "older": false}`: hochgeladene Datei (nochmals geprüft) |

Dieselbe API liegt ohne Anmeldung auf dem Unix-Socket `/run/pocketap/control.sock` (Modus 0600, nur root, geprüft mit
`SO_PEERCRED`). Ihn benutzt der Befehl `pocketap`. `ports` enthält `staError` (`"password"` = Router lehnt das WLAN-Passwort ab)
und `staTry` (Zähler der Verbindungsversuche).

### Travel-Router (Linux, Rolle `admin`)

| Methode | Pfad | Inhalt |
|---|---|---|
| GET | `/api/travel` | Internet-Zustand (`online`/`captive`/`offline`, Portal-URL), Uhrzeit/NTP, VPN, DNS, Tor, Verbrauch, Fernzugriff, Programme, HTTPS-Fingerabdruck |
| POST | `/api/internet/check` | Internet sofort prüfen |
| POST | `/api/time` | `{"epoch": …}` Uhrzeit setzen (nur ohne NTP-Abgleich) |
| POST | `/api/vpn/config` | `{"type","config"}` WireGuard-/OpenVPN-Datei (bereinigt, 0600) |
| POST | `/api/packages/install` | `{"package"}` aus fester Liste per apt |
| GET | `/api/backup` | Sicherung als Datei (Anhang, enthält Passwörter) |
| POST | `/api/restore` | Sicherung einspielen |
| POST | `/api/reset` | `{"confirm":"RESET"}` Werkseinstellungen (Admin-Passwort und Web-Port bleiben) |
| GET | `/api/netcheck` | Netzwerk-Sicherheit: `level`, `items` (`id`, `level` ok/info/warn/bad, `title`, `text`), `risk` (`stage` 1–4, `advice`), `shield` |
| POST | `/api/netcheck` | Prüfung jetzt starten (läuft im Hintergrund) |
| POST | `/api/notify/test` | Test-Nachricht an `ntfyUrl` |

## Einstellungen (Linux)

| Gruppe | Schlüssel (Standard) |
|---|---|
| Access Point | `apEnabled` (true), `wifiIface` ("auto"), `ssid` ("PocketAP", 1–32 Byte), `passphrase` (zufällig, 8–63), `band5GHz` (false), `country` ("CH"), `apIp` ("192.168.49.1", privat), `apPrefix` (24, 16–30), `ipv6` (true), `nat` (true), `serveUsb` (true), `serveEthernet` (false), `rescueAp` (true, Notfall-WLAN) |
| Anschlüsse | `ifaceRoles` ({}): pro Schnittstelle `{"role": "ap"\|"wan"\|"sta"\|"lan"\|"services"\|"off", "ip": "10.10.0.1/24", "ssid", "psk", "mac"}` (`mac` nur bei `wan`/`sta`: "", "random" oder Unicast-MAC) (`ip` nur bei `lan`: privat, /16–/30, ohne Überschneidung; `ssid`/`psk` nur bei `sta`); höchstens ein `ap`; fehlende Schnittstelle = automatisch |
| Standorte | `sites` ([], max. 20: `{"name","roles","gatewayMac"}`), `site` (""), `setupDone` (false) |
| Dateien | `shareDir` ("/srv/pocketap", kein Systemordner), `smbEnabled` (true), `smbUser` ("pocket"), `smbPassword` (zufällig, ≥ 4), `smbGuest` (false), `shareName` ("share"), `readOnly` (false), `webPort` (8080), `webAuth` (true), `adminPassword` (zufällig, ≥ 8) |
| Sicherheit | `blocking` (true), `useDefaultBlocklist` (true), `customBlocklist` ("") |
| Radio | `rtlEnabled` (false), `rtlPort` (1234) |
| Reticulum | `rnsEnabled` (true), `rnsTransport` (true), `rnsAutoInterface` (true), `rnsTcpPort` (4242, 0 = aus), `rnsTestnet` (false), `rnsConnect` (""), `rnsDisplayName` ("PocketAP", ≤ 40), `rnsPropagation` (true), `rnodeEnabled` (false), `rnodePort` ("auto"), `rnodeFrequency`, `rnodeBandwidth`, `rnodeSpreadingFactor`, `rnodeCodingRate`, `rnodeTxPower` |
| WLAN-Sicherheit | `apSecurity` ("wpa2" \| "mixed" \| "wpa3"), `apHidden` (false), `apIsolate` (false), `txPower` (0 = auto, 1–30 dBm), `guestEnabled` (false), `guestSsid`, `guestPassphrase` (zufällig), `guestIp` ("192.168.50.1") |
| Unterwegs | `knownWifis` ([], max. 30: `{"ssid","psk"}`), `uplinkPriority` (true), `timezone` ("" = System), `vpnEnabled`, `vpnType` ("wireguard" \| "openvpn"), `vpnKill` (true), `vpnUser`, `vpnPass`, `tailscaleEnabled`, `tailscaleKey`, `zerotierNetwork` (16 Hex-Zeichen) |
| Regeln | `deviceRules` ([]: `{"mac","block","from","to","limitMb"}`), `usagePerDevice` (false), `dataLimitMb` (0), `dnsMode` ("auto" \| "custom" \| "dot"), `dnsServers`, `dnsProvider`, `dnsForce`, `portForwards` ([]: `{"name","proto","port","ip","toPort"}`, Ziel privat), `upnpEnabled`, `qosEnabled`, `qosDown`, `qosUp` (Mbit/s), `torEnabled` |
| System | `uplinkShield` ("auto" \| "on" \| "off"), `httpsPort` (8443, 0 = aus), `ledStatus` (true), `buttonGpio` ("chip:line"), `ntfyUrl` |
| Allgemein | `autostart`, `theme`, `themeMode`, `autoUpdate` (true), `autoUpdateHour` (3, 0–23), `chatPort` (8081, 0 = aus), `chatSignup` (true) |

Benutzer (`users`) nur über `/api/users`; in `settings.json` stehen nur PBKDF2-Hashes. Gespeichert in
`/etc/pocketap/settings.json` (Modus 0600). `sudo pocketapd --info` zeigt die Zugangsdaten.

## Einstellungen (Android)

`apMode` (`WIFI_DIRECT`, `LOCAL_ONLY`, `NONE`), `ssid`, `passphrase`, `band5GHz`, `smbEnabled`, `smbPort`, `smbUser`,
`smbPassword`, `smbGuest`, `shareName`, `readOnly`, `webAuth`, `webPort`, `proxyEnabled`, `proxyPort`, `upstreamSocks`,
`blocking`, `useDefaultBlocklist`, `customBlocklist`, `serveUsb`, `serveEthernet`, `rtlEnabled`, `rtlPort`, `rns*` wie
Linux (ohne RNode), `adminPassword` (nur schreiben). Änderungen an AP und Ports gelten nach dem nächsten Start.
Das Web-GUI zeigt nur Zeilen für Schlüssel, die die Plattform liefert.

## Beispiel

```bash
B=http://192.168.49.1:8080
curl -c k -H 'X-PocketAP: 1' -d '{"user":"pocket","password":"…"}' $B/api/login
curl -b k "$B/api/files?path="
curl -b k -H 'X-PocketAP: 1' -T foto.jpg "$B/api/file?path=Ferien/foto.jpg"
```
