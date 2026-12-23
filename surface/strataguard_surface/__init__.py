"""StrataGuard Surface software package."""

from strataguard_surface.protocol import (
    GENESIS_HASH,
    MAGIC,
    PACKET_SIZE,
    STRUCT_FORMAT,
    AlertFlag,
    BlackboxRecord,
    Mode,
    PacketError,
    SurvivalPacket,
    compute_record_hash,
    crc16_ccitt_false,
    decode_packet,
    encode_packet,
    verify_chain,
)

__version__ = "0.1.0"

__all__ = [
    "AlertFlag",
    "BlackboxRecord",
    "GENESIS_HASH",
    "MAGIC",
    "Mode",
    "PACKET_SIZE",
    "PacketError",
    "STRUCT_FORMAT",
    "SurvivalPacket",
    "__version__",
    "compute_record_hash",
    "crc16_ccitt_false",
    "decode_packet",
    "encode_packet",
    "verify_chain",
]
