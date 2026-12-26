# aria2-testserver

Observation instrument for the Fitbit Aria 2 project (see `../../aria2-scale.md`): stands in
for the Fitbit cloud on plain HTTP port 80, the port the scale hardcodes, so the scale's
real bytes can be read before anything is trusted. Runs on the EliteDesk; data in
`/srv/data/aria2-testserver/spool`. Two services:

- **aria2-testserver**: the `BobMoron/helvetic` fork's `testserver.py`, vendored with two
  marked local additions: a catch-all route (logs and spools any request the fork does not
  decode, e.g. a firmware check) and a best-effort spool of every exchange as one JSON line.
  The answer path to the scale is otherwise exactly the fork's. Built locally from the
  vendored Dockerfile (alpine 3.8, Python 2); no registry image.
- **aria2-recorder**: a Python 3 sidecar that tails the spool and upserts every exchange
  into the house MongoDB (`aria2.exchanges`). Idempotent by line hash
  (`_id` = sha256 of the spool line), so restarts neither duplicate nor lose a record.

The MongoDB user is `aria2` (readWrite on the `aria2` db only). The password and the full
URI are in `with-secrets` (`HOWETH_MONGO_ARIA2_PASSWORD`, `ARIA2_MONGO_URI`); the URI is
also in this stack's host-only `.env`, which must exist before the first deploy.

The spool directory is mode 777: the testserver runs as the fork's non-root `helv` user and
must be able to append. The spool holds only observed scale traffic, no credentials.

The scale reaches this on port 80 via gateway DNS records for `aria.fitbit.com` and
`www.fitbit.com` pointing at this host; see the project plan for the DNS and firewall
steps.

Since 23 Dec 2026 port 80 is held by the internal stack's Traefik, which passes everything
that isn't a `*.internal` name to this server on port 8180. The scale's bytes therefore
arrive through a proxy: the source address is Traefik's (the scale's is in
`X-Forwarded-For`), and a request Traefik rejects as malformed never gets here. If the
scale connects and nothing is spooled, check the Traefik log, or give it port 80 back.