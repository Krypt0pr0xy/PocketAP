// English for the web GUI: the pages are written in German; after each render the visible texts (and titles,
// placeholders) are looked up here. Whole texts first, then known parts of longer texts.
const KEY = "pa.lang";
export const lang = () => localStorage.getItem(KEY) || "de";
export function setLang(l) { localStorage.setItem(KEY, l); document.documentElement.lang = l; }

const D = {
  // navigation and page titles
  "Start": "Home", "Netzwerk": "Network", "Geräte": "Devices", "Mehr": "More", "Dateien": "Files", "Sicherheit": "Security",
  "Mesh": "Mesh", "Speedtest": "Speed test", "Hardware": "Hardware", "Log": "Log", "Einrichtung": "Setup", "Unterwegs": "Travel",
  "Regeln": "Rules", "System": "System", "Zurück": "Back", "Einstellungen": "Settings",
  "Status, WLAN und Zugriff": "Status, Wi-Fi and access", "Woher kommt das Internet, wo hängen die Geräte": "Where the internet comes from, where devices connect",
  "Alle Geräte in den Netzen von PocketAP": "All devices in PocketAP's networks", "Gemeinsame Freigabe": "Shared folder",
  "Blocking, Benutzer und Zugriff": "Blocking, users and access", "Reticulum und LXMF-Chat": "Reticulum and LXMF chat",
  "Wie schnell ist WLAN, Kabel und Internet": "How fast are Wi-Fi, cable and internet", "Prozessor, Temperatur, Speicher, WLAN-Stick, Strom": "CPU, temperature, memory, Wi-Fi stick, power",
  "DNS-Anfragen und Ereignisse": "DNS queries and events", "Dateien, Sicherheit, Unterwegs, Regeln, System und Log": "Files, security, travel, rules, system and log",
  "Login-Seite, Uhrzeit, bekannte WLANs, VPN, Fernzugriff": "Login page, clock, known Wi-Fis, VPN, remote access",
  "Gäste-WLAN, Geräte sperren, Daten, DNS, Ports, Tor": "Guest Wi-Fi, block devices, data, DNS, ports, Tor",
  "HTTPS, Sicherung, LEDs, Knopf, Benachrichtigungen, Sprache": "HTTPS, backup, LEDs, button, notifications, language",
  "Standort einrichten – PocketAP schlägt alles vor": "Set up a location – PocketAP suggests everything",
  // status
  "Aktiv": "Running", "Gestoppt": "Stopped", "Startet …": "Starting …", "Fehler": "Error", "Status": "Status", "Starten": "Start", "Stoppen": "Stop",
  "Neustart läuft …": "Restarting …", "Offline-Modus: Dateiaustausch und Mesh funktionieren trotzdem.": "Offline mode: file sharing and mesh still work.",
  "Lade …": "Loading …", "PocketAP nicht erreichbar": "PocketAP not reachable", "Internet:": "Internet:",
  // common
  "Abbrechen": "Cancel", "Löschen": "Delete", "Speichern": "Save", "Hinzufügen": "Add", "Schließen": "Close", "Übernehmen": "Apply", "Verwerfen": "Discard",
  "Installieren": "Install", "installiert": "installed", "Passwort": "Password", "Benutzer": "Users", "Name": "Name", "Netz": "Network", "Gerät": "Device",
  "Kopieren": "Copy", "Neu suchen": "Search again", "Neu prüfen": "Check again", "Jetzt prüfen": "Check now", "Suche …": "Searching …", "aus": "off", "an": "on",
  "Ungültiger Wert": "Invalid value", "nicht eingesteckt": "not plugged in", "mit Passwort": "with password", "offen": "open", "online": "online", "gesperrt": "blocked",
  "Heute": "Today", "Dieser Monat": "This month", "Zustand": "State", "Adresse": "Address", "Art": "Type", "Anbieter": "Provider", "Gerade": "Now",
  "Verbunden": "Connected", "Verbindet …": "Connecting …", "Aus": "Off", "Automatisch": "Automatic", "Wird geprüft …": "Checking …",
  // home
  "Geräte im WLAN": "Devices on Wi-Fi", "WLAN beitreten": "Join Wi-Fi", "Mit der Kamera scannen": "Scan with the camera", "Zugriff über": "Access via",
  "Web-GUI und Dateien (Browser)": "Web GUI and files (browser)", "Verbundene Geräte": "Connected devices", "Läuft seit": "Running since",
  // network page
  "Internet kommt von": "Internet comes from", "Geräte hängen an": "Devices connect to", "Nicht zugeordnet": "Not assigned", "Anschlüsse": "Ports",
  "Anschluss antippen, um festzulegen, wofür er dient.": "Tap a port to choose what it is for.", "Kein Internet – Offline-Betrieb": "No internet – offline operation",
  "Noch kein Netz für Geräte": "No network for devices yet", "leitet weiter": "forwarding", "offline": "offline",
  "– wofür?": "– what for?", "Eigenes WLAN": "Own Wi-Fi", "Mit WLAN verbinden": "Join a Wi-Fi", "Internet holen": "Get internet", "Eigenes Netz": "Own network",
  "Handys und Laptops verbinden sich": "Phones and laptops connect", "Internet aus einem fremden WLAN": "Internet from another Wi-Fi",
  "PocketAP lässt ihn in Ruhe": "PocketAP leaves it alone", "PocketAP entscheidet": "PocketAP decides", "Geräte bekommen Adresse + Internet": "Devices get an address + internet",
  "WLAN-Name": "Wi-Fi name", "Passwort (leer = offen)": "Password (empty = open)", "WLANs suchen": "Search Wi-Fis", "Technische Details": "Technical details",
  "Treiber": "Driver", "Geschwindigkeit": "Speed", "Signal": "Signal", "Nur Dienste": "Services only", "Angeschlossene USB-Geräte": "Connected USB devices",
  "Übernehmen startet PocketAP neu": "Apply restarts PocketAP", "Änderung": "change", "Änderungen": "changes", "Keine": "None",
  "MAC-Adresse am Uplink": "MAC address on the uplink", "Zufällig, fest pro WLAN (Privatsphäre)": "Random, fixed per Wi-Fi (privacy)",
  "Eigene / von einem Gerät übernehmen": "Own / copy from a device", "Hotel erlaubt nur ein Gerät? MAC des Laptops übernehmen, der schon angemeldet ist.": "Hotel allows only one device? Copy the MAC of the laptop that is already logged in.",
  "Netz (Adresse von PocketAP)": "Network (address of PocketAP)", "Dieser Stick kann kein eigenes WLAN aufspannen.": "This stick cannot create its own Wi-Fi.",
  "Standort": "Location", "Assistent": "Assistant", "+ Neuer Standort": "+ New location", "Automatisch wiedererkennen": "Recognise automatically",
  // devices
  "Geräte erkennen": "Discover devices", "Liste": "List", "Karte": "Map", "Alle Geräte": "All devices", "Offene Ports": "Open ports", "Hersteller": "Vendor",
  "Gefunden über": "Found by", "Tipp: Ein Gerät in der Karte oder Liste antippen für Details.": "Tip: tap a device in the map or list for details.",
  // files
  "Neuer Ordner": "New folder", "Hochladen": "Upload", "Ordner": "Folder", "Upload läuft …": "Uploading …",
  "Noch keine Dateien. Lade welche hoch oder kopiere sie per SMB in die Freigabe.": "No files yet. Upload some or copy them into the share via SMB.",
  // security
  "Werbe- & Tracker-Blocking": "Ad & tracker blocking", "Domain-Blocking aktiv": "Domain blocking on", "Eingebaute Liste verwenden": "Use the built-in list",
  "Liste übernehmen": "Apply list", "Benutzer anlegen": "Create user", "Noch keine Benutzer.": "No users yet.", "nur Chat": "chat only",
  "Für alle Geräte im PocketAP-WLAN (DNS)": "For all devices on the PocketAP Wi-Fi (DNS)",
  // settings dialog / AP card
  "Design": "Theme", "Nach Updates suchen": "Check for updates", "Automatisch aktualisieren": "Update automatically", "Abmelden": "Log out",
  "Access-Point-Einstellungen": "Access point settings", "Eigenes WLAN (Access Point)": "Own Wi-Fi (access point)", "Ohne AP: Dienste nur über USB/Ethernet": "Without AP: services only via USB/Ethernet",
  "Netzwerkname (SSID)": "Network name (SSID)", "WLAN-Passwort (min. 8 Zeichen)": "Wi-Fi password (min. 8 characters)", "Land (Funkregeln)": "Country (radio rules)",
  "5 GHz verwenden": "Use 5 GHz", "Schneller, aber nicht jedes Gerät unterstützt es": "Faster, but not every device supports it",
  "Internet teilen (NAT)": "Share internet (NAT)", "IPv6 im WLAN": "IPv6 on Wi-Fi", "Notfall-WLAN": "Rescue Wi-Fi", "Verschlüsselung": "Encryption",
  "WPA2 (alle Geräte)": "WPA2 (all devices)", "WPA2 + WPA3 (empfohlen, falls der Stick WPA3 kann)": "WPA2 + WPA3 (recommended if the stick supports WPA3)",
  "Nur WPA3 (modern, alte Geräte draussen)": "WPA3 only (modern, old devices excluded)", "WLAN-Name verstecken": "Hide Wi-Fi name",
  "Geräte müssen den Namen kennen (QR-Code geht weiter)": "Devices must know the name (QR code still works)",
  // travel
  "Internet": "Internet", "Uplink": "Uplink", "Geprüft vor": "Checked", "Internet erreichbar": "Internet reachable", "Login-Seite wartet": "Login page waiting", "Kein Internet": "No internet",
  "Kabel vor WLAN vor Mobilfunk": "Cable before Wi-Fi before mobile", "Mehrere Uplinks: Ethernet zuerst, dann WLAN, dann Handy per USB oder LTE-Stick": "Several uplinks: Ethernet first, then Wi-Fi, then phone via USB or LTE stick",
  "Das WLAN verlangt eine Anmeldung": "The Wi-Fi wants you to log in", "Login-Seite öffnen": "Open login page",
  "Hotel- oder Flughafen-WLAN: öffne die Login-Seite, melde dich an – danach haben alle Geräte Internet.": "Hotel or airport Wi-Fi: open the login page and log in – then all devices have internet.",
  "Verbunden, aber das Internet antwortet nicht": "Connected, but the internet does not answer", "Prüfe Internet …": "Checking internet …",
  "Uhrzeit": "Clock", "Uhrzeit von PocketAP": "Time on PocketAP", "Abgleich": "Sync", "NTP synchron": "NTP synchronised", "NTP nicht synchron": "NTP not synchronised",
  "Zeitzone": "Time zone", "Zeit von diesem Gerät übernehmen": "Take the time from this device", "Uhrzeit gestellt": "Clock set", "Uhrzeit von PocketAP gestellt": "PocketAP's clock set",
  "Uhrzeit stimmt schon (oder NTP ist synchron)": "The clock is already right (or NTP is synchronised)",
  "Boards ohne Uhr-Batterie (BeagleBone) holen die Zeit per NTP, sonst aus dem Internet oder von deinem Browser – ohne richtige Zeit scheitern HTTPS, VPN und Updates.": "Boards without a clock battery (BeagleBone) get the time via NTP, otherwise from the internet or your browser – without the right time HTTPS, VPN and updates fail.",
  "Bekannte WLANs": "Known Wi-Fis", "Noch keine.": "None yet.", "WLAN-Name": "Wi-Fi name", "Passwort (leer = offen)": "Password (empty = open)", "Nach oben": "Move up", "Entfernen": "Remove",
  "Für „Mit WLAN verbinden“: Ist das WLAN weg oder ohne Internet, nimmt PocketAP das nächste bekannte WLAN in Reichweite (Reihenfolge = Vorrang). Neue WLANs kommen von selbst dazu.": "For “Join a Wi-Fi”: if the Wi-Fi is gone or has no internet, PocketAP takes the next known Wi-Fi in range (order = priority). New Wi-Fis are added by themselves.",
  "VPN": "VPN", "VPN für alle Geräte": "VPN for all devices", "Der ganze Verkehr der Geräte geht verschlüsselt durch das VPN": "All traffic of the devices goes encrypted through the VPN",
  "Kill-Switch": "Kill switch", "Ohne VPN kein Internet – nichts geht ungeschützt raus (offen, solange eine Login-Seite wartet)": "No VPN, no internet – nothing leaves unprotected (open while a login page waits)",
  "Konfiguration vorhanden": "Configuration present", "Noch keine Konfiguration": "No configuration yet", "Letzter Handshake": "Last handshake",
  "Benutzer (falls verlangt)": "User (if required)", "Befehle in der Datei (PostUp, up, script-security …) werden entfernt. DNS läuft mit VPN ebenfalls durch den Tunnel.": "Commands in the file (PostUp, up, script-security …) are removed. With the VPN, DNS goes through the tunnel too.",
  "Fernzugriff": "Remote access", "Von unterwegs auf PocketAP (und die Geräte dahinter) zugreifen, ohne Ports zu öffnen.": "Reach PocketAP (and the devices behind it) from anywhere without opening ports.",
  "PocketAP meldet seine Netze als Routen an": "PocketAP announces its networks as routes", "Bei Tailscale anmelden": "Log in to Tailscale", "Auth-Key (optional, sonst Login-Link)": "Auth key (optional, otherwise login link)",
  "ZeroTier-Netzwerk-ID (16 Zeichen, leer = keins)": "ZeroTier network ID (16 characters, empty = none)",
  // rules
  "Gäste": "Guests", "Gäste-WLAN": "Guest Wi-Fi", "Netz der Gäste": "Guest network", "Passwort (min. 8 Zeichen)": "Password (min. 8 characters)",
  "Zweites WLAN nur mit Internet: kein Zugriff auf Dateien, Web-GUI und deine Geräte; Gäste sehen sich nicht": "Second Wi-Fi with internet only: no access to files, web GUI and your devices; guests do not see each other",
  "Geräte im eigenen WLAN trennen": "Isolate devices on the own Wi-Fi", "Geräte sehen sich gegenseitig nicht (Hotelzimmer mit Fremden)": "Devices do not see each other (hotel room with strangers)",
  "Geräte sperren": "Block devices", "Keine Geräte verbunden.": "No devices connected.", "Ohne Internet von": "No internet from", "bis": "to", "Limit/Tag": "Limit/day", "Regel löschen": "Delete rule",
  "Einzelne Geräte vom Internet trennen, zu bestimmten Zeiten (z. B. 20:00–07:00) oder ab einem Tageslimit. Das Gerät bleibt im WLAN.": "Cut single devices off the internet, at certain times (e.g. 20:00–07:00) or from a daily limit. The device stays on the Wi-Fi.",
  "Internet sperren": "Block internet", "Datenverbrauch": "Data usage", "Warnung ab (MB pro Monat, 0 = aus)": "Warn from (MB per month, 0 = off)", "Verbrauch pro Gerät messen": "Measure usage per device",
  "Braucht Zähler in der Firewall: die schnelle Weiterleitung ist dann aus. Bei einem Tageslimit automatisch an": "Needs counters in the firewall: the fast path is then off. On automatically with a daily limit",
  "DNS": "DNS", "Namensauflösung": "Name resolution", "Automatisch (vom Uplink / VPN)": "Automatic (from the uplink / VPN)", "Eigene DNS-Server": "Own DNS servers",
  "Verschlüsselt (DNS über TLS)": "Encrypted (DNS over TLS)", "DNS erzwingen": "Force DNS", "vom Uplink": "from the uplink", "eigene Server": "own servers",
  "verschlüsselt (DNS über TLS)": "encrypted (DNS over TLS)", "durch das VPN": "through the VPN", "vom Uplink (Login-Seite)": "from the uplink (login page)",
  "Geräte mit eigenem DNS-Server werden zu PocketAP umgeleitet – der Werbeblocker lässt sich nicht umgehen": "Devices with their own DNS server are sent to PocketAP – the ad blocker cannot be bypassed",
  "Solange eine Login-Seite wartet, nutzt PocketAP kurz das DNS des WLANs, sonst lädt die Login-Seite nicht.": "While a login page waits, PocketAP briefly uses the Wi-Fi's DNS, otherwise the login page would not load.",
  "Port-Weiterleitung": "Port forwarding", "Port aussen": "Outside port", "Gerät (IP)": "Device (IP)", "Port innen": "Inside port",
  "Verbindungen von aussen (Uplink) an ein Gerät im PocketAP-Netz, z. B. Spielkonsole oder Server. Im Hotel-WLAN meist wirkungslos.": "Connections from outside (uplink) to a device in the PocketAP network, e.g. game console or server. Usually useless on hotel Wi-Fi.",
  "UPnP / NAT-PMP": "UPnP / NAT-PMP", "Geräte (Konsolen) öffnen ihre Ports selbst – nur aus den eigenen Netzen, Ports ab 1024": "Devices (consoles) open their ports themselves – only from the own networks, ports from 1024",
  "Datenverkehr": "Traffic", "Videocalls flüssig halten (QoS)": "Keep video calls smooth (QoS)", "Download in Mbit/s": "Download in Mbit/s", "Upload in Mbit/s": "Upload in Mbit/s",
  "Verteilt die Leitung fair, wenn jemand gross lädt (cake). Werte etwas unter dem Speedtest-Ergebnis eintragen": "Shares the line fairly when someone downloads a lot (cake). Enter values a bit below the speed test result",
  "Alle Geräte über Tor": "All devices through Tor", "Anonym surfen – Webseiten laden deutlich langsamer, IPv6 und UDP (ausser DNS) gehen dann nicht": "Browse anonymously – pages load much slower, IPv6 and UDP (except DNS) do not work then",
  // system
  "HTTPS": "HTTPS", "Port für HTTPS (0 = aus, Änderung startet neu)": "HTTPS port (0 = off, change restarts)", "Web-GUI über HTTPS öffnen": "Open web GUI over HTTPS",
  "Eigenes Zertifikat (der Browser warnt einmal). Fingerabdruck SHA-256:": "Own certificate (the browser warns once). SHA-256 fingerprint:",
  "Das Zertifikat entsteht auf dem Gerät selbst und verlässt es nie.": "The certificate is made on the device itself and never leaves it.",
  "Sicherung": "Backup", "Sicherung herunterladen": "Download backup", "Sicherung einspielen": "Restore backup", "Werkseinstellungen": "Factory reset", "Zurücksetzen": "Reset",
  "Alle Einstellungen, Benutzer und VPN-Dateien als Datei – zum Umziehen auf ein anderes Gerät. Enthält Passwörter: gut aufbewahren.": "All settings, users and VPN files as one file – to move to another device. Contains passwords: keep it safe.",
  "Alles zurück auf Anfang, neue WLAN- und Freigabe-Passwörter. Das Admin-Passwort bleibt.": "Everything back to the start, new Wi-Fi and share passwords. The admin password stays.",
  "Alle Einstellungen zurücksetzen? Neue WLAN-Passwörter – das Admin-Passwort bleibt.": "Reset all settings? New Wi-Fi passwords – the admin password stays.",
  "Zurückgesetzt – PocketAP startet neu": "Reset – PocketAP restarts",
  "LEDs und Knopf": "LEDs and button", "Status auf den LEDs": "Status on the LEDs",
  "USR1 Internet (blinkt: Login-Seite) · USR2 eigenes WLAN (blinkt: Notfall-WLAN) · USR3 VPN": "USR1 internet (blinks: login page) · USR2 own Wi-Fi (blinks: rescue Wi-Fi) · USR3 VPN",
  "Keine Status-LEDs gefunden (BeagleBone: USR0–3)": "No status LEDs found (BeagleBone: USR0–3)", "Taster an GPIO (Chip:Leitung, z. B. 1:16 – leer = keiner)": "Push button on GPIO (chip:line, e.g. 1:16 – empty = none)",
  "Taster gegen Masse: kurz drücken = Notfall-WLAN sofort · 10 Sekunden = Netzwerk zurück auf automatisch.": "Button to ground: short press = rescue Wi-Fi now · 10 seconds = network back to automatic.",
  "Benachrichtigungen": "Notifications", "Test senden": "Send test", "Gesendet": "Sent",
  "Nachricht aufs Handy (App ntfy): Internet weg oder wieder da, Login-Seite, Datenlimit, Notfall-WLAN.": "Message to your phone (ntfy app): internet gone or back, login page, data limit, rescue Wi-Fi.",
  "Zusatzprogramme": "Extra programs", "Installiert über apt (braucht Internet).": "Installed with apt (needs internet).", "Sprache": "Language",
  "braucht das Programm": "needs the program", "Wird installiert …": "Installing …",
  // speed / hardware
  "Dieses Gerät ↔ PocketAP": "This device ↔ PocketAP", "Internet von PocketAP": "Internet of PocketAP", "Antwortzeit": "Latency", "Test starten": "Start test",
  "Prozessor": "Processor", "Arbeitsspeicher": "Memory", "Speicherplatz": "Storage", "Temperatur": "Temperature", "Auslastung": "Usage", "Takt": "Clock speed", "Laufzeit": "Uptime",
  "Modell": "Model", "Strom": "Power", "Akku": "Battery",
  "Ethernet – wofür soll er dienen?": "Ethernet – what is it for?", "WLAN – wofür soll er dienen?": "Wi-Fi – what is it for?", "Eigenes Subnetz": "Own subnet", "Ignorieren": "Ignore",
  "kein Kabel": "no cable", "verbunden": "connected", "getrennt": "disconnected", "aus": "off", "PC-Netz": "PC network",
  "Wird am Router erkannt": "Recognised at the router", "Name der Freigabe": "Share name", "Über Ethernet anbieten": "Offer over Ethernet", "Über USB anbieten": "Offer over USB",
  "USB-Gadget (BeagleBone) und USB-Tethering": "USB gadget (BeagleBone) and USB tethering", "DNS über TLS": "DNS over TLS",
  "Nur in vertrauenswürdigen Netzen einschalten": "Only turn on in trusted networks", "Sonst darf jeder im WLAN die Dateien sehen": "Otherwise anyone in the Wi-Fi may see the files",
  "Anmeldung für Dateien verlangen": "Require login for files", "RTL-SDR-Stick im Netz freigeben": "Share the RTL-SDR stick on the network",
  "Andere Geräte können nichts ändern/löschen": "Other devices cannot change or delete anything",
  "Eigenes IPv6-Netz mit Router Advertisements und NAT66": "Own IPv6 network with router advertisements and NAT66",
  "Suche nach Ports und Geräten …": "Looking for ports and devices …",
  "Internet wird per NAT geteilt – auf den Geräten ist nichts einzustellen.": "Internet is shared with NAT – nothing to set up on the devices.",
  "Sendeleistung in dBm (0 = automatisch, weniger = reicht nur bis zur Zimmertür)": "Transmit power in dBm (0 = automatic, less = only reaches the room door)",
  "Gesperrte Domains und alle Subdomains liefern 0.0.0.0. Geräte mit „DNS über HTTPS“ umgehen den Filter.": "Blocked domains and all subdomains return 0.0.0.0. Devices using “DNS over HTTPS” bypass the filter.",
  "Ist das fremde WLAN 3 Minuten nicht erreichbar und läuft kein eigenes WLAN, öffnet der WLAN-Stick das eigene WLAN – so bleibt PocketAP immer erreichbar": "If the other Wi-Fi is unreachable for 3 minutes and no own Wi-Fi runs, the Wi-Fi stick opens the own Wi-Fi – so PocketAP stays reachable",
  "PocketAP selbst lädt von einem öffentlichen Testserver (Cloudflare). Zeigt, was der Internet-Anschluss hergibt.": "PocketAP itself downloads from a public test server (Cloudflare). Shows what the internet connection delivers.",
  "Ein Gerät steht hier, aber nicht oben? Dann fehlt der Treiber oder die Firmware. Fehlt es auch hier, bekommt es keinen Strom oder ist nicht eingesteckt.": "A device is listed here but not above? Then the driver or firmware is missing. Missing here too? Then it gets no power or is not plugged in.",
  "• Beim Stop werden AP, NAT, Firewall-Regeln und Netzwerk-Einstellungen zurückgesetzt.": "• On stop, AP, NAT, firewall rules and network settings are reset.",
  "• Das Web-GUI verlangt das Admin-Passwort, Dateien das Freigabe-Passwort.": "• The web GUI asks for the admin password, files for the share password.",
  "• Benutzerkonten sehen nur die Freigabe und ihre eigenen Mesh-Chats.": "• User accounts only see the share and their own mesh chats.",
  "• rtl_tcp und Reticulum-TCP sind nur aus den PocketAP-Netzen erreichbar, nicht vom Uplink.": "• rtl_tcp and Reticulum TCP are only reachable from the PocketAP networks, not from the uplink.",
  ".conf-Datei hochladen": ".conf upload",
  "Anzeigename (optional, auch im Mesh)": "Display name (optional, also in the mesh)",
  "Beim Systemstart automatisch starten": "Start automatically at boot",
  "Benutzername (a–z, 0–9, _ -)": "User name (a–z, 0–9, _ -)",
  "DNS-Anfragen": "DNS queries",
  "DNS-Filter für dieses Handy": "DNS filter for this phone",
  "DNS-Filter-VPN": "DNS filter VPN",
  "Dienste": "Services",
  "Ereignisse": "Events",
  "Herunterladen": "Download",
  "Unbekannt": "Unknown",
  "Nachbar": "Neighbour",
  "Eigene Sperrliste (eine Domain pro Zeile, hosts-Format ok)": "Own block list (one domain per line, hosts format ok)",
  "Freigegebener Ordner": "Shared folder",
  "Gastzugang SMB (ohne Passwort)": "SMB guest access (no password)",
  "IP des Geräts": "IP of the device",
  "Internet messen": "Measure internet",
  "Nur lesen": "Read only",
  "Noch keine Anfragen.": "No queries yet.",
  "Port des Web-GUI": "Web GUI port",
  "Lokales VPN, filtert DNS-Anfragen aller Apps. Endet automatisch beim Schliessen.": "Local VPN, filters DNS queries of all apps. Ends automatically when closed.",
  "SMB (Windows, macOS, Linux, Dateimanager)": "SMB (Windows, macOS, Linux, file manager)",
  "SMB-Freigabe": "SMB share",
  "SMB-Sitzungen": "SMB sessions",
  "Windows-Explorer": "Windows Explorer",
  "Stick per USB anstecken · Port 1234": "Plug the stick in over USB · port 1234",
  "Suche nach Anschlüssen und Geräten …": "Looking for ports and devices …",
  "USB-Direkt (Micro-USB zum PC)": "USB direct (micro-USB to PC)",
  "Uplink: Ethernet, WLAN-Client oder LTE-Stick": "Uplink: Ethernet, Wi-Fi client or LTE stick",
  "WLAN-Schnittstelle (oder unter „Anschlüsse“ zuordnen)": "Wi-Fi interface (or assign under “Ports”)",
  "Web-GUI (IPv6)": "Web GUI (IPv6)",
  "Zugang per WLAN-Access-Point": "Access via Wi-Fi access point",
  "ntfy-Adresse (z. B. https://ntfy.sh/mein-geheimes-thema)": "ntfy address (e.g. https://ntfy.sh/my-secret-topic)",
  "„Privates DNS“ in den Android-Einstellungen umgeht den Filter. Es wird keine Systemeinstellung verändert.": "“Private DNS” in the Android settings bypasses the filter. No system setting is changed.",
  "• Beim Stoppen werden AP, NAT, Firewall-Regeln und Netzwerk-Einstellungen zurückgesetzt.": "• On stop, AP, NAT, firewall rules and network settings are reset.",
  "Misst die Strecke zwischen diesem Handy/PC und PocketAP – also WLAN oder Kabel, ohne Internet. Für den Wert „durch den AP“ ist das die entscheidende Zahl.": "Measures the path between this phone/PC and PocketAP – Wi-Fi or cable, without internet. For the value “through the AP” this is the number that counts.",
  "Jeder Benutzer meldet sich mit eigenem Namen und Passwort an, sieht die gemeinsame Freigabe und hat eine eigene LXMF-Adresse mit eigenen Chats · gilt auch für SMB. Der Admin heisst „admin“.": "Every user logs in with their own name and password, sees the common share and has their own LXMF address with their own chats · also for SMB. The admin is called “admin”.",
  "Alt": "Old",
  "Deutsch": "Deutsch",
  "aktiv": "active",
  "Netzwerk-Sicherheit": "Network security",
  "Was du brauchst": "What you need",
  "nötig": "needed",
  "empfohlen": "recommended",
  "optional": "optional",
  "nicht nötig": "not needed",
  "Verschlüsseltes DNS": "Encrypted DNS",
  "Im fremden Netz sperren": "Block in foreign networks",
  "Einschalten": "Turn on",
  "Sperren": "Block",
  "Ansehen": "Show",
  "Gering": "Low",
  "Mittel": "Medium",
  "Hoch": "High",
  "Sehr hoch": "Very high",
  "bekannt": "known",
  "Prüft …": "Checking …",
  "Noch nicht geprüft.": "Not checked yet.",
  "Kein fremdes Netz verbunden – nichts zu prüfen.": "No foreign network connected – nothing to check.",
  "Bekanntes oder gut geschütztes Netz – normal surfen.": "Known or well protected network – browse normally.",
  "Fremdes Netz: Betreiber und andere Gäste mit dem Passwort können Verkehr sehen, der nicht verschlüsselt ist.": "Foreign network: the operator and other guests with the password can see traffic that is not encrypted.",
  "Offenes oder schwach geschütztes Netz: jeder in Reichweite kann mitlesen – nur mit VPN nutzen.": "Open or weakly protected network: anyone in range can read along – only use it with a VPN.",
  "Anzeichen für einen Angriff oder Manipulation im Netz – meiden oder nur mit VPN und Kill-Switch, keine Anmeldungen.": "Signs of an attack or manipulation in the network – avoid it, or only with VPN and kill switch, no logins.",
  "Verschlüsselt den ganzen Verkehr der Geräte bis zum VPN-Server – schützt vor Mitlesen im WLAN, gefälschtem DNS und ARP-Angriffen.": "Encrypts all traffic of the devices up to the VPN server – protects against eavesdropping on the Wi-Fi, fake DNS and ARP attacks.",
  "Fällt das VPN aus, geht nichts ungeschützt ins Netz.": "If the VPN fails, nothing goes out unprotected.",
  "Namensauflösung verschlüsselt (DNS über TLS) – das Netz sieht nicht, welche Seiten aufgerufen werden, und kann sie nicht umleiten.": "Name lookups encrypted (DNS over TLS) – the network does not see which sites are opened and cannot redirect them.",
  "Web-GUI und Dateien von PocketAP aus dem fremden Netz sperren.": "Block PocketAP's web GUI and files from the foreign network.",
  "Nur für Anonymität: Webseiten und VPN-Anbieter sehen nicht, wer du bist. Gegen ein unsicheres WLAN reicht ein VPN; Tor ist deutlich langsamer.": "Only for anonymity: websites and VPN providers do not see who you are. Against an unsafe Wi-Fi a VPN is enough; Tor is much slower.",
  "PocketAP aus dem fremden Netz sperren (Web-GUI, HTTPS, Dateien)": "Block PocketAP from the foreign network (web GUI, HTTPS, files)",
  "Automatisch (offenes WLAN, Login-Seite, unbekannter Standort)": "Automatic (open Wi-Fi, login page, unknown location)",
  "Immer sperren": "Always block",
  "Nie sperren": "Never block",
  "Router unverändert": "Router unchanged",
  "DNS echt": "DNS genuine",
  "HTTPS echt": "HTTPS genuine",
  "DNS manipuliert": "DNS manipulated",
  "DNS auffällig": "DNS suspicious",
  "HTTPS wird abgefangen": "HTTPS is intercepted",
  "HTTPS nicht prüfbar": "HTTPS cannot be checked",
  "Möglicher Fake-Hotspot": "Possible fake hotspot",
  "Router-Adresse hat sich geändert": "Router address changed",
  "Router-Adresse doppelt": "Router address shared",
  "Mehrere IPv6-Router": "Several IPv6 routers",
  "PocketAP aus diesem Netz erreichbar": "PocketAP reachable from this network",
  "PocketAP im fremden Netz gesperrt": "PocketAP blocked in the foreign network",
  "Kein Funk – niemand liest aus der Luft mit.": "No radio – nobody listens in over the air.",
  "VPN aktiv": "VPN on",
  "Bekannter Standort – so gewollt (z. B. Web-GUI vom PC daheim).": "Known location – intended (e.g. web GUI from the PC at home).",
  "Unter „Unterwegs“ steht, was passiert ist und was hilft (z. B. VPN).": "“Travel” shows what happened and what helps (e.g. VPN).",
  "erst VPN-Datei hochladen": "upload a VPN file first",
  "Eingeschaltet – neu prüfen, sobald es läuft": "Turned on – check again once it runs",
  "Passwort falsch": "Wrong password",
  "Betriebsart": "Operating mode", "WLAN → USB": "Wi-Fi → USB", "Jeder Anschluss mit seiner Rolle": "Each port with its own role",
  "Stick oder Handy holt Internet für den PC": "A Wi-Fi stick or phone gets internet for the PC on the USB cable", "Strom sparen": "Save power",
  "Verbinden": "Connect", "Umschalten": "Switch", "Bekannte WLANs (oben = Vorrang)": "Known Wi-Fis (top = priority)",
  "Jetzt anmelden": "Log in now", "Anmeldeseite öffnen": "Open login page", "Einen Moment …": "One moment …", "Neu prüfen": "Check again", "Adresse kopieren": "Copy address",
  "Öffne http://neverssl.com und bestätige dort die Nutzung. Danach hast du Internet.": "Open http://neverssl.com and accept the terms there. Then you have internet.",
  "Dieser Computer übernimmt gerade die Verbindung von PocketAP (bis zu 1 Minute), dann öffnet sich die Seite.": "This computer is taking over the connection of PocketAP (up to 1 minute), then the page opens.",
  "Der Browser hat das Fenster blockiert – auf den Knopf klicken.": "The browser blocked the window – click the button.", "Anmeldung nötig": "login needed", "kein Internet": "no internet",
  "WLAN-Stick:": "Wi-Fi stick:", "kein Stick": "no stick", "Stick hängt – bitte neu einstecken": "Stick has crashed – please replug it", "kein WLAN gewählt": "no Wi-Fi chosen",
  "USB-Tethering am Handy einschalten": "Turn on USB tethering on the phone", "Android-Handy verbunden, online": "Android phone connected, online", "Handy als Internetquelle": "Phone as internet source",
  "LAN-Buchse gibt auch Internet weiter": "Network socket shares the internet too", "Reihenfolge der Internetquellen (fällt eine aus, übernimmt die nächste)": "Order of the internet sources (if one fails, the next takes over)",
  "iPhone entsperren und ‚Vertrauen‘ antippen": "Unlock the iPhone and tap ‘Trust’", "Persönlichen Hotspot einschalten": "Turn on Personal Hotspot", "iPhone verbunden, online": "iPhone connected, online",
  "iPhone-Unterstützung ist installiert.": "iPhone support is installed.",
  // login
  "Anmelden": "Log in", "Passwort vergessen? Auf dem Gerät:": "Forgot the password? On the device:",
};

const keys = Object.keys(D).filter(k => k.length >= 5).sort((a, b) => b.length - a.length);
const esc = k => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const re = new Map(keys.map(k => [k, new RegExp(`(?<![\\p{L}])${esc(k)}(?![\\p{L}])`, "gu")]));
// texts with numbers in them
const PAT = [
  [/^(\d+) Gerät\(e\) verbunden$/, "$1 device(s) connected"], [/^(\d+) Geräte?$/, "$1 devices"], [/^(\d+) Ports?$/, "$1 ports"],
  [/^vor (\d+) (s|min|h)$/, "$1 $2 ago"], [/^(\d+) Clients?$/, "$1 clients"], [/^(\d+) aktiv$/, "$1 active"], [/^frei (.+)$/, "$1 free"], [/^Ordner (.+)$/, "Folder $1"], [/^Freigabe: (.+)$/, "Share: $1"], [/^Anmeldung im WLAN ‚(.+)‘ nötig\.$/, "Login needed in the Wi-Fi ‘$1’."], [/^Anmeldung im WLAN nötig\.$/, "Login needed in the Wi-Fi."], [/^Risiko: (.+)$/, "Risk: $1"], [/^\(Stufe (\d) von 4\)$/, "(level $1 of 4)"], [/^Mit deinem Schutz: (.+)$/, "With your protection: $1"], [/^Unsicheres Netz – Risiko (.+)$/, "Unsafe network – risk $1"], [/^Kabel \((.+)\)$/, "Cable ($1)"], [/^Neuer Anschluss: (.+)$/, "New port: $1"],
];
// still German after a partial translation? then the whole text stays German instead of a mix
const GERMAN = /[äöüß]|\b(der|die|das|und|nicht|kein|keine|ein|eine|mit|für|von|auf|ist|wird|sind|oder|nur|sonst|dann|beim|zur|zum|im|hier|sich|auch|ihre?)\b/i;

function exact(t) {
  if (D[t]) return D[t];
  for (const [r, v] of PAT) if (r.test(t)) return t.replace(r, v);
  return null;
}

function tr(text) {
  const t = text.trim().replace(/\s+/g, " ");
  if (!t) return text;
  let v = exact(t);
  if (v === null && t.includes(" · ")) {
    const parts = t.split(" · ").map(p => exact(p) ?? p);
    if (!parts.some(p => GERMAN.test(p))) v = parts.join(" · ");
  }
  if (v === null) {
    let out = t;
    for (const k of keys) if (out.includes(k)) out = out.replace(re.get(k), D[k]);
    if (out !== t && !GERMAN.test(out)) v = out;
  }
  return v === null ? text : text.match(/^\s*/)[0] + v + text.match(/\s*$/)[0];
}

export function translate(root) {
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: n => n.parentElement?.closest("script,style,.mono,.v,textarea,.chatmsg,.msgtext") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  const nodes = [];
  while (w.nextNode()) nodes.push(w.currentNode);
  for (const n of nodes) { const v = tr(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; }
  for (const el of root.querySelectorAll("[title],[placeholder]")) {
    for (const a of ["title", "placeholder"]) { const v = el.getAttribute(a); if (v) { const x = tr(v); if (x !== v) el.setAttribute(a, x); } }
  }
}
