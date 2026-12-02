"""A pretend authenticator (a phone's fingerprint sensor) for tests. Fictional keys only."""
import base64
import hashlib
import json
import os
import struct

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

RP_ID = 'studioos.test'
ORIGIN = 'https://studioos.test'


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


class SoftAuthenticator:
    def __init__(self, user_verified=True):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(32)
        self.sign_count = 0
        self.user_handle = None
        self.user_verified = user_verified

    def _cose_key(self):
        n = self.key.public_key().public_numbers()
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, 'big'), -3: n.y.to_bytes(32, 'big')})

    def _flags(self, attested):
        return 0x01 | (0x04 if self.user_verified else 0) | (0x40 if attested else 0)

    def register(self, options, origin=ORIGIN, rp_id=RP_ID, challenge=None):
        challenge = challenge or options['challenge']
        self.user_handle = unb64(options['user']['id'])
        client = json.dumps({'type': 'webauthn.create', 'challenge': challenge, 'origin': origin}).encode()
        data = (hashlib.sha256(rp_id.encode()).digest() + bytes([self._flags(True)]) + struct.pack('>I', self.sign_count)
                + b'\x00' * 16 + struct.pack('>H', len(self.credential_id)) + self.credential_id + self._cose_key())
        attestation = cbor2.dumps({'fmt': 'none', 'attStmt': {}, 'authData': data})
        return {'id': b64(self.credential_id), 'rawId': b64(self.credential_id), 'type': 'public-key',
                'response': {'clientDataJSON': b64(client), 'attestationObject': b64(attestation),
                             'transports': ['internal']}, 'clientExtensionResults': {}}

    def sign_in(self, options, origin=ORIGIN, rp_id=RP_ID, challenge=None, count=None, handle='own'):
        challenge = challenge or options['challenge']
        self.sign_count = self.sign_count + 1 if count is None else count
        client = json.dumps({'type': 'webauthn.get', 'challenge': challenge, 'origin': origin}).encode()
        auth_data = hashlib.sha256(rp_id.encode()).digest() + bytes([self._flags(False)]) + struct.pack('>I', self.sign_count)
        signature = self.key.sign(auth_data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        user_handle = self.user_handle if handle == 'own' else handle
        return {'id': b64(self.credential_id), 'rawId': b64(self.credential_id), 'type': 'public-key',
                'response': {'clientDataJSON': b64(client), 'authenticatorData': b64(auth_data),
                             'signature': b64(signature), 'userHandle': b64(user_handle) if user_handle else None},
                'clientExtensionResults': {}}
