package org.dhumajana.beaconfinder;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

final class BeaconPacket {
    static final int COMPANY_ID = 0x5347;
    static final int FLAG_MQ4_SURGE = 1 << 0;
    static final int FLAG_CO_WOBBLE = 1 << 1;
    static final int FLAG_SHOCK = 1 << 2;
    static final int FLAG_MOTIONLESS_SOS = 1 << 3;

    final long nodeId;
    final long sequence;
    final int mode;
    final int flags;
    final int mq4Delta;
    final int coTrend;
    final int peakGMg;
    final long uptimeS;
    final int eventCount;

    private BeaconPacket(ByteBuffer bytes) {
        nodeId = Integer.toUnsignedLong(bytes.getInt(2));
        sequence = Integer.toUnsignedLong(bytes.getInt(6));
        mode = Byte.toUnsignedInt(bytes.get(10));
        flags = Byte.toUnsignedInt(bytes.get(11));
        mq4Delta = bytes.getShort(12);
        coTrend = Short.toUnsignedInt(bytes.getShort(14));
        peakGMg = Short.toUnsignedInt(bytes.getShort(16));
        uptimeS = Integer.toUnsignedLong(bytes.getInt(18));
        eventCount = Short.toUnsignedInt(bytes.getShort(22));
    }

    String modeLabel() {
        return mode == 1 ? "HANDHELD" : mode == 0 ? "STATIC" : "UNKNOWN(" + mode + ")";
    }

    List<String> decodedFlags() {
        List<String> out = new ArrayList<>();
        if ((flags & FLAG_MQ4_SURGE) != 0) out.add("MQ4_SURGE");
        if ((flags & FLAG_CO_WOBBLE) != 0) out.add("CO_WOBBLE");
        if ((flags & FLAG_SHOCK) != 0) out.add("SHOCK");
        if ((flags & FLAG_MOTIONLESS_SOS) != 0) out.add("MOTIONLESS_SOS");
        return out;
    }

    String flagsSummary() {
        List<String> list = decodedFlags();
        return list.isEmpty() ? "NONE" : String.join(" | ", list);
    }

    boolean isScbaLockout() {
        return (flags & FLAG_MOTIONLESS_SOS) != 0 && (flags & (FLAG_MQ4_SURGE | FLAG_CO_WOBBLE)) != 0;
    }

    /** Decode 26-byte manufacturer payload following company ID 0x5347. */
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

    /**
     * Fallback parser walking raw BLE AD structures (len, type=0xFF, 0x47, 0x53, 26-byte body)
     * in case an OEM Android Bluetooth stack fails getManufacturerSpecificData().
     */
    static BeaconPacket decodeScanRecordBytes(byte[] rawRecord) {
        if (rawRecord == null || rawRecord.length < 30) {
            return null;
        }
        int idx = 0;
        while (idx < rawRecord.length) {
            int len = Byte.toUnsignedInt(rawRecord[idx]);
            if (len == 0 || idx + 1 + len > rawRecord.length) {
                break;
            }
            int type = Byte.toUnsignedInt(rawRecord[idx + 1]);
            if (type == 0xFF && len == 29) {
                int c0 = Byte.toUnsignedInt(rawRecord[idx + 2]);
                int c1 = Byte.toUnsignedInt(rawRecord[idx + 3]);
                if (c0 == (COMPANY_ID & 0xFF) && c1 == ((COMPANY_ID >> 8) & 0xFF)) {
                    byte[] payload = Arrays.copyOfRange(rawRecord, idx + 4, idx + 30);
                    BeaconPacket pkt = decodeManufacturerData(payload);
                    if (pkt != null) {
                        return pkt;
                    }
                }
            }
            idx += 1 + len;
        }
        return null;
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
