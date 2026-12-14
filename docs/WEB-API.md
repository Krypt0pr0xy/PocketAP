# PocketAP – Web-API

JSON über HTTP auf dem Web-Port (Standard 8080), IPv4 und IPv6. Das Web-GUI benutzt ausschliesslich diese API.

## Grundregeln

| Regel | Details |
|---|---|
| Anmeldung | `POST /api/login` setzt das Cookie `pa` (`HttpOnly`, `SameSite=Strict`, Linux 7 Tage, Android 12 h) |
| Ändernde Anfragen | `POST`, `PUT`, `DELETE` brauchen den Header `X-PocketAP: 1`, sonst `403` |
| Rollen | `admin` (nur Linux) darf alles, `files` nur `/api/files`, `/api/file`, `/api/mkdir`; ohne Web-Login (`webAuth = false`) ist jeder `files` |
| Fehler | `{"error": "Text"}` mit `400` (ungültig), `401` (Anmeldung nötig), `403` (verboten / ausserhalb der Freigabe), `404`, `409` (Konflikt / Reticulum aus) |
| Pfade | `path` ist relativ zur Freigabe, `/` als Trenner; `..` und Symlinks nach draussen ergeben `403` |

## Sitzung

| Methode und Pfad | Antwort |
|---|---|
| `GET /api/info` | `{"platform": "linux"\|"android", "version", "name", "features": {"ap","nat","smb","rtl","mesh","dnsFilter","proxy","update","scan"}, "defaultUser"?}` |
| `GET /api/me` | `{"role": "admin"\|"files"\|null, "webAuth", "theme", "themeMode"}` |
| `POST /api/login` `{"user","password"}` | `{"role"}` + Cookie; falsches Passwort: `401` nach 1 s |
| `POST /api/logout` | `{"ok": true}`; die Sitzung ist danach auf dem Server ungültig |

## Dateien (Rolle `files`)

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/files?path=Ordner` | `{"path", "files": [{"name","dir","size","mtime"}], "readOnly", "free", "total"}` (Ordner zuerst, versteckte Dateien ausgeblendet) |
| `GET /api/file?path=a/b.jpg` | Download, immer als Anhang |
| `PUT /api/file?path=a/b.jpg` | Rohdaten im Body, `Content-Length` nötig; legt fehlende Ordner an; schreibt erst in `.part` |
| `DELETE /api/file?path=a` | Datei oder Ordner rekursiv; die Freigabe selbst nicht (`403`) |
| `POST /api/mkdir?path=a/b` | Ordner anlegen (auch verschachtelt) |

Bei „Nur lesen“ sind `PUT`, `DELETE` und `mkdir` für die Rolle `files` gesperrt (`403`), der Admin darf weiterhin.

## Verwaltung (Rolle `admin`, nur Linux)

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/status` | Zustand (`STOPPED`, `STARTING`, `RUNNING`, `ERROR`), AP (SSID, Passwort, Schnittstelle, Clients), Endpunkte, SMB, RTL, Mesh, Uplink |
| `GET /api/settings` | alle Einstellungen |
| `POST /api/settings` `{Schlüssel: Wert, …}` | `{"changed": [...], "settings"}`; ungültige Werte werden ignoriert (nicht in `changed`) |
| `POST /api/start`, `POST /api/stop` | Dienste starten / stoppen und alles zurücksetzen |
| `GET /api/logs` | `{"logs", "conns" (DNS-Anfragen), "traffic" (pro Gerät)}` |
| `GET /api/interfaces` | Schnittstellen mit Rolle, USB-Geräte, WLAN-Karten |
| `GET /api/scan`, `POST /api/scan` `{"target"?}` | Netzwerkscan (Fortschritt, Hosts mit offenen Ports) |
| `GET /api/update`, `POST /api/update/check`, `POST /api/update/install` | Update suchen und installieren |

### Reticulum / LXMF

| Methode und Pfad | Beschreibung |
|---|---|
| `GET /api/mesh/conversations` | `{"conversations": [{"peer","name","last","time","count","unread"}], "address"}` |
| `GET /api/mesh/messages?peer=HEX` | `{"messages": [{"id","peer","dir":"in"\|"out","time","content","title","state"}], "name"}` – markiert als gelesen |
| `GET /api/mesh/peers` | `{"peers": [{"hash","name","heard"}]}` |
| `POST /api/mesh/send` `{"to","content","title"?}` | Nachricht senden; unbekannter Empfänger: `400` |
| `POST /api/mesh/announce` | eigene Adresse bekannt machen |

Ist Reticulum aus, antworten diese Pfade mit `409`.

## Einstellungen (Linux)

| Gruppe | Schlüssel (Standard) |
|---|---|
| Access Point | `apEnabled` (true), `wifiIface` ("auto"), `ssid` ("PocketAP", 1–32 Byte), `passphrase` (zufällig, 8–63), `band5GHz` (false), `country` ("CH"), `apIp` ("192.168.49.1", privat), `apPrefix` (24, 16–30), `ipv6` (true), `nat` (true), `serveUsb` (true), `serveEthernet` (false) |
| Dateien | `shareDir` ("/srv/pocketap", kein Systemordner), `smbEnabled` (true), `smbUser` ("pocket"), `smbPassword` (zufällig, ≥ 4), `smbGuest` (false), `shareName` ("share"), `readOnly` (false), `webPort` (8080), `webAuth` (true), `adminPassword` (zufällig, ≥ 8) |
| Sicherheit | `blocking` (true), `useDefaultBlocklist` (true), `customBlocklist` ("") |
| Radio | `rtlEnabled` (false), `rtlPort` (1234) |
| Reticulum | `rnsEnabled` (true), `rnsTransport` (true), `rnsAutoInterface` (true), `rnsTcpPort` (4242, 0 = aus), `rnsTestnet` (false), `rnsConnect` (""), `rnsDisplayName` ("PocketAP", ≤ 40), `rnsPropagation` (true), `rnodeEnabled` (false), `rnodePort` ("auto"), `rnodeFrequency`, `rnodeBandwidth`, `rnodeSpreadingFactor`, `rnodeCodingRate`, `rnodeTxPower` |
| Allgemein | `autostart`, `theme`, `themeMode` |

Gespeichert in `/etc/pocketap/settings.json` (Modus 0600). `sudo pocketapd --info` zeigt die Zugangsdaten.

## Beispiel

```bash
B=http://192.168.49.1:8080
curl -c k -H 'X-PocketAP: 1' -d '{"user":"pocket","password":"…"}' $B/api/login
curl -b k "$B/api/files?path="
curl -b k -H 'X-PocketAP: 1' -T foto.jpg "$B/api/file?path=Ferien/foto.jpg"
```
