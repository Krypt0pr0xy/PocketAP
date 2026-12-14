# PocketAP – Code-Review (Version 0.4.1 → 0.4.2)

Geprüft: Android-App (Kotlin), Linux-Dienst (Python), Web-GUI, Paketierung. Schwerpunkt Sicherheit,
Robustheit und Korrektheit. Alle unten als „behoben“ markierten Punkte sind mit Tests abgedeckt.

## Behoben

| # | Schwere | Bereich | Befund | Korrektur |
|---|---|---|---|---|
| 1 | hoch | Linux `settings.py` | Einstellungen wurden nur auf den Typ geprüft. Zeilenumbrüche in SSID, Passwort, Freigabename, `rnsConnect` usw. landeten unverändert in hostapd-, Samba- und Reticulum-Konfigurationen (Einschleusen eigener Direktiven, z. B. Samba `root preexec`); `smbUser` „root“, leeres Admin-Passwort und Systemordner als Freigabe waren möglich. | `valid()` prüft jeden Schlüssel: keine Steuerzeichen, SSID 1–32 Byte, WPA 8–63, Admin ≥ 8, gültige Benutzer-/Freigabe-/Schnittstellennamen, privates IPv4, Präfix 16–30, keine Systemordner. Test `SettingsValidationTest`. |
| 2 | mittel | Linux + Android Web | Abmelden löschte nur das Cookie im Browser; das Token blieb auf dem Server gültig (bei Linux 7 Tage). | Token wird beim Abmelden serverseitig gelöscht. Tests `test_logout_invalidates_token`, `WebGuiTest`. |
| 3 | mittel | Android Web | Nach einem Passwortwechsel blieben bestehende Web-Sitzungen angemeldet. | Setter von `credentials` leert alle Sitzungen. Test in `WebGuiTest`. |
| 4 | mittel | Android `MeshService` | Ein Fehler beim Python-/Reticulum-Start war eine nicht abgefangene Ausnahme im Thread: Absturz des `:mesh`-Prozesses, den Android wegen der Bindung immer wieder neu startet (Absturzschleife). | Start in `try/catch`, Fehler ins Android-Log. |
| 5 | niedrig | `mesh.py` | Gesendete Nachrichten wurden erst nach `handle_outbound` gespeichert; eine sehr schnelle Zustellbestätigung fand den Eintrag nicht, der Status blieb „wird gesendet“. | Eigene ID, Eintrag vor dem Senden. (Früher selbst packen ging nicht: der Router fügt Stamp und Ticket vor dem Packen ein.) |
| 6 | niedrig | Linux `settings.py` | `rnsTcpPort = 0` („aus“, laut GUI) wurde als ungültiger Port verworfen. | 0 ist für `rnsTcpPort` erlaubt. |
| 7 | niedrig | Android Web | Passwortvergleich mit `==` (zeitabhängig). | `MessageDigest.isEqual`. |
| 8 | niedrig | Tests | `UiTest` nutzte die echten Netzwerkschnittstellen der Build-Maschine; deren Adressen wären in Screenshots gelandet. | Feste Test-Schnittstellen (`Interfaces.fake`). |

## Bewusst so belassen (Hinweise)

| Bereich | Hinweis |
|---|---|
| Linux Admin-Rolle | Der Web-Admin kann Pakete installieren (Update) und den Freigabeordner wählen – er ist praktisch root. Deshalb ein eigenes, zufälliges Admin-Passwort (≥ 8 Zeichen) und keine Admin-Funktionen auf Android. |
| Kein HTTPS | Web-GUI und API laufen über HTTP. Im PocketAP-WLAN schützt WPA2 die Funkstrecke; über Ethernet/USB nur in vertrauenswürdigen Netzen anbieten (Standard: Ethernet aus). |
| Login-Bremse | Falsche Passwörter warten 1 s pro Anfrage, parallele Versuche sind möglich. Bei zufälligen Passwörtern ausreichend; eine Sperre nach X Versuchen wäre eine Erweiterung. |
| Reticulum-Neustart | Linux startet bei Reticulum-Änderungen den ganzen Dienst neu (kurze WLAN-Unterbrechung), weil Reticulum sich im selben Prozess nicht neu starten lässt. Android löst das mit dem eigenen Prozess `:mesh`. |
| Eingaben in der App | Jede Änderung am Anzeigenamen startet den Knoten nach ca. 2–4 s neu (Entprellung über zwei Runden). |
| Fehleranzeige Mesh | Scheitert der Python-Start, bleibt der Mesh-Tab auf „Startet …“; der Grund steht nur im Android-Log. |
| APK-Grösse | Python für drei ABIs vergrössert die APK um rund 40 MB. ABI-Splits würden das senken, erschweren aber das Selbst-Update mit einer einzigen Datei. |
| Android TCP-Port 4242 | Ohne Access Point lauscht Reticulum-TCP auf allen Netzen (Reticulum ist Ende-zu-Ende verschlüsselt). |

## Positiv

- Klare Trennung: Systembefehle hinter `Runner` (Linux) – die gleiche Logik läuft echt, im Test und in der Demo.
- Pfadauflösung über `realpath`/`canonicalFile` mit Präfixprüfung, Downloads immer als Anhang, CSP ohne fremde Quellen.
- Mutierende Anfragen nur mit `X-PocketAP`-Header und `SameSite=Strict`-Cookie.
- Updates und mitgelieferte Wheels mit festen SHA-256-Summen.
- Gute Testabdeckung: 23 Linux-Tests inkl. echter Mesh-Integration, Android-Unit-, SMB-, IPv6-, Web- und UI-Tests.
