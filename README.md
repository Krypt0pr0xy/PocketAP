# PocketAP 0.1.0

Portables Homelab für Android (ab Android 10, ohne Root). Alles läuft nur innerhalb der App: Wird die App beendet oder weggewischt, werden Access Point, Server und VPN entfernt. Keine Android-Einstellung wird verändert.

## Funktionen
- **Access Point**: Wi-Fi-Direct-Gruppe mit eigenem Namen/Passwort und QR-Code zum Beitreten. Läuft parallel zum Hotel-WLAN und offline; alternativ Local-Only-Hotspot.
- **Dateien teilen**: SMB-2/3-Server (Port 4445, NTLMv2 + Signierung), Web-Dateiserver (Port 8080, für jeden Browser), Import/Export in der App.
- **Internet teilen**: HTTP/HTTPS-Proxy (Port 8282, PAC unter `/proxy.pac`) über WLAN oder Mobilfunk als Uplink.
- **Sicherheit**: Domain-Blocking (Proxy und DNS-Filter-VPN fürs Handy), optionale SOCKS5-VPN-Kette, Netzwerkscan mit Ports, Traffic pro Gerät, Verbindungslog.

## Grenzen ohne Root
- Internet-Sharing nur per Proxy (kein NAT).
- SMB nicht auf Port 445. Unter Windows deshalb besser den Browser verwenden.

## Build & Tests
```
./gradlew assembleRelease      # app/build/outputs/apk/release/app-release.apk
./gradlew testDebugUnitTest    # Unit-, SMB- (benötigt smbclient) und Robolectric-UI-Tests
```
UI-Screenshots der Tests: `app/build/outputs/roborazzi/`.
