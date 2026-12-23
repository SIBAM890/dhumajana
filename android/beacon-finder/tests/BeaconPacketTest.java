package org.dhumajana.beaconfinder;

import java.util.HexFormat;

public final class BeaconPacketTest {
    public static void main(String[] args) {
        byte[] manufacturerData = HexFormat.of().parseHex(
            "010047530c0000000109d8ff8200920958020000020000007aec");
        BeaconPacket packet = BeaconPacket.decodeManufacturerData(manufacturerData);
        assert packet != null;
        assert packet.nodeId == 0x53470001L;
        assert packet.sequence == 12;
        assert packet.mode == 1;
        assert packet.flags == 9;
        manufacturerData[3] ^= 1;
        assert BeaconPacket.decodeManufacturerData(manufacturerData) == null;
        assert BeaconPacket.decodeManufacturerData(new byte[25]) == null;
    }
}
