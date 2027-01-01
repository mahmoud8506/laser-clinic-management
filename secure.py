# -*- coding: utf-8 -*-
"""تشفير النسخة الاحتياطية بكلمة سر — PBKDF2 + تشفير تيار + HMAC (مكتبات بايثون القياسية)."""
import os
import hmac
import hashlib
import struct

MAGIC = b'CDLENC1\n'
ITER = 200000
BLOCK = 32


def _keystream(key, n):
    out = bytearray()
    counter = 0
    while len(out) < n:
        out += hashlib.sha256(key + struct.pack('>Q', counter)).digest()
        counter += 1
    return bytes(out[:n])


def _keys(password, salt):
    base = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ITER, 64)
    return base[:32], base[32:]


def encrypt(data, password):
    salt = os.urandom(16)
    enc_key, mac_key = _keys(password, salt)
    ks = _keystream(enc_key, len(data))
    body = bytes(a ^ b for a, b in zip(data, ks))
    tag = hmac.new(mac_key, salt + body, hashlib.sha256).digest()
    return MAGIC + struct.pack('>I', ITER) + salt + tag + body


def decrypt(blob, password):
    if not blob.startswith(MAGIC):
        raise ValueError('الملف مش نسخة مشفّرة من النظام')
    pos = len(MAGIC)
    it = struct.unpack('>I', blob[pos:pos + 4])[0]
    pos += 4
    salt = blob[pos:pos + 16]
    pos += 16
    tag = blob[pos:pos + 32]
    pos += 32
    body = blob[pos:]
    base = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, it, 64)
    enc_key, mac_key = base[:32], base[32:]
    if not hmac.compare_digest(tag, hmac.new(mac_key, salt + body, hashlib.sha256).digest()):
        raise ValueError('كلمة السر غلط أو الملف اتغيّر')
    ks = _keystream(enc_key, len(body))
    return bytes(a ^ b for a, b in zip(body, ks))


def is_encrypted(path):
    try:
        with open(path, 'rb') as fh:
            return fh.read(len(MAGIC)) == MAGIC
    except Exception:
        return False
