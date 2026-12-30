# Fitbit Aria 2: self-hosting the scale

Self-host the Fitbit Aria 2 scale by cutting it off from the Fitbit cloud and
serving it from a box we control. The protocol is under-documented and every
third-party write-up is a guess, so the rule for this project is **observe
first**: point the scale at a server we own, read the real bytes it sends, and
only then decide what to build. Nothing here is trusted until the scale has
sent it to us.

Plan written 14 Dec 2026. Checklist lives in [`TODO.md`](TODO.md) under
"Fitbit Aria 2".

## What we know so far

- **The fork.** [`BobMoron/helvetic`](https://github.com/BobMoron/helvetic) is
  the only active implementation (commits to Apr 2026). It replaces the Fitbit
  cloud for the Aria: a Django app that takes the scale's uploads over **plain
  HTTP on port 80** (the port is not configurable), stores weight/body-fat in
  SQLite, and has a web UI. It targets `aria.fitbit.com` and implements the
  Aria **protocol v3** (binary, little-endian, CRC-16-CCITT/xmodem).
- **Caveat.** The fork and every doc behind it describe the **original Aria**
  (GainMotion SoC). The Aria 2 is a different, newer device; whether it speaks
  the same v3 protocol is exactly what the observe phase has to confirm.
- **Observation tooling in the fork.** `testserver/` is a lightweight stand-in
  for the Fitbit cloud that decodes and logs raw measurements to stdout; that
  is the observe-first instrument. `testserver/scaleclient.py` simulates a scale
  so the DNS spoof can be validated end-to-end without the physical scale.
- **Gaps in the fork.** There is **no firmware endpoint**: the scale fetches
  firmware from `www.fitbit.com/scale/firmware/<version>`, and the fork's
  `urls.py` only has `/scale/register`, `/scale/upload` and `/scale/validate`.
  We must add a response that says "no update" (`0x03`) or the scale may try to
  download/update. See the fork's `firmware.md`.
- **TLS.** The original Aria uploads over plain HTTP, so interception is just
  DNS redirection + a plain HTTP server: no certificate work for the
  measurements. The leaked root CA ("4/12") only matters if the Aria 2 turns
  out to use HTTPS somewhere; confirm empirically, don't assume.

## Network state (14 Dec 2026)

Gateway `https://192.168.10.1`. Two VLANs: `home` (VLAN 1, `192.168.10.0/24`)
and `restricted` (VLAN 20, `192.168.20.0/24`), the latter isolated from home
with **no internet by default**. SSIDs (names redacted), all in one AP group:

| SSID | Network | Purpose |
|---|---|---|
| `<home-ssid>` | home (VLAN 1) | everyday Wi-Fi |
| `<restricted-ssid>` | restricted (VLAN 20) | TV / soundbar |
| **`<scale-ssid>`** | **restricted (VLAN 20)** | **the scale, created 14 Dec 2026** |

`<scale-ssid>` was created via the legacy controller API (WPA2-PSK); its PSK is stored as
`ARIA2_WIFI_PSK` in the secrets store. The scale will join it through its
own setup flow (temporary AP at `192.168.240.1`, configured with the curl
command the fork's registration page generates).

## Phases

Status 15 Dec 2026: **all infrastructure is up**: testserver stack deployed on
the EliteDesk and smoke-tested end-to-end, both DNS records live, firewall rule
created. The only thing left before phase 0 can produce an answer is the
physical scale itself.

### 0. Observe (no trust, read the bytes)

1. Stand up the fork's `testserver` (Docker: `docker build -t helvetictest
   testserver/`) on a host the scale can reach.
2. Redirect `aria.fitbit.com` (and `www.fitbit.com`) to that host by DNS (see
   "DNS" below).
3. Put the Aria 2 into setup mode and join it to `<scale-ssid>`.
4. Read what arrives: hostname(s), HTTP vs HTTPS, protocol version, and the
   exact registration / upload / firmware behaviour. The testserver decodes it
   to stdout; capture anything it does **not** decode.

### 1. Decide the serving stack

- If the Aria 2 speaks v3 over HTTP → run the full `BobMoron/helvetic` Django
  app for real.
- If not → the fork is small; adapt it (or the testserver) to whatever the
  scale actually does. Do not guess in advance.

### 2. Productionise

- Run the chosen stack on the chosen host, listening on port 80.
- **Fill the firmware gap:** answer the firmware request with "no update"
  (`0x03`) so the scale never reaches for Fitbit's servers.
- Keep `aria.fitbit.com` + `www.fitbit.com` redirected for good.
- Register the scale, create user profiles, confirm measurements land.

## DNS and routing (the wiring that makes it work): DONE 15 Dec 2026

The scale resolves `aria.fitbit.com` by DNS and the restricted VLAN has no
internet, so the name **must** be answered locally. Resolved: the gateway's own
static-DNS records do it, no dnsmasq needed.

- **Static DNS records** via the v2 API
  `POST /proxy/network/v2/api/site/default/static-dns` (the legacy `rest/`
  path returns `api.err.InvalidObject` for this resource): `aria.fitbit.com`
  and `www.fitbit.com`, both A → `192.168.10.10`. Verified
  authoritative from `dig @192.168.10.1` (`aa` flag, TTL 0). Right after
  creation a query can still return the stale upstream answer from before the
  record existed; a second query gets the local one.
- **Firewall rule** `Aria2: scale to testserver` via the integration API
  `/sites/<site>/firewall/policies`: whole `restricted` zone → `192.168.10.10`
  TCP 80 ALLOW, index 10001, ahead of the system `Isolated Networks` block
  (index 30002). `index` is not a creatable property; the controller assigns
  it. Not yet proven from a restricted client; the scale's first contact tests
  it. Restricted stays isolated from everything else.

**Host: the EliteDesk** (`192.168.10.10`): container host, on the UPS, the NAS
is being retired as a compute box. The `aria2-testserver` stack runs there:
Bottle/py2 testserver on host port 80 plus a python:3.12 recorder sidecar that
tails the spool into Mongo `aria2.exchanges`. See
[`stacks/aria2-testserver/README.md`](stacks/aria2-testserver/README.md).

Since 23 Dec 2026 the testserver listens on 8180, and the internal stack's Traefik
holds `192.168.10.10:80` and passes the scale's requests on to it. The DNS records
and firewall rule are unchanged.

## Secrets and exposure

- `ARIA2_WIFI_PSK` = the `<scale-ssid>` PSK (the scale's SSID, stored 14 Dec 2026).
- `RESTRICTED_WIFI_PSK` = the existing restricted SSID `<restricted-ssid>` PSK (TV /
  soundbar / doorbell), re-stored 14 Dec 2026, the 2 Dec TODO item that was
  never actually completed. The two restricted SSIDs have distinct keys; keep
  them apart.
- `UCG_API_KEY`, both SSID PSKs and the WiFi passphrases appeared in clear in
  controller API responses during this work. They are now in the terminal log;
  rotate `UCG_API_KEY` and the WiFi keys when convenient.

## First contact (23 Dec 2026)

The scale (MAC `18:00:db:**:**:**`, Fitbit OUI, DHCP name `Aria2`,
`192.168.20.197`) joined the
restricted VLAN on a weigh-in and left 8 seconds later. It tried **HTTPS (TCP
443) to `104.197.59.93`**, which the restricted internet block dropped (seen in
the gateway's traffic flows). Nothing reached Traefik or the testserver. That
address is what `d9.lb.fitbit.com` resolves to, so that is the likely hostname
(inferred from public DNS; the scale's own query has not been captured). The
`aria.fitbit.com` / `www.fitbit.com` redirects did not catch it. The screen then
showed "connect" with a crossed-out Wi-Fi icon.

Capture set up the same day: static DNS `*.lb.fitbit.com` → `192.168.10.10`
(network-wide), firewall rule `Aria2: scale HTTPS capture` (only
`192.168.20.197` → EliteDesk TCP 443, where Traefik answers), and container
`aria2-capture` on the EliteDesk (tcpdump, stops itself after 48 h) writing
`/srv/data/aria2-testserver/capture/scale.pcap`. Remove all three when done.

After a restart (22:43) the scale still went to `104.197.59.93`, so it either
keeps the address itself or looks up a name we have not redirected. Added a
gateway destination NAT rule, `Aria2: scale 104.197.59.93:443 to EliteDesk`
(scale only, v2 API `/proxy/network/v2/api/site/default/nat`); remove it too.

The NAT worked (the scale's SYNs reached `192.168.10.10:443` at 22:46) but got
no reply: Docker had given `radarr_default` the subnet `192.168.16.0/20`, which
covers the restricted VLAN, so the EliteDesk routed replies into that bridge.
Fixed **until reboot only** with `ip route add 192.168.20.0/24 via 192.168.10.1
dev br0`. Permanent fix still to do: set Docker `default-address-pools` away
from `192.168.0.0/16` and recreate the affected networks.

**22:49: first full TCP connection.** The scale's ClientHello (TLS 1.2) asks for
SNI `023-v3-client.fitbit.com` (a CNAME to `d9.lb.fitbit.com`, so it does use
DNS; the gateway returns the upstream address for it, which is why the
`*.lb.fitbit.com` record had no effect). It offers only
`ECDHE-ECDSA-AES128-GCM-SHA256` on secp256r1, plus 5 ECDSA signature
algorithms (SHA1 through SHA512). Traefik's RSA default cert answered with
`handshake_failure`. A test listener (initially container `aria2-tls`, later a
host `openssl s_server`, see below) serves port 8443; the NAT rule forwards to
8443 and the firewall rule allows 443 and 8443. Remove both rules when done.

**22:55: the scale rejects our certificate.** It received ServerHello,
Certificate, ServerKeyExchange and ServerHelloDone, then closed the TCP
connection 55 ms later without a TLS alert, and showed an error. The real server
(`104.197.59.93`, same SNI) presents a leaf under Fitbit's own private PKI
(`Fitbit PKI V3 Production Offline Root CA`, ECDSA P-256) and also sends a
client certificate request. So the scale most likely trusts only that root
(inferred; its trust store has not been read). Without that CA's key, no server
of ours will be accepted, and redirecting DNS or IP alone cannot work. The
remaining route is changing the trust anchor on the device (firmware), which is
unexplored.

### eMudhra key experiment (23 Dec 2026)

Ruled out: we reconstructed a compromised eMudhra intermediate key and signed
a fresh leaf for `023-v3-client.fitbit.com` via two public trust routes, and
the scale rejected both identically to the self-signed cert; it trusts only
Fitbit's own private PKI.

### The real server's certificate chain (observed 26 Dec 2026)

Pulled live from `104.197.59.93:443` with SNI `023-v3-client.fitbit.com`. The
leaf is:

- `CN=023-v3-client.fitbit.com`, ECDSA P-256 (prime256v1), signed
  `ecdsa-with-SHA256`
- valid 22 May 2025 19:00:36 GMT to 22 May 2027 19:00:36 GMT
- SHA-256 fingerprint
  `61:C6:20:A8:26:9F:FA:AE:19:83:E8:72:99:73:B0:CF:14:BE:06:E1:BC:F9:7C:64:7C:2A:0C:C6:44:94:81:44`
- uncompressed public key point
  `04:77:86:54:1f:a3:f9:e1:e9:f4:65:68:f7:99:bb:90:c9:ea:68:e6:dd:22:30:17:15:c0:c8:c5:99:96:4a:0c:96:33:71:49:84:a2:83:6f:ab:16:85:20:ae:d3:2c:10:26:54:1f:3b:4a:79:f7:3d:d7:02:64:eb:f5:36:b0:15:43`
- SANs cover `023-v3-client{,-backup}.fitbit{,-int,-stage,-devel}.com` variants

Chain: leaf ← `Fitbit PKI V3 Production Server Issuing CA 001` ← `Fitbit
PKI V3 Production Server Intermediate CA 001` ← self-signed `Fitbit PKI V3
Production Offline Root CA` (7 Feb 2017 to 7 Feb 2057). `openssl s_client`
reports `verify error:num=19:self-signed certificate in certificate chain`,
and grepping the system bundle (`tls-ca-bundle.pem`) for "Fitbit" finds
nothing: Fitbit does not use a well-known CA, it runs its own private PKI.
No public evidence of a leak of the corresponding private key was found in
public reporting (checked 26 Dec 2026); the only adjacent incident is
Cloudbleed (Feb 2017, a Cloudflare bug, not a Fitbit key disclosure).

### Raw TCP relay to the real server (23:49)

Since TLS is end-to-end to Fitbit's private PKI, we cannot edit or decrypt the
response (TLS 1.2 AEAD rejects any modification, and no forged cert is trusted).
Instead `stacks/aria2-testserver/relay.py` runs on the EliteDesk host on port
8443 (same UniFi NAT target), forwards raw TCP bytes to `104.197.59.93:443` and
records both directional streams verbatim under
`/srv/data/aria2-testserver/relay/` plus a JSONL summary appended to the shared
spool `/srv/data/aria2-testserver/spool/exchanges.jsonl` (`kind: relay_tls`,
with SHA-256 and the ClientHello SNI), which `aria2-recorder` ships into
`aria2.exchanges` in MongoDB. Start with
`nohup python3 /srv/data/aria2-testserver/relay.py --listen-port 8443 --upstream 104.197.59.93:443 &`.
Verified: `openssl s_client` through the relay receives Fitbit's real 4-cert
chain and the relay logs `sni=023-v3-client.fitbit.com`.

Firmware download: the scale has no hardcoded update URL. In the Aria v3
protocol the server's upload response contains `update_available` (`0x01` yes,
`0x03` no) followed by a NULL-terminated `update_url` (helvetic `protocol.md`,
`firmware.md`). The documented Aria 1 URL
`http://www.fitbit.com/scale/firmware/39?serialNumber=000000000000` is dead:
503 over HTTP from Fitbit's nginx load balancer, 301 → `healthapp.google` over
HTTPS (checked 23 Dec 2026). With the relay active we can see whether Fitbit
still offers an update, capture the follow-up fetch (HTTP port 80 hits the
`aria2-testserver` catch-all, which answers empty so nothing is flashed), and
curl the URL ourselves.

**23:50 weigh-in through the relay:** `20261223T235050-192_168_20_197-54688`,
SNI `023-v3-client.fitbit.com`, `c2s=121` bytes (ClientHello only),
`s2c=5904` bytes (real Fitbit 4-cert chain, ServerKeyExchange and a 585-byte
CertificateRequest listing Fitbit's manufacturing CAs). The scale ACKed all
5904 bytes but sent **no client Certificate, ClientKeyExchange, ChangeCipherSpec
or Finished**, no TLS alert either. Fitbit's server closed after 10 s idle and
the scale then closed TCP. No follow-up firmware request appeared on port 80, so
no update URL was offered. The scale's display showed **"connection error"**.

Replaying the scale's exact 121-byte ClientHello directly to `104.197.59.93:443`
produced an identical 5076-byte Certificate record and identical 585-byte
CertificateRequest (3 cert types, 23 signature algorithms including ed25519,
3 accepted CA DNs under `Fitbit PKI V3 Production Felix Manufacturing CA 001`);
only the fresh ServerHello/ServerKeyExchange randomness differs. So the relay is
byte-transparent and the failure is inside the scale: it ACKed the whole 5905-byte
server flight in 266 ms, then stayed silent for 10 s (no alert) until Fitbit sent
FIN. Likely its factory mTLS client certificate is expired/absent, or the old
Treck TLS stack rejects the current CertificateRequest. Either way, with no
trusted forged cert and no firmware download path, the Aria 2 cannot currently
complete mTLS to Fitbit. A direct unrelayed test would confirm this, but
the gateway API (earlier 401s were from using `Authorization: Bearer`; the v2 API
requires `X-API-KEY`, so the stored `UCG_API_KEY` is valid and was re-stored on
24 Dec 2026) to toggle the NAT rule.

**Server leaf certificate** (from the 23:50 relay capture): `CN=023-v3-client.fitbit.com`,
issued by `Fitbit PKI V3 Production Server Issuing CA 001`, signed with
`ecdsa-with-SHA256`, **notBefore 22 May 2025 19:00:36 GMT, notAfter 22 May 2027
19:00:36 GMT** (2-year validity), serial `300000008F33E22203BC01C85700040000008F`,
SHA-256 fingerprint `61:C6:20:A8:26:9F:FA:AE:19:83:E8:72:99:73:B0:CF:14:BE:06:E1:BC:F9:7C:64:7C:2A:0C:C6:44:94:81:44`.
The three chain CAs date from Feb 2017 (expiring 2047, 2055 and 2057).

**24 Dec direct test:** with the NAT rule disabled and a temporary logged ALLOW
policy for `192.168.20.197 → 104.197.59.93:443` ahead of `Block
192.168.20.0/24 Internet Access`, the scale still failed to sync: display
**"can't connect"** (versus "connection error" via the relay). So the mTLS
failure is not relay-specific: the scale cannot authenticate to Fitbit's real
server directly either. The temporary policy was deleted and the NAT rule
re-enabled immediately afterwards. Note the restricted VLAN has no direct WAN
access by default, so disabling DNAT alone gives "can't connect" from the
firewall block, not from Fitbit.

### Display and error-message reference (Google Health, 24 Dec 2026)

[Google's "How do I use my Fitbit scale?"](https://support.google.com/googlehealth/answer/14236805?hl=en#zippy=%2Cwhat-does-the-icon-on-my-fitbit-aria-scale-mean)
defines the Aria 2's messages. The two we observed match what the wire shows:

| Display | Google's meaning | What we saw on the wire |
|---|---|---|
| `CAN'T CONNECT` | Scale can reach the router but has no internet access | Direct test with NAT disabled (firewall block / DNS unreachable) |
| `CONNECTION ERROR` | Can't connect to the Wi-Fi network, cause unknown | Relay test: TCP and TLS server flight succeeded, then scale stalled at Fitbit's CertificateRequest |

Other useful icons for future tests: animated check mark / winking face =
Wi-Fi connected or an update completed; frowning face = Wi-Fi or update
failed; progress bar = update in progress; loading sync circle = syncing.
No `progress bar` or update-complete icon ever appeared, corroborating that
Fitbit offered no firmware update. Google also advises a **one-day pause
after four consecutive `CONNECTION ERROR`s**, so don't spam weigh-ins while
testing. The same page confirms pairing/repairing ended 9 Nov 2026 and Aria 2
security updates ended in 2022.

### Published exploits and prior work (24 Dec 2026)

Searched CVE/NVD, OpenCVE, Vulners, GitHub and the security literature for
Aria 2 (model FB202, FCC ID `XRAFB202`) exploits. **There are none published:**
no CVEs against the Aria 2, no public Aria 2 firmware image, and no leak of
Fitbit's private root CA key (Fitbit's developer forum confirms `NNN-v3-client`
domains are non-public and use Fitbit's own root CA). Everything applicable to
the Aria 2 is indirect:

- **Aria 1 (original scale): plain HTTP v3, all of it inapplicable to Aria 2:**
  Tavis Ormandy's 2016 Project Zero finding (a static DNS transaction ID that
  allowed redirecting the scale to a non-Fitbit server; patched in Aria
  firmware v39); Pen Test Partners' 2015 WPA-PSK disclosure via the setup
  AP's `http://1.scale.www.fitbit.com/scale/error_list.js`, UART/flash/JTAG
  work and unfinished custom firmware (they explicitly noted Fitbit protected
  the firmware update process); Bolt's teardown (`GainSpan GS1011MEE` Wi-Fi
  module, Holtek HT16C23 LCD driver, chip-on-board strain-gauge IC) and
  `pooloferrors.com`'s interactive UART1 console; `micolous/helvetic`,
  `ads04r/aria-spoof` and Wayne Piekarski's Dec 2024
  `http://www.fitbit.com/scale/upload` MITM: all v3 over HTTP, the latter two
  explicitly not tested with an Aria 2.
- **Fitbit wearables (Flex/One/Charge HR/Blaze)**: Classen, Wegemer et al.
  (RAID 2017, ReCon 2018, ACM IMWUT 2018, `seemoo-lab/fitness-firmware`):
  SWD memory readout (STM32L readout protection level 0), device-key extraction
  from EEPROM, and wireless flashing of AES-EAX/XTEA-encrypted firmware. Same
  vendor, different hardware and protocol.
- **Ripple20 (Treck TCP/IP, 19 CVEs incl. CVE-2020-11896 RCE)**: JSOF lists
  `Gainspan (telit)` as "pending" and `Telit` as "confirmed"; Telit's own
  update confirms GS1011/GS1500 use Green Hills GHnet v2 derived from Treck,
  but with IPv4 tunnelling, routing, fragmentation and IPv6 removed so most
  CVEs do not apply. That is Aria 1's Wi-Fi module, not proven on the Aria 2,
  and code execution via a crafted packet still would not yield a trusted TLS
  cert or signed firmware.
- **Hardware route is the only plausible remaining one:** FCC ID `XRAFB202`
  internal photos are public (fccid.io, released Feb 2018) and the iFixit Aria
  2 disassembly needs only a T10 Torx and pry tools, but neither identifies the
  PCB components or a debug header. The FCC test report confirms 2.4 GHz
  802.11b/g/n + BLE and no external I/O ports. Dumping flash over UART/SWD
  could expose the firmware, the client mTLS cert/key or the embedded Fitbit
  root CA, but nothing published has done it, and it risks bricking the scale.

### Google support contact attempt and community survey (24 Dec 2026)

The [Fitbit user manuals page](https://support.google.com/googlehealth/answer/14253977?hl=en)
lists `fitbit-support@google.com` as the contact address. Sent a message asking
about keeping an already-paired Aria 2 working locally without Fitbit/Google
servers (sent 00:27, id `1a2a5720d88f15e5`). Minutes later `noreply@google.com`
replied (id `1a2a572236f45f58`): **"You have emailed an address that is no
longer being monitored"**, redirecting to
[support.google.com/fitbit](https://support.google.com/fitbit) (whose "Contact
us" link goes to `support.google.com/googlehealth/gethelp` and the
[Help Community](https://support.google.com/googlehealth/community)). So there
is no usable email contact; a live chat/form is the only remaining official
route.

Forums and community threads where people have tried to reverse engineer or
self-host Aria scales:

| Source | What they did / found | Applies to Aria 2? |
|---|---|---|
| [r/fitbit: "Fitbit Aria scales are now bricked by Google health" (`1y19bdq`)](https://www.reddit.com/r/fitbit/comments/1y19bdq/fitbit_aria_scales_are_now_bricked_by_google/) | [u/TD1Motorsports](https://www.reddit.com/r/fitbit/comments/1y19bdq/comment/19t101bg4f1a9/) says they "recently decompiled the Aria firmware (well, ok, Deepseek did)" and hoped to build an app bridging to Google Health via Health Connect; [u/EasternDesigner9816](https://www.reddit.com/r/fitbit/comments/1y19bdq/comment/19t7x8hwspm4g/) asked how to get the firmware for an Aria 2 and got [u/TD1Motorsports' reply](https://www.reddit.com/r/fitbit/comments/1y19bdq/comment/19tfbhyoke5ok/) "There was already a github project with it", i.e. Aria 1 firmware from a public repo, not an Aria 2 dump. Also [GoogleHealthSupport](https://www.reddit.com/r/fitbit/comments/1y19bdq/comment/19t3utpzzjw3o/) corrected the pairing cutoff to **9 Nov 2026** and insisted paired scales "will continue to sync" (our wire captures contradict that for this scale). u/jasonl__ noted the build pipeline for old firmware is probably gone. | No: Aria 1 / no published Aria 2 firmware |
| [r/fitbit: "Found a workaround for 1st gen Fitbit Aria Smart scale" (`1yjbgtr`)](https://www.reddit.com/r/fitbit/comments/1yjbgtr?sort=new) & [`domesticatedviking/hass-aria-reborn`](https://github.com/domesticatedviking/hass-aria-reborn) (Dec 2026) | Most complete current self-host: HA app + integration, private Wi-Fi bridge hotspot for pairing plus a laptop script (`tools/aria_wifi_setup.py`) to push Wi-Fi settings to the setup AP; or DNS redirect of `www.fitbit.com` + port-80 proxy. Decodes Aria v3 binary uploads (weight, impedance, body fat, battery), sends user profiles, and **always reports "no firmware update available"** (our `0x03` policy). Explicitly **1st generation only**: plain HTTP to `www.fitbit.com:80` with no certificate check. | No: Aria 1 only |
| [Home Assistant Community: "Fitbit migration to Google Health" (`1010341`)](https://community.home-assistant.io/t/fitbit-migration-to-google-health/1010341) | Aria 2 owners want weigh-ins in HA; the working route is Health Connect on the phone (Google Health app writes weight/body fat there, HA reads it), not talking to the scale. Fitbit developer app registration is blocked. | Indirect: phone-side only |
| [r/selfhosted: "Weight and Body Fat Dashboard" (`1glre40`)](https://www.reddit.com/r/selfhosted/comments/1glre40/weight_and_body_fat_dashboard) | Aria 2 owner asking for self-hosted visualisation; no device-level answer. | No |
| [`micolous/helvetic#5` "Aria 2 Unsupported"](https://github.com/micolous/helvetic/issues/5) (Nov 2023) | Reporter concludes Aria 2 needs Bluetooth setup and "probably uses a different API", so Helvetic does not support it. No comments since. | Explicitly unsupported |
| [Fitbit/Google Health Community](https://community.fitbit.com/t5/Aria-Scales/ct-p/Aria) & [Google Health Community](https://support.google.com/googlehealth/community) | Troubleshooting only (pairing 404s, Guest recognition, setup mode, discontinued status). One 2020 [Aria 1 thread](https://community.fitbit.com/t5/Aria-Scales/Aria-shows-a-quot-Sensing-Thinking-ERR-quot-message/m-p/3999011) shows an owner on the UART1 console (`fw=15`, MSP430); no Aria 2 hardware or protocol discussion. | No |
| [Hackerspace Bamberg](https://www.hackerspace-bamberg.de/Fitbit_Aria_Wi-Fi_Smart_Scale), [Pool of Errors](https://pooloferrors.com/project/2015/01/10/fitbit-teardown.html), [`Suisse00/fitbit_aria_serial_cmd`](https://github.com/Suisse00/fitbit_aria_serial_cmd) | Aria 1 protocol RE and 115200-baud UART1 serial console (`fwver`, `deviceid`, `lcdtext`, etc.), GainSpan GS1011 + MSP430. | No: Aria 1 |
| Other Aria 1 local servers: [`stephenostermiller/health`](https://github.com/stephenostermiller/health), [`m322345/fitbit-aria-php-server`](https://github.com/m322345/fitbit-aria-php-server), [`bigbadbob2003/aria2mqtt`](https://github.com/bigbadbob2003/aria2mqtt), [`ads04r/aria-spoof`](https://github.com/ads04r/aria-spoof) | All Aria v3 over plain HTTP with local DNS override of `www.fitbit.com`. `donna-fitbit-health` mentions an "Aria 2 health connector" but only publishes a privacy notice, no code or protocol. | No |
| [34C3 / ReCon "Doping your Fitbit"](https://hackaday.com/2017/12/29/34c3-fitbit-sniffing-and-firmware-hacking), [`seemoo-lab/fitness-app`](https://github.com/seemoo-lab/fitness-app), [`avatartwo/avatar2-examples`](https://github.com/avatartwo/avatar2-examples/tree/master/fitbit), RAID 2017 / IMWUT 2018 papers | Hardware SWD test points (TP8/TP9/TP10), GDB backdoor via patched firmware, firmware dumping and flashing on Fitbit **trackers** (Flex/One/Charge). | Different product line |
| [`BigWebstas/ha-fitbit-aria-air`](https://github.com/BigWebstas/ha-fitbit-aria-air) & [openScale#1105](https://github.com/oliexdev/openScale/issues/1105) | Local BLE GATT decoding (AES-128-CCM vendor characteristic) of the **Aria Air (FB203)**, no cloud. | Different model: Aria 2 is Wi-Fi/mTLS |

Bottom line: **nobody has published Aria 2 firmware, a protocol implementation,
or an Aria 2 local-server workaround.** The recent "decompiled the Aria
firmware" Reddit claim traces back to an existing Aria 1 GitHub project, and
every 2026 self-hosting project (Aria Reborn etc.) is Aria 1 plain HTTP. Our
wire-level TLS observations remain the only Aria 2-specific reverse engineering
on record. Note also that Reddit blocks automated direct fetches (403), so those
thread contents were read from search-engine indexes.

## Open questions

- ~~Does the Aria 2 speak the original Aria's v3 protocol, or something newer?~~
  Resolved 23 Dec 2026: HTTPS/TLS 1.2 with mutual client certificates under
  Fitbit's private PKI; HTTP v3 is not used.
- ~~Does it use HTTPS for anything (firmware, registration)?~~ Resolved
  23-24 Dec 2026: all sync traffic is HTTPS; no firmware download was ever
  offered, and TLS interception is impossible without Fitbit's private root.
- Is the scale's factory client certificate expired, or does its old Treck TLS
  stack reject Fitbit's current CertificateRequest? Not distinguishable from
  the wire; either way it cannot sync to Fitbit.
- What is on the Aria 2's PCB (MCU, flash, UART/SWD pads)? Requires opening
  the scale; no public teardown goes that far.
- Does the gateway support a local DNS record, or do we run dnsmasq?
  Resolved 15 Dec 2026: static-DNS records via the v2 API; no dnsmasq.
- EliteDesk vs Synology for the server, resolved 15 Dec 2026: EliteDesk,
  deployed and smoke-tested.

## Log

- 30 Dec 2026: test setup removed. Deleted the UniFi firewall rules `Aria2: scale to
  testserver` and `Aria2: scale HTTPS capture`, the NAT rule, the static DNS records for
  `aria.fitbit.com`, `www.fitbit.com` and `*.lb.fitbit.com`, the testserver, recorder and
  capture containers and images, and the Traefik port 80 route. The wiring described above is
  history. Kept: `/srv/data/aria2-testserver/`, Mongo `aria2` and its user, the scale's SSID.
- 14 Dec 2026: plan written. SSID `<scale-ssid>` created on the restricted VLAN
  (VLAN 20), WPA2-PSK; PSK stored
  as `ARIA2_WIFI_PSK`. Also re-stored `RESTRICTED_WIFI_PSK` with the existing
  restricted SSID `<restricted-ssid>` PSK (the 2 Dec item that was never done).
  Confirmed `<restricted-ssid>` = restricted, `<home-ssid>` = home; restricted
  internet currently off.
- 15 Dec 2026: infrastructure complete. BobMoron fork vendored into
  `stacks/aria2-testserver/` (catch-all GET/POST routes + best-effort JSONL
  spool added, marked as local additions; fixed the py2 `b.encode('hex')`
  `LookupError` via `binascii.hexlify`), deployed on the EliteDesk via the
  usual git-push → `stacks-deploy.timer` path, with a recorder sidecar
  ingesting the spool into Mongo `aria2.exchanges` (user `aria2`, `readWrite`
  on `aria2` only). Smoke test with the fork's `scaleclient.py` in a py3
  container: HTTP 200, 104-byte response, CRC verified, user record decoded
  (tolerance 89000–97000 g); spool line written and ingested with the correct
  sha256 `_id`. The double container start in the logs is `deploy.sh`'s usual
  restart branch, harmless. UniFi: static-DNS records for `aria.fitbit.com` +
  `www.fitbit.com` → `192.168.10.10` (v2 API), firewall rule `Aria2: scale to
  testserver` (restricted → EliteDesk TCP 80, index 10001). Mongo user `aria2`
  created; `HOWETH_MONGO_ARIA2_PASSWORD` + `ARIA2_MONGO_URI` in the secrets
  store. Next: put the real scale on `<scale-ssid>` and read the bytes.