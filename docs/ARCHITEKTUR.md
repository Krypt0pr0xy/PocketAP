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
| `ap.py` | AP (hostapd), LAN-Anschlüsse, dnsmasq für alle PocketAP-Netze, nftables (NAT zum WAN, Weiterleitung zwischen den Netzen) |
| `mesh.py` | Reticulum + LXMF; ein LXMRouter pro Konto (Knoten + je Benutzer, LXMF erlaubt eine Identität pro Router) |
| `smb.py` | Samba; Benutzerkonten als Systemkonten `pa_<name>` mit `username map` |
| `netinfo.py`, `scan.py`, `blocklist.py`, `settings.py`, `runner.py` | Hilfsmodule; `runner.SimRunner` simuliert alle Systembefehle (Tests, Demo) |

```mermaid
stateDiagram-v2
    [*] --> STOPPED
    STOPPED --> STARTING: start (Web-GUI oder autostart)
    STARTING --> RUNNING: AP, DHCP/DNS, NAT, SMB, rtl_tcp aktiv
    STARTING --> ERROR: z. B. keine AP-fähige WLAN-Karte
    RUNNING --> STARTING: AP-/SMB-/RTL-Einstellung geändert
    RUNNING --> STOPPED: stop – alles wird zurückgesetzt
    ERROR --> STARTING: erneut starten
```

Reticulum startet beim Dienststart aus dem Hauptthread (Signal-Handler). Geänderte Reticulum-Einstellungen
starten den ganzen Dienst neu (`os.execv`, unter systemd zusätzlich `Restart=always`).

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
