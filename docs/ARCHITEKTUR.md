# PocketAP – Architektur

## Überblick

```mermaid
flowchart LR
    subgraph Clients["Geräte im PocketAP-Netz"]
        B[Browser]
        F[Dateimanager / Explorer]
        S[SDR-Software]
        R[Sideband / NomadNet / RNode]
    end
    subgraph Android["Android-App (com.pocketap)"]
        UI[Compose-UI] --- HL[(Homelab: Einstellungen + Zustand)]
        HS[HomelabService<br/>Vordergrund-Dienst] --- HL
        HS --> EP[EndpointManager<br/>Server pro Schnittstelle]
        EP --> WEB[HttpFileServer<br/>Web-GUI + API]
        EP --> SMB[SmbServer]
        EP --> PX[ProxyServer]
        HS --> RTL[RtlTcpServer<br/>JNI librtlsdr]
        HS -. bindet .-> MS
        subgraph Mesh[":mesh-Prozess"]
            MS[MeshService] --> PY[Python 3.11<br/>meshsvc + RNS + LXMF]
        end
        UI -- "JSON, 127.0.0.1 + Token" --> PY
    end
    subgraph Linux["Linux (pocketapd, root)"]
        D[Daemon] --> AP[hostapd + dnsmasq + nftables]
        D --> SA[Samba]
        D --> RT[rtl_tcp]
        D --> ME[Reticulum + LXMF<br/>im Daemon-Prozess]
        W[Web-Server<br/>Web-GUI + API] --> D
    end
    B --> WEB & W
    F --> SMB & SA
    S --> RTL & RT
    R --> PY & ME
```

Das Web-GUI (`webui/`, HTML/CSS/JS ohne Build-Schritt) ist für beide Plattformen dasselbe. Die App packt es
beim Build als Asset ein (`copyWebUi`), das Linux-Paket legt es nach `/usr/share/pocketap/webui`.

## Android

| Paket | Inhalt |
|---|---|
| `core` | `Homelab` (Einstellungen in SharedPreferences, Status, Log als StateFlows), `Mesh` (Client für den Reticulum-Prozess) |
| `service` | `HomelabService` (Vordergrund-Dienst, Lebenszyklus), `Endpoints` (welche Schnittstellen bedient werden, ein `ServerSet` pro Adresse), `MeshService` |
| `net` | Hotspot (Wi-Fi Direct / Local-Only), Proxy, Schnittstellen, Netzwerkscan, Traffic, rtl_tcp |
| `smb` | SMB-2/3-Server mit NTLMv2 und Signierung |
| `files` | `HttpFileServer`: Web-GUI aus den Assets, JSON-API für Dateien, `/f/`-Pfade, `proxy.pac` |
| `service/WebAdmin` | Admin- und Benutzerteil der Web-API (Status, Einstellungen, Logs, Scan, Benutzer, Mesh-Proxy) mit denselben Pfaden wie Linux |
| `core/Users` | Benutzerkonten (PBKDF2-Hash, Regeln wie Linux) |
| `security` | Sperrliste, DNS-Paketparser, DNS-Filter-VPN |
| `ui` | Compose-Oberfläche, Designs, Mesh-Chat, Update-Dialog |
| `update` | Update vom Branch `apk` |

### Reticulum auf Android

```mermaid
sequenceDiagram
    participant HS as HomelabService
    participant MS as MeshService (:mesh)
    participant PY as meshsvc.py
    participant UI as Mesh-Tab
    HS->>HS: refresh() alle 2 s: Einstellungen + Schnittstellen → Mesh.Config
    HS->>MS: bindService(Port, Token, Einstellungen, Schnittstellen)
    MS->>PY: Python.start(), meshsvc.start(...)
    PY->>PY: HTTP auf 127.0.0.1:Port, Reticulum + LXMF starten
    UI->>PY: GET /status, /conversations, /peers, /messages (X-Token)
    UI->>PY: POST /send, /announce
    HS->>PY: GET /logs?since=… → App-Log
    Note over HS,MS: Konfiguration geändert → unbind → Prozess endet → nächste Runde neu binden
```

- Eigener Prozess, weil Reticulum sich im selben Prozess nicht neu starten lässt.
- Bindung mit `BIND_AUTO_CREATE | BIND_IMPORTANT`: Der Prozess lebt so lange wie der Vordergrund-Dienst.
- Python 3.11 über Chaquopy: die neueste Version, die alle drei ABIs (arm64-v8a, armeabi-v7a, x86_64) unterstützt.
  RNS nutzt seine eigene reine Python-Kryptografie; es gibt kein pip und keine Build-Python-Abhängigkeit.
- `share_instance = No`: keine lokalen Ports, die mit Sideband kollidieren könnten.

## Linux

| Modul | Aufgabe |
|---|---|
| `daemon.py` | Lebenszyklus, Einstellungen anwenden (Neustart der betroffenen Teile), Status, DNS-Log, Updates, CLI (`--demo`, `--info`) |
| `ap.py` | hostapd- und dnsmasq-Konfiguration, nftables-Regeln (NAT, Schutz der rtl/RNS-Ports), sysctl, NetworkManager, Leases, Stationen |
| `smb.py` | Samba-Konfiguration, Systembenutzer, `smbpasswd`, `smbd` im Vordergrund |
| `rtl.py` | `rtl_tcp` starten und Ausgabe auswerten |
| `mesh.py` | Reticulum-Konfiguration, LXMF-Router, Nachrichtenspeicher (JSON Lines); auch in der App benutzt |
| `web.py` | HTTP-Server (IPv4/IPv6), Sitzungen, Rollen, API, statische Dateien |
| `ap.py` (Details) | LAN-Anschlüsse, dnsmasq für alle PocketAP-Netze, nftables mit Flowtable (schnelle Weiterleitung), breite Kanäle aus `iw phy` mit Rückfall auf 20 MHz |
| `mesh.py` (Details) | Ein LXMRouter pro Konto (Knoten + je Benutzer, LXMF erlaubt eine Identität pro Router); Konten auf demselben Gerät werden direkt zugestellt |
| `smb.py` (Details) | Benutzerkonten als Systemkonten `pa_<name>` mit `username map` |
| `sta.py` | WLAN-Client (Rolle „Mit WLAN verbinden“) über NetworkManager oder wpa_supplicant + DHCP-Client |
| `hwinfo.py` | Hardware-Seite (Board, CPU-Auslastung, Temperatur, Speicher, WLAN-Stick, Anschlüsse, Strom-Warnungen) und Internet-Speedtest |
| `discover.py` | Geräte-Erkennung für die Netzkarte (ARP, mDNS, NetBIOS, UPnP, offene Ports) |
| `travel.py` | Internet-/Captive-Portal-Check, Uhrzeit und Zeitzone, bekannte WLANs mit Wechsel, MAC-Klonen, Benachrichtigungen |
| `extras.py` | VPN (WireGuard, OpenVPN), Tailscale/ZeroTier, DNS über TLS (stubby), Tor, UPnP, QoS (cake), Routen-Metriken, Datenverbrauch und Geräte-Regeln, LEDs/Taster, HTTPS-Zertifikat, Sicherung/Reset |
| `netcheck.py` | Netzwerk-Sicherheit des Uplinks (WLAN, Fake-Hotspot, ARP, DNS mit eigenem kleinen Resolver, HTTPS-Zertifikate, IPv6-Router), Risiko-Stufe, Sperre im fremden Netz |
| `tether.py` | Betriebsart WLAN → USB: Rollen über den gespeicherten (`effective()`), Gateway-Freigabe, Zustand des Sticks, Strom sparen |
| `phone.py` | Handy am USB-Anschluss (Android, iPhone mit Kopplung), Wahl zwischen mehreren Internetquellen: jede wird über ihren Anschluss mit ihrem DNS geprüft, die gewählte bekommt eine Route mit Metrik 5 vor allen anderen |
| `dhcp.py` | DHCP-Client an Uplinks, genau einer pro Anschluss |
| `cli.py` | Befehl `pocketap`: gleiche API wie das Web-GUI über den lokalen Socket (`web.ControlServer`) |
| `debsign.py` | Ed25519-Signatur in der `.deb` (vierter ar-Teil `_pocketapsig` über alle Bytes davor); öffentlicher Schlüssel im Code, privater nur auf dem Build-Server |
| `wifiowner.py` | Während PocketAP einen WLAN-Stick benutzt, sind iwd und `wpa_supplicant@…` angehalten, danach wieder wie vorher |
| `netinfo.py`, `scan.py`, `blocklist.py`, `settings.py`, `runner.py` | Hilfsmodule; `runner.SimRunner` simuliert alle Systembefehle (Tests, Demo) |

```mermaid
stateDiagram-v2
    [*] --> STOPPED
    STOPPED --> STARTING: start (Web-GUI oder autostart)
    STARTING --> RUNNING: AP, DHCP/DNS, NAT, SMB, rtl_tcp aktiv
    STARTING --> ERROR: z. B. keine AP-fähige WLAN-Karte
    RUNNING --> RUNNING: Anschluss-Rolle oder WLAN-Einstellung geändert (Daemon.switch)
    RUNNING --> STARTING: SMB-, RTL-, VPN-, DNS-Einstellung geändert
    RUNNING --> RUNNING: Notfall-WLAN (fremdes WLAN 3 min weg) / zurück nach 15 min
    RUNNING --> STOPPED: stop – alles wird zurückgesetzt
    ERROR --> STARTING: erneut starten
```

Die Firewall ist eine Tabelle `inet pocketap`; `ap.nft_ruleset` baut sie aus Netzen und Zusätzen (VPN-Kill-Switch,
Gäste, gesperrte Geräte, Port-Weiterleitung, Tor, DNS-Zwang, Zähler) und `ap.reload_rules` tauscht sie atomar aus.
Ein zweiter Thread (`net_loop`, alle 5 s) prüft das Internet und wechselt bei Bedarf das bekannte WLAN.
Im Web-GUI liegen die Seiten Unterwegs/Regeln/System in `webui/router.js`, die englische Übersetzung in `webui/i18n.js`.

Umschalten ohne Neustart (`Daemon.switch`): Bei neuen Rollen oder WLAN-Einstellungen gibt `ap.release` nur die nicht mehr
benutzten Anschlüsse frei, `ap.start(switch=True)` ändert nur, was anders ist: unveränderte Adressen, hostapd, dnsmasq,
Samba und WLAN-Client laufen weiter, die Firewall wird in einem Schritt ersetzt. Klappt das nicht, normaler Neustart.

Gateway für den PC am USB-Kabel (`ap.gate`): `watch_gate` öffnet nur bei `online` (oder 10 Minuten nach „Jetzt anmelden“) und nur, wenn
die Firewall-Regeln wirklich geladen sind. Geschlossen schickt dnsmasq weder Router noch DNS (auch IPv6: Router-Lebensdauer 0). Lease
2 Minuten; beim Wechsel geht `usb0` für 2 s auf „down“, das meldet der USB-Gadget-Treiber dem PC als gezogenes Kabel.

USB-Gadget (BeagleBone `usb0`): Die Adresse wird beim Stoppen nicht gelöscht, der Anschluss nie an NetworkManager übergeben
(ausser er hatte dort ein eigenes Profil), und nach der Rückgabe an systemd-networkd wird geprüft, dass wieder eine Adresse da ist.

WLAN-Sticks mit `rtw88` schalten sich bei jedem Leerlauf aus und beim nächsten Suchlauf wieder ein (im Treiber, unabhängig von
`iw … power_save`); dabei stürzen manche ab. Deshalb sucht PocketAP ohne Verbindung immer seltener (Client 5 → 30 → 120 s, bekannte
WLANs 30 → 300 s, Neustart des eigenen WLANs 15 → 300 s) und schaltet die Schnittstelle nur aus, wenn es nicht anders geht.

Der Daemon prüft alle 2 s (`loop`): WLAN-Stick da oder weg (`watch_wifi`, auch umbenannte Sticks), Notfall-WLAN
(`watch_rescue`) und automatisches Update (`auto_update`, alle 6 h suchen, nachts installieren). Startet das eigene WLAN
nicht, laufen LAN und USB ohne es weiter, damit das Gerät erreichbar bleibt. Der Chat hat einen eigenen Web-Server
(Port `chatPort`, eigenes Cookie, nur Chat-Endpunkte).

Reticulum startet beim Dienststart aus dem Hauptthread (Signal-Handler). Geänderte Reticulum-Einstellungen
starten den ganzen Dienst neu (`os.execv`, unter systemd zusätzlich `Restart=always`).

## Signaturschlüssel

`scripts/build-deb.sh` signiert mit `~/.config/pocketap/update-key.pem` (oder `$POCKETAP_SIGN_KEY`). Die Datei gehört nie ins Git und
braucht eine Sicherung: Ohne sie nimmt eine installierte Version keine neuen Dateien mehr an (Updates aus dem Internet gehen weiter).
Schlüssel wechseln: neuen öffentlichen Schlüssel in `debsign.PUBLIC_KEYS` ergänzen, alten einige Versionen später entfernen.

## Build und Veröffentlichung

```mermaid
flowchart LR
    G[git main] --> P[scripts/publish-apk.sh]
    P --> A[Gradle: Release-APK<br/>+ webui-Assets + Python-Quellen]
    P --> DEB[scripts/build-deb.sh<br/>pocketap_VERSION_all.deb]
    A & DEB --> BR["Branch apk:<br/>PocketAP.apk, version.json,<br/>PocketAP.deb, linux-version.json"]
    BR --> U1[App-Update]
    BR --> U2[Linux-Update im Web-GUI]
```

Der Branch `apk` wird bei jeder Veröffentlichung komplett ersetzt; APK und Paket werden deshalb immer
zusammen veröffentlicht.
