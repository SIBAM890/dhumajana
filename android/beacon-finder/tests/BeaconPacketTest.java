package org.dhumajana.beaconfinder;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

public final class BeaconPacketTest {
    private static byte[] hexToBytes(String hex) {
        byte[] out = new byte[hex.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(hex.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }

    public static void main(String[] args) {
        // 1. Synthetic HANDHELD SCBA lockout vector
        ByteBuffer raw = ByteBuffer.allocate(28).order(ByteOrder.LITTLE_ENDIAN);
        raw.putShort((short) BeaconPacket.COMPANY_ID)
            .putInt(0x53470001)
            .putInt(42)
            .put((byte) 1)
            .put((byte) (BeaconPacket.FLAG_MQ4_SURGE | BeaconPacket.FLAG_MOTIONLESS_SOS))
            .putShort((short) -125)
            .putShort((short) 1640)
            .putShort((short) 2450)
            .putInt(320)
            .putShort((short) 7)
            .putShort((short) 0);
        raw.putShort(26, (short) BeaconPacket.crc16(raw.array(), 26));

        byte[] manufacturer = new byte[26];
        System.arraycopy(raw.array(), 2, manufacturer, 0, 26);

        BeaconPacket decoded = BeaconPacket.decodeManufacturerData(manufacturer);
        if (decoded == null || decoded.nodeId != 0x53470001L || decoded.sequence != 42L) {
            throw new AssertionError("valid packet failed to decode");
        }
        if (decoded.mode != 1 || !"HANDHELD".equals(decoded.modeLabel())) {
            throw new AssertionError("mode mismatch");
        }
        if (decoded.mq4Delta != -125 || decoded.coTrend != 1640 || decoded.peakGMg != 2450) {
            throw new AssertionError("sensor telemetry mismatch");
        }
        if (decoded.uptimeS != 320L || decoded.eventCount != 7) {
            throw new AssertionError("uptime or eventCount mismatch");
        }
        if (!decoded.isScbaLockout() || !"MQ4_SURGE | MOTIONLESS_SOS".equals(decoded.flagsSummary())) {
            throw new AssertionError("flag decoding or SCBA lockout mismatch");
        }

        // 2. Live captured ESP32 BLE advertisement (MAC B8:BB:11:1D:A1:CA, company 0x5347)
        byte[] liveMfg = hexToBytes("a9a6b0d5c9020000000060fe00009c05d7000000100100001ba6");
        BeaconPacket live = BeaconPacket.decodeManufacturerData(liveMfg);
        if (live == null || live.nodeId != 0xD5B0A6A9L || live.sequence != 713L) {
            throw new AssertionError("live ESP32 packet decode failed");
        }
        if (live.mq4Delta != -416 || live.peakGMg != 1436 || live.eventCount != 272) {
            throw new AssertionError("live ESP32 telemetry mismatch");
        }

        // 3. Raw BLE AD record fallback parser check
        byte[] rawRecord = new byte[3 + 29 + 1];
        rawRecord[0] = 2; rawRecord[1] = 0x01; rawRecord[2] = 0x06;
        rawRecord[3] = 29; rawRecord[4] = (byte) 0xFF; rawRecord[5] = 0x47; rawRecord[6] = 0x53;
        System.arraycopy(liveMfg, 0, rawRecord, 7, 26);
        BeaconPacket fromRaw = BeaconPacket.decodeScanRecordBytes(rawRecord);
        if (fromRaw == null || fromRaw.nodeId != 0xD5B0A6A9L || fromRaw.sequence != 713L) {
            throw new AssertionError("raw AD record fallback decode failed");
        }

        // 4. Corruption rejection
        manufacturer[4] ^= 0x01;
        if (BeaconPacket.decodeManufacturerData(manufacturer) != null) {
            throw new AssertionError("corrupted packet was accepted");
        }
    }
}
