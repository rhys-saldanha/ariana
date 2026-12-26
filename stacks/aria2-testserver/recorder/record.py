#!/usr/bin/env python3
"""Ship the testserver's spool into the house MongoDB.

The testserver is the fork's Python 2 image and is kept faithful to it where
it answers the scale (observation fidelity); Python 2 cannot speak the
MongoDB 8.0 wire protocol, so the testserver spools every HTTP exchange as
one JSON line and this sidecar tails the file and upserts each line into the
`aria2` database. Idempotent: the document _id is the sha256 of the line, so
a restart re-reads without duplicating. See ../README.md.
"""
import hashlib
import json
import os
import sys
import time

from pymongo import MongoClient
from pymongo.errors import PyMongoError

SPOOL = os.environ.get('HEL_SPOOL', '/spool/exchanges.jsonl')
STATE = os.environ.get('HEL_STATE', '/spool/.recorder-state')
URI = os.environ.get('ARIA2_MONGO_URI', '')


def read_offset():
    try:
        with open(STATE) as f:
            return max(0, int(f.read().strip()))
    except (OSError, ValueError):
        return 0


def write_offset(offset):
    try:
        with open(STATE, 'w') as f:
            f.write('%d\n' % offset)
    except OSError:
        pass


def connect():
    while True:
        try:
            client = MongoClient(URI, serverSelectionTimeoutMS=5000)
            client.admin.command('ping')
            return client
        except PyMongoError as exc:
            print('mongo not reachable yet: %s' % exc, file=sys.stderr, flush=True)
            time.sleep(5)


def main():
    if not URI:
        print('ARIA2_MONGO_URI is not set', file=sys.stderr, flush=True)
        sys.exit(1)
    client = connect()
    coll = client.get_default_database()['exchanges']
    try:
        coll.create_index('ts')
    except PyMongoError as exc:
        print('could not create index: %s' % exc, file=sys.stderr, flush=True)
    print('recording %s into %s' % (SPOOL, coll.full_name), flush=True)

    offset = read_offset()
    failures = 0
    while True:
        try:
            size = os.path.getsize(SPOOL)
        except OSError:
            time.sleep(1)
            continue
        if size < offset:
            offset = 0  # spool rotated or recreated; re-read, upserts are idempotent
        if size == offset:
            time.sleep(1)
            continue
        retry = False
        with open(SPOOL, 'rb') as f:
            f.seek(offset)
            while True:
                line = f.readline()
                if not line or not line.endswith(b'\n'):
                    break  # EOF or a partial line: wait for the writer to finish it
                skip = False
                try:
                    doc = json.loads(line)
                except ValueError:
                    print('unparseable line at offset %d, skipped' % offset,
                          file=sys.stderr, flush=True)
                    skip = True
                else:
                    doc['_id'] = hashlib.sha256(line).hexdigest()
                    try:
                        coll.replace_one({'_id': doc['_id']}, doc, upsert=True)
                    except PyMongoError as exc:
                        failures += 1
                        print('upsert failed (%d in a row): %s' % (failures, exc),
                              file=sys.stderr, flush=True)
                        skip = failures >= 10  # give up on this line, keep the rest
                    else:
                        failures = 0
                if skip or failures == 0:
                    offset += len(line)
                    write_offset(offset)
                else:
                    retry = True
                    break  # keep the offset; retry this line next pass
        if retry:
            time.sleep(2)


if __name__ == '__main__':
    main()