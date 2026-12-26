# ariana

Aria Not Abandoned: self-hosting the Fitbit Aria 2 scale so it keeps working on
a local network with no Fitbit or Google servers.

Fitbit ended Aria 2 pairing and support in 2026, and the scale only talks to the
Fitbit cloud over mutual TLS against their private PKI. This project reverse
engineers the device and stands up a local server it can talk to instead.

## Layout

- `aria2-scale.md`: the full investigation, what the scale does on the wire,
  the network wiring, the experiments tried, what failed, and the open
  questions.
- `stacks/aria2-testserver/`: the observation instrument, a stand-in for the
  Fitbit cloud that reads the scale's real bytes, plus a recorder that spools
  every exchange to a database.

## Status

The scale is reached and its TLS behaviour is captured, but it authenticates with
a factory client certificate under Fitbit's private PKI that this setup cannot
satisfy yet, so it cannot complete a sync. The remaining routes are firmware or
hardware work. See `aria2-scale.md` for the detail and the log.