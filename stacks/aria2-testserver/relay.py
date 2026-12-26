#!/usr/bin/env python3
"""Transparent TCP relay for Aria 2 TLS traffic: forward to the real Fitbit
endpoint and record both directional byte streams to disk and JSONL.

No TLS termination: the scale authenticates Fitbit's private PKI end-to-end,
so relaying raw bytes keeps the scale working while preserving every byte.
"""

import argparse
import datetime
import hashlib
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path


def sni_from_client_hello(data):
    if len(data) < 5 or data[0] != 0x16:
        return None
    rec_len = struct.unpack('>H', data[3:5])[0]
    hs = data[5:5 + rec_len]
    if not hs or hs[0] != 0x01:
        return None
    hs_len = int.from_bytes(hs[1:4], 'big')
    body = hs[4:4 + hs_len]
    pos = 34  # version (2) + random (32)
    if pos >= len(body):
        return None
    sid_len = body[pos]
    pos += 1 + sid_len
    if pos + 2 > len(body):
        return None
    cs_len = struct.unpack('>H', body[pos:pos + 2])[0]
    pos += 2 + cs_len
    if pos >= len(body):
        return None
    comp_len = body[pos]
    pos += 1 + comp_len
    if pos + 2 > len(body):
        return None
    ext_len = struct.unpack('>H', body[pos:pos + 2])[0]
    pos += 2
    end = min(len(body), pos + ext_len)
    while pos + 4 <= end:
        ext_type, ext_len = struct.unpack('>HH', body[pos:pos + 4])
        pos += 4
        ext_data = body[pos:pos + ext_len]
        pos += ext_len
        if ext_type == 0 and len(ext_data) >= 5:
            name_len = struct.unpack('>H', ext_data[3:5])[0]
            if len(ext_data) >= 5 + name_len:
                return ext_data[5:5 + name_len].decode('ascii', 'replace')
    return None


def pipe(src, dst, record, direction, stop):
    total = 0
    try:
        while True:
            chunk = src.recv(65536)
            if not chunk:
                break
            record.write(chunk)
            total += len(chunk)
            dst.sendall(chunk)
    except (OSError, ConnectionError):
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        stop.set()
    return total


def handle(client, addr, upstream, out_dir, spool):
    ts = time.time()
    stamp = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%Y%m%dT%H%M%S')
    tag = f'{stamp}-{addr[0].replace(".", "_")}-{addr[1]}'
    c2s = out_dir / f'{tag}.c2s'
    s2c = out_dir / f'{tag}.s2c'
    try:
        server = socket.create_connection(upstream, timeout=10)
    except OSError as exc:
        print(f'{tag}: upstream connect failed: {exc}', flush=True)
        client.close()
        return

    stop = threading.Event()
    with open(c2s, 'wb') as fc, open(s2c, 'wb') as fs:
        t1 = threading.Thread(target=pipe, args=(client, server, fc, 'c2s', stop), daemon=True)
        t2 = threading.Thread(target=pipe, args=(server, client, fs, 's2c', stop), daemon=True)
        t1.start()
        t2.start()
        t1.join()
        t2.join(timeout=5)

    cb = c2s.read_bytes()
    sb = s2c.read_bytes()
    doc = {
        'ts': ts,
        'kind': 'relay_tls',
        'client': f'{addr[0]}:{addr[1]}',
        'upstream': f'{upstream[0]}:{upstream[1]}',
        'sni': sni_from_client_hello(cb),
        'c2s_bytes': len(cb),
        's2c_bytes': len(sb),
        'c2s_sha256': hashlib.sha256(cb).hexdigest(),
        's2c_sha256': hashlib.sha256(sb).hexdigest(),
        'c2s_file': str(c2s),
        's2c_file': str(s2c),
        'c2s_hex': cb[:65536].hex(),
        's2c_hex': sb[:65536].hex(),
    }
    with open(spool, 'a') as f:
        f.write(json.dumps(doc) + '\n')
    print(f'{tag}: sni={doc["sni"]} c2s={len(cb)} s2c={len(sb)}', flush=True)
    client.close()
    server.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--listen-port', type=int, default=8443)
    ap.add_argument('--upstream', default='104.197.59.93:443')
    ap.add_argument('--out-dir', default='/srv/data/aria2-testserver/relay')
    ap.add_argument('--spool', default='/srv/data/aria2-testserver/spool/exchanges.jsonl')
    args = ap.parse_args()
    host, port = args.upstream.rsplit(':', 1)
    upstream = (host, int(port))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    spool = Path(args.spool)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('0.0.0.0', args.listen_port))
    srv.listen(16)
    print(f'relay :{args.listen_port} -> {upstream[0]}:{upstream[1]}', flush=True)
    while True:
        client, addr = srv.accept()
        threading.Thread(target=handle,
                         args=(client, addr, upstream, out_dir, spool),
                         daemon=True).start()


if __name__ == '__main__':
    main()
