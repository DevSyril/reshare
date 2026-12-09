"""Réécriture du TTL d'un paquet IPv4 brut (logique pure, testable partout)."""

from __future__ import annotations


def ipv4_checksum(header: bytes) -> int:
    """Checksum de l'en-tête IPv4, calculé avec le champ checksum mis à zéro."""
    data = bytearray(header)
    if len(data) >= 12:
        data[10:12] = b"\x00\x00"
    if len(data) % 2:
        data.append(0)
    total = 0
    for i in range(0, len(data), 2):
        total += (data[i] << 8) | data[i + 1]
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def rewrite_ttl(packet: bytearray | memoryview, ttl: int = 64) -> bool:
    """Met le TTL à `ttl` (s'il est plus bas) et recalcule le checksum IPv4.

    Renvoie False sans rien modifier si le paquet n'est pas de l'IPv4 valide
    ou si son TTL est déjà >= `ttl`.
    """
    if len(packet) < 20 or packet[0] >> 4 != 4:
        return False
    ihl = (packet[0] & 0x0F) * 4
    if ihl < 20 or len(packet) < ihl:
        return False
    if packet[8] >= ttl:
        return False
    packet[8] = ttl
    packet[10:12] = ipv4_checksum(bytes(packet[:ihl])).to_bytes(2, "big")
    return True
