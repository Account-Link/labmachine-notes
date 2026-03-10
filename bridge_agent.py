#!/usr/bin/env python3
"""TEEBridge one-shot agent: register on cross-KMS bridge, optionally onboard/receive."""

import json, os, sys
from dstack_sdk import DstackClient
from web3 import Web3
from eth_account import Account
from eth_keys import keys
from eth_utils import keccak
from ecies import encrypt as ecies_encrypt, decrypt as ecies_decrypt

BRIDGE_CONTRACT = os.environ['BRIDGE_CONTRACT']
RPC_URL = os.environ.get('RPC_URL', 'https://mainnet.base.org')
DEPLOYER_KEY = os.environ['DEPLOYER_KEY']
PEER_MEMBER_ID = os.environ.get('PEER_MEMBER_ID')
BRIDGE_SECRET = os.environ.get('BRIDGE_SECRET')

BRIDGE_ABI = json.loads("""[
  {"inputs":[{"name":"codeId","type":"bytes32"},{"components":[{"name":"messageHash","type":"bytes32"},{"name":"messageSignature","type":"bytes"},{"name":"appSignature","type":"bytes"},{"name":"kmsSignature","type":"bytes"},{"name":"derivedCompressedPubkey","type":"bytes"},{"name":"appCompressedPubkey","type":"bytes"},{"name":"purpose","type":"string"}],"name":"dstackProof","type":"tuple"}],"name":"registerDstack","outputs":[{"name":"","type":"bytes32"}],"stateMutability":"nonpayable","type":"function"},
  {"inputs":[{"name":"fromMemberId","type":"bytes32"},{"name":"toMemberId","type":"bytes32"},{"name":"encryptedPayload","type":"bytes"}],"name":"onboard","outputs":[],"stateMutability":"nonpayable","type":"function"},
  {"inputs":[{"name":"memberId","type":"bytes32"}],"name":"isMember","outputs":[{"name":"","type":"bool"}],"stateMutability":"view","type":"function"},
  {"inputs":[{"name":"memberId","type":"bytes32"}],"name":"getMember","outputs":[{"name":"codeId","type":"bytes32"},{"name":"pubkey","type":"bytes"},{"name":"registeredAt","type":"uint256"}],"stateMutability":"view","type":"function"},
  {"inputs":[{"name":"memberId","type":"bytes32"}],"name":"getOnboarding","outputs":[{"components":[{"name":"fromMember","type":"bytes32"},{"name":"encryptedPayload","type":"bytes"}],"name":"","type":"tuple[]"}],"stateMutability":"view","type":"function"}
]""")

# Step 1: Get KMS-derived key
print("Connecting to Dstack KMS...")
client = DstackClient()
info = client.info()
app_id = info.app_id
print(f"App ID: {app_id}")

result = client.get_key("/bridge", "ethereum")
derived_key = bytes.fromhex(result.key.replace('0x', ''))[:32]
priv = keys.PrivateKey(derived_key)
derived_pubkey = priv.public_key.to_compressed_bytes()

# Step 2: Build DstackProof
app_sig = bytes.fromhex(result.signature_chain[0].replace('0x', ''))
kms_sig = bytes.fromhex(result.signature_chain[1].replace('0x', ''))

app_msg = f"ethereum:{derived_pubkey.hex()}"
app_msg_hash = keccak(text=app_msg)
app_pubkey = keys.Signature(app_sig).recover_public_key_from_msg_hash(app_msg_hash).to_compressed_bytes()

message_hash = keccak(b"tee-bridge-register")
eth_hash = keccak(b"\x19Ethereum Signed Message:\n32" + message_hash)
acct = Account.from_key(derived_key)
message_sig = bytes(acct.unsafe_sign_hash(eth_hash).signature)

app_id_bytes20 = bytes.fromhex(app_id.replace('0x', ''))
code_id = app_id_bytes20 + b'\x00' * 12

dstack_proof = (message_hash, message_sig, app_sig, kms_sig, derived_pubkey, app_pubkey, "ethereum")

# Debug: recover KMS signer
kms_msg = b"dstack-kms-issued:" + app_id_bytes20 + app_pubkey
kms_msg_hash = keccak(kms_msg)
kms_signer = keys.Signature(kms_sig).recover_public_key_from_msg_hash(kms_msg_hash)
print(f"KMS root (recovered): {kms_signer.to_checksum_address()}")
print(f"Derived pubkey: {derived_pubkey.hex()}")
print(f"Code ID: {code_id.hex()}")

# Step 3: Register
w3 = Web3(Web3.HTTPProvider(RPC_URL))
deployer = Account.from_key(DEPLOYER_KEY)
bridge = w3.eth.contract(address=Web3.to_checksum_address(BRIDGE_CONTRACT), abi=BRIDGE_ABI)

my_member_id = Web3.solidity_keccak(["bytes"], [derived_pubkey])
print(f"Member ID: {my_member_id.hex()}")

if bridge.functions.isMember(my_member_id).call():
    print("Already registered")
else:
    tx = bridge.functions.registerDstack(code_id, dstack_proof).build_transaction({
        'from': deployer.address, 'nonce': w3.eth.get_transaction_count(deployer.address), 'gas': 500000,
    })
    signed = deployer.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt['status'] == 1, f"Registration reverted, gas used: {receipt['gasUsed']}"
    print(f"Registered! tx={tx_hash.hex()}")

# Step 4: Onboard or receive
if PEER_MEMBER_ID and BRIDGE_SECRET:
    peer_id = bytes.fromhex(PEER_MEMBER_ID.replace('0x', ''))
    peer_info = bridge.functions.getMember(peer_id).call()
    peer_pubkey = peer_info[1]
    payload = ecies_encrypt(peer_pubkey, BRIDGE_SECRET.encode())
    tx = bridge.functions.onboard(my_member_id, peer_id, payload).build_transaction({
        'from': deployer.address, 'nonce': w3.eth.get_transaction_count(deployer.address), 'gas': 200000,
    })
    signed = deployer.sign_transaction(tx)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt['status'] == 1, f"Onboard reverted"
    print(f"Onboarded peer {PEER_MEMBER_ID}: tx={tx_hash.hex()}")

elif PEER_MEMBER_ID:
    msgs = bridge.functions.getOnboarding(my_member_id).call()
    if not msgs:
        print("No onboarding messages yet")
    else:
        for msg in msgs:
            decrypted = ecies_decrypt(derived_key, msg[1])
            print(f"Received from {msg[0].hex()}: {decrypted.decode()}")

# Summary
print(json.dumps({
    "app_id": app_id,
    "member_id": my_member_id.hex(),
    "derived_address": acct.address,
    "kms_root": kms_signer.to_checksum_address(),
    "code_id": code_id.hex(),
}, indent=2))
