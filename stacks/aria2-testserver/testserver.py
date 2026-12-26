#!/usr/bin/env python
from __future__ import print_function 
from bottle import request, response, get, post, run, template
from time import time
from datetime import datetime
import struct
from os import environ
from sys import argv

#from crc16 import crc16xmodem
from crcmod.predefined import mkCrcFun
crc16xmodem = mkCrcFun('xmodem')

# --- local addition (not in the fork): spool every HTTP exchange as one JSON
# line so the aria2-recorder sidecar can ship it to the house MongoDB for
# later analysis. Best-effort: a spool failure must never affect the reply
# to the scale. Raw bodies are kept as hex so nothing is lost.
import json as _json
import binascii as _binascii
SPOOL_PATH = environ.get('HEL_SPOOL', '/spool/exchanges.jsonl')

def _hex(b):
	if b is None:
		return ''
	try:
		return _binascii.hexlify(b)
	except (TypeError, ValueError):
		return _binascii.hexlify(str(b).encode('utf-8'))

def spool(method, path, query, headers, req_body, resp_status, resp_body, decoded=None):
	try:
		doc = {
			'ts': time(),
			'method': method,
			'path': path,
			'query': dict(query),
			'headers': dict((str(k), str(v)) for k, v in headers.items()),
			'req_hex': _hex(req_body),
			'resp_status': resp_status,
			'resp_hex': _hex(resp_body),
		}
		if decoded is not None:
			doc['decoded'] = decoded
		with open(SPOOL_PATH, 'a') as f:
			f.write(_json.dumps(doc) + '\n')
	except Exception:
		pass
# --- end local addition

# user details
GENDERS = {'f': 0, 'm': 2}

name = environ.get('HEL_USER', 'EXAMPLE')
min_tolerance = int(environ.get('HEL_MIN_TOLERANCE', 89000)) # grams
max_tolerance = int(environ.get('HEL_MAX_TOLERANCE', 97000)) # grams
age = datetime.now().year - int(environ.get('HEL_BIRTHYEAR', 1970)) # birthyear
gender = GENDERS.get(environ.get('HEL_GENDER', '')[:1].lower(), 0x34)
height = int(environ.get('HEL_HEIGHT', 1900)) # millimetres

name = name[:20].upper().ljust(20)
age = 1 if age < 1 else age

log_buffer = []
def log(f, *args):
	global log_buffer
	now = datetime.now().isoformat()
	o = f % args
	d = '%s: %s' % (now, o)
	print(d)
	log_buffer.append(d)
	log_buffer = log_buffer[-10:]

def get_config():
	return 'name: %s\ntolerance: %d - %d grams\nage: %d years\ngender: 0x%02x\nheight: %d millimetres' % (
		name, min_tolerance, max_tolerance, age, gender, height)


@get('/scale/register')
def register():
	log('register query = %r', dict(request.query))
	resp = ''
	spool('GET', '/scale/register', request.query, request.headers, None, 200, resp)
	return resp

@get('/scale/validate')
def validate():
	# Context: https://github.com/micolous/helvetic/issues/1
	log('validate query = %r', dict(request.query))
	resp = 'T'
	spool('GET', '/scale/validate', request.query, request.headers, None, 200, resp)
	return resp


@post('/scale/upload')
def upload():
	log('headers = %r', dict(request.headers))
	response.set_header('Content-Type', 'application/octet-stream;charset=UTF-8')

	req_body = body = request.body.read()
	# version 3 protocol
	proto_ver, battery_pc, mac, authcode = struct.unpack('<LL6s16s', body[:30])
	body = body[30:]
	log('upload: %d / %d%% / %r / %r', proto_ver, battery_pc, mac, authcode)

	fw_ver, unknown2, ts, measurement_count = struct.unpack('<LLLL', body[:16])
	body = body[16:]
	log('fw = %d / u33 = %d / ts = %d / count = %d', fw_ver, unknown2, ts, measurement_count)

	decoded = {'proto_ver': proto_ver, 'battery_pc': battery_pc,
		'mac': _hex(mac), 'fw_ver': fw_ver, 'ts': ts, 'count': measurement_count,
		'measurements': []}
	for x in range(measurement_count):
		if len(body) < 32:
			log('oops, not enough bytes to decode measurement!')
			break

		id2, imp, weight, ts, uid, fat1, covar, fat2 = \
			struct.unpack('<LLLLLLLL', body[:32])
		log('id2 = %d / imp = %d / weight = %.3f / ts = %d', id2, imp, weight/1000., ts)
		log('uid = %d / fat1 = %d / covar = %d / fat2 = %d', uid, fat1, covar, fat2)
		decoded['measurements'].append({'id2': id2, 'imp': imp,
			'weight_g': weight / 1000., 'ts': ts, 'uid': uid,
			'fat1': fat1, 'covar': covar, 'fat2': fat2})
		body = body[32:]

	log('checksum = %r', body)
	decoded['checksum'] = _hex(body)

	d = struct.pack('<LBBBLL16x20sLLLBLLLLLLLLL',
		int(time()), # timestamp

		0x02, # units, 0x02 = KG
		0x32, # status (configured)
		0x01, # unknown
		1, # user count
		
		1, # userid = 1
		#'ABC' + (' '*17), # Initials of user
		name,
		
		min_tolerance, # min tolerance (weight, g)
		max_tolerance, # max tolerance (weight, g)
		
		age,   # age, years
		gender, # gender, male=0x02, female=0x00, unknown=0x34
		height, # height, mm
		
		0,    # some weight
		0,    # body fat
		0,    # covariance
		0,    # some other weight
		0,    # timestamp
		
		0,    # unknown
		3,    # unknown (always 3)
		0,    # unknown
	)

	resp = struct.pack('<100sHH',
		d,
		crc16xmodem(d), # checksum
		(0x19 + (1 * 0x4d)), # size of message
	)
	spool('POST', '/scale/upload', request.query, request.headers,
		req_body, 200, resp, decoded)
	return resp

@get('/')
def index():
	global log_buffer
	response.set_header('Content-Type', 'text/plain')
	return 'helvetic testserver.py server status\n\nConfig:\n%s\n\nLog:\n%s' % (
		get_config(), '\n'.join(log_buffer))


# --- local addition (not in the fork): the observe phase must capture EVERY
# request the scale sends, including ones this server does not decode (e.g. a
# firmware check on www.fitbit.com). Registered last so the routes above win.
@get('/<path:path>')
def catch_all_get(path):
	log('unhandled GET /%s query = %r headers = %r', path, dict(request.query), dict(request.headers))
	spool('GET', '/%s' % path, request.query, request.headers, None, 200, '')
	return ''

@post('/<path:path>')
def catch_all_post(path):
	body = request.body.read()
	log('unhandled POST /%s headers = %r body(%d bytes) = %r', path, dict(request.headers), len(body), body)
	spool('POST', '/%s' % path, request.query, request.headers, body, 200, '')
	return ''
# --- end local addition


print('helvetic testserver.py')
print(get_config())
run(host=argv[1], port=int(argv[2]))

