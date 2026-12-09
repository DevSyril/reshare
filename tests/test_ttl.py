import importlib

from reshare.backend.ttl import ipv4_checksum, rewrite_ttl

# en-tête IPv4 (20 octets) + 4 octets de charge, TTL=1, protocole UDP
PKT = bytes.fromhex("4500001800004000" "0111" "0000" "c0a80001" "0a2a000c" "deadbeef")


def fixed(p):
    b = bytearray(p)
    b[10:12] = ipv4_checksum(b[:20]).to_bytes(2, "big")
    return b


def test_checksum_known_value():
    # exemple classique (Wikipedia) : checksum attendu 0xb861
    hdr = bytes.fromhex("450000730000400040110000c0a80001c0a800c7")
    assert ipv4_checksum(hdr) == 0xB861


def test_checksum_ignores_existing_checksum_field():
    hdr = bytearray.fromhex("450000730000400040110000c0a80001c0a800c7")
    hdr[10:12] = b"\xff\xff"
    assert ipv4_checksum(hdr) == 0xB861


def test_rewrite_sets_ttl_and_valid_checksum():
    b = fixed(PKT)
    assert rewrite_ttl(b)
    assert b[8] == 64 and ipv4_checksum(b[:20]) == int.from_bytes(b[10:12], "big")
    assert b[20:] == PKT[20:]


def test_rewrite_ignores_high_ttl_ipv6_and_truncated():
    hi = fixed(PKT)
    hi[8] = 64
    before = bytes(hi)
    assert not rewrite_ttl(hi) and bytes(hi) == before
    v6 = bytearray(b"\x60" + bytes(39))
    assert not rewrite_ttl(v6)
    assert not rewrite_ttl(bytearray(PKT[:10]))
    assert not rewrite_ttl(bytearray())


def test_rewrite_handles_ip_options():  # IHL=6
    b = bytearray.fromhex("4600001c00004000" "0111" "0000" "c0a80001" "0a2a000c" "01010101" "deadbeef")
    b[10:12] = ipv4_checksum(b[:24]).to_bytes(2, "big")
    assert rewrite_ttl(b) and ipv4_checksum(b[:24]) == int.from_bytes(b[10:12], "big")


def test_windows_module_importable_everywhere():
    importlib.import_module("reshare.backend.ttlfix_windows")


def test_windivert_filter_targets_wan_low_ttl_only():
    from reshare.backend.ttlfix_windows import ttl_filter

    assert ttl_filter(7) == "inbound and ip and ifIdx == 7 and ip.TTL < 2"


def test_rewrite_in_place_on_ctypes_buffer():
    import ctypes

    buf = (ctypes.c_ubyte * 2048)()
    src = fixed(PKT)
    ctypes.memmove(buf, bytes(src), len(src))
    view = memoryview(buf).cast("B")[: len(src)]
    assert rewrite_ttl(view)
    assert buf[8] == 64
    assert ipv4_checksum(bytes(buf[:20])) == (buf[10] << 8) | buf[11]
