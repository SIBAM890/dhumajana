package org.dhumajana.beaconfinder;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;

public final class BeaconPacketTest {
    public static void main(String[] args) {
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

        manufacturer[4] ^= 0x01;
        if (BeaconPacket.decodeManufacturerData(manufacturer) != null) {
            throw new AssertionError("corrupted packet was accepted");
        }
    }
}
