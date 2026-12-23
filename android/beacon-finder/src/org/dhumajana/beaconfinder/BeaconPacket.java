package org.dhumajana.beaconfinder;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

final class BeaconPacket {
    static final int COMPANY_ID = 0x5347;
    final long nodeId;
    final long sequence;
    final int mode;
    final int flags;

    private BeaconPacket(ByteBuffer bytes) {
        nodeId = Integer.toUnsignedLong(bytes.getInt(2));
        sequence = Integer.toUnsignedLong(bytes.getInt(6));
        mode = Byte.toUnsignedInt(bytes.get(10));
        flags = Byte.toUnsignedInt(bytes.get(11));
    }

    static BeaconPacket decodeManufacturerData(byte[] payload) {
        if (payload == null || payload.length != 26) {
            return null;
        }
        ByteBuffer packet = ByteBuffer.allocate(28).order(ByteOrder.LITTLE_ENDIAN);
        packet.putShort((short) COMPANY_ID).put(payload);
        if (Short.toUnsignedInt(packet.getShort(26)) != crc16(packet.array(), 26)) {
            return null;
        }
        return new BeaconPacket(packet);
    }

    static int crc16(byte[] bytes, int length) {
        int crc = 0xFFFF;
        for (int i = 0; i < length; i++) {
            crc ^= Byte.toUnsignedInt(bytes[i]) << 8;
            for (int bit = 0; bit < 8; bit++) {
                crc = ((crc << 1) ^ ((crc & 0x8000) != 0 ? 0x1021 : 0)) & 0xFFFF;
            }
        }
        return crc;
    }
}
