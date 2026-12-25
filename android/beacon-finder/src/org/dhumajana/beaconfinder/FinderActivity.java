package org.dhumajana.beaconfinder;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.provider.Settings;
import android.text.InputFilter;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

public final class FinderActivity extends Activity {
    // Android 12+ (minSdk 31) with neverForLocation does not require GPS or Location permissions.
    private static final String[] PERMISSIONS = {
        Manifest.permission.BLUETOOTH_SCAN,
        Manifest.permission.BLUETOOTH_CONNECT
    };
    private static final long STALE_NODE_MS = 6000L;

    private static final class NodeState {
        BeaconPacket packet;
        double smoothRssi;
        double prevRssi;
        long lastSeenMs;
        String address;
    }

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Map<Long, NodeState> nodes = new LinkedHashMap<>();

    private BluetoothLeScanner scanner;
    private EditText nodeInput;
    private TextView scbaBanner;
    private TextView status;
    private TextView proximity;
    private TextView details;
    private TextView telemetry;
    private TextView nodesHeader;
    private LinearLayout nodesList;
    private ProgressBar meter;
    private SignalRadar radar;
    private Button scanButton;
    private Button settingsButton;
    private CheckBox cues;
    private ToneGenerator tone;

    private Long lockedNodeId;
    private boolean userWantsScanning;
    private boolean scanning;
    private long lastCueMs;
    private long lastNodesUiMs;

    private final Runnable watchSignal = new Runnable() {
        @Override public void run() {
            if (!scanning) return;
            long now = SystemClock.elapsedRealtime();

            NodeState active = pickActiveNode(now);
            if (active == null) {
                showWaiting(lockedNodeId != null
                    ? String.format(Locale.ROOT, "Waiting for node 0x%08X...", lockedNodeId)
                    : "Listening for Dhumajana BLE beacons...");
            } else {
                renderActiveNode(active, now);
                if (cues.isChecked()) {
                    long interval = active.smoothRssi >= -55 ? 260 : active.smoothRssi >= -72 ? 540 : 1000;
                    if (now - lastCueMs >= interval) {
                        lastCueMs = now;
                        vibratePulse(45);
                        if (tone != null) tone.startTone(ToneGenerator.TONE_PROP_BEEP, 45);
                    }
                }
            }

            if (now - lastNodesUiMs >= 600) {
                lastNodesUiMs = now;
                refreshNodeList(now);
            }
            handler.postDelayed(this, 100);
        }
    };

    private final ScanCallback callback = new ScanCallback() {
        @Override public void onScanResult(int type, ScanResult result) {
            runOnUiThread(() -> receive(result));
        }

        @Override public void onBatchScanResults(List<ScanResult> results) {
            runOnUiThread(() -> {
                for (ScanResult r : results) {
                    receive(r);
                }
            });
        }

        @Override public void onScanFailed(int error) {
            runOnUiThread(() -> {
                if (scanning) {
                    stopScanInternal(false);
                    status.setText("BLE scan failed (code " + error + "). Check Bluetooth and retry.");
                }
            });
        }
    };

    @Override protected void onCreate(Bundle savedState) {
        super.onCreate(savedState);
        ScrollView scroll = new ScrollView(this);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setBackgroundColor(0xFF0B162B);
        content.setOnApplyWindowInsetsListener((view, insets) -> {
            var bars = insets.getInsets(WindowInsets.Type.systemBars());
            view.setPadding(bars.left + dp(20), bars.top + dp(24), bars.right + dp(20), bars.bottom + dp(24));
            return insets;
        });
        scroll.addView(content);
        setContentView(scroll);

        TextView title = label("Dhumajana Finder", 28);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        content.addView(title);
        TextView subtitle = label("Offline 28-byte BLE telemetry & relative proximity radar", 14);
        subtitle.setTextColor(0xFF94A3B8);
        content.addView(subtitle);

        scbaBanner = label("DO NOT ENTER WITHOUT SCBA\nMotionless SOS + Gas/CO Hazard Detected", 15);
        scbaBanner.setTypeface(Typeface.DEFAULT_BOLD);
        scbaBanner.setBackgroundColor(0xFFB91C1C);
        scbaBanner.setPadding(dp(14), dp(12), dp(14), dp(12));
        scbaBanner.setVisibility(View.GONE);
        content.addView(scbaBanner);

        nodeInput = new EditText(this);
        nodeInput.setSingleLine();
        nodeInput.setTextColor(Color.WHITE);
        nodeInput.setHintTextColor(0xFF64748B);
        nodeInput.setHint("Optional node ID in hex (e.g. D5B0A6A9)");
        nodeInput.setContentDescription("Optional target node ID in hexadecimal");
        nodeInput.setFilters(new InputFilter[] {new InputFilter.LengthFilter(10)});
        content.addView(nodeInput);

        scanButton = new Button(this);
        scanButton.setText("Start scanning");
        scanButton.setOnClickListener(view -> {
            if (!scanning) {
                userWantsScanning = true;
                startScan();
            } else {
                userWantsScanning = false;
                stopScanInternal(true);
            }
        });
        content.addView(scanButton);

        settingsButton = new Button(this);
        settingsButton.setText("Open App Permissions");
        settingsButton.setVisibility(View.GONE);
        settingsButton.setOnClickListener(view -> {
            Intent intent = new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.fromParts("package", getPackageName(), null));
            startActivity(intent);
        });
        content.addView(settingsButton);

        cues = new CheckBox(this);
        cues.setText("Sound and vibration proximity cues");
        cues.setTextColor(Color.WHITE);
        content.addView(cues);

        status = label("Ready", 16);
        status.setAccessibilityLiveRegion(TextView.ACCESSIBILITY_LIVE_REGION_POLITE);
        proximity = label("--", 32);
        proximity.setTypeface(Typeface.DEFAULT_BOLD);
        proximity.setTextColor(0xFF00AEDB);

        radar = new SignalRadar();
        radar.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);

        meter = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        meter.setMax(75);
        meter.setProgressTintList(ColorStateList.valueOf(0xFF00AEDB));
        meter.setContentDescription("Relative signal strength");

        details = label("", 15);
        details.setTypeface(Typeface.MONOSPACE);
        telemetry = label("", 14);
        telemetry.setTypeface(Typeface.MONOSPACE);
        telemetry.setTextColor(0xFFE2E8F0);
        telemetry.setBackgroundColor(0xFF132444);
        telemetry.setPadding(dp(12), dp(12), dp(12), dp(12));
        telemetry.setVisibility(View.GONE);

        nodesHeader = label("Nearby Dhumajana Nodes", 15);
        nodesHeader.setTypeface(Typeface.DEFAULT_BOLD);
        nodesHeader.setTextColor(0xFF94A3B8);
        nodesHeader.setVisibility(View.GONE);

        nodesList = new LinearLayout(this);
        nodesList.setOrientation(LinearLayout.VERTICAL);

        content.addView(status);
        content.addView(proximity);
        content.addView(radar, new LinearLayout.LayoutParams(-1, dp(128)));
        content.addView(meter);
        content.addView(details);
        content.addView(telemetry);
        content.addView(nodesHeader);
        content.addView(nodesList);

        TextView note = label("Relative proximity only (walls and rock shift RSSI). Gas readings are relative indexes.", 13);
        note.setTextColor(0xFF94A3B8);
        content.addView(note);

        try {
            tone = new ToneGenerator(AudioManager.STREAM_NOTIFICATION, 35);
        } catch (RuntimeException ignored) {
            // Vibration remains available if this device cannot create a tone generator.
        }
    }

    private void startScan() {
        for (String permission : PERMISSIONS) {
            if (checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(PERMISSIONS, 1);
                return;
            }
        }
        settingsButton.setVisibility(View.GONE);

        String input = nodeInput.getText().toString().trim().replaceFirst("(?i)^0x", "");
        if (!input.isEmpty() && !input.matches("[0-9a-fA-F]{1,8}")) {
            nodeInput.setError("Enter up to eight hexadecimal digits.");
            userWantsScanning = false;
            return;
        }
        lockedNodeId = input.isEmpty() ? null : Long.parseLong(input, 16);

        BluetoothManager btManager = getSystemService(BluetoothManager.class);
        BluetoothAdapter adapter = btManager != null ? btManager.getAdapter() : null;
        if (adapter == null) {
            status.setText("Bluetooth LE is not available on this device.");
            userWantsScanning = false;
            return;
        }
        if (!adapter.isEnabled()) {
            status.setText("Bluetooth is off. Turn on Bluetooth to scan.");
            try {
                startActivityForResult(new Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE), 2);
            } catch (SecurityException ignored) {
                // User can enable Bluetooth manually from quick settings.
            }
            return;
        }

        scanner = adapter.getBluetoothLeScanner();
        if (scanner == null) {
            status.setText("Turn on Bluetooth to scan.");
            return;
        }

        try {
            // Scan unfiltered so OEM Bluetooth HALs never silently drop 0x5347 manufacturer packets.
            ScanSettings settings = new ScanSettings.Builder()
                .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
                .setCallbackType(ScanSettings.CALLBACK_TYPE_ALL_MATCHES)
                .setMatchMode(ScanSettings.MATCH_MODE_AGGRESSIVE)
                .setReportDelay(0)
                .build();
            scanner.startScan(null, settings, callback);
            scanning = true;
            nodes.clear();
            refreshNodeList(SystemClock.elapsedRealtime());
            lastCueMs = 0;
            lastNodesUiMs = 0;
            nodeInput.setEnabled(false);
            scanButton.setText("Stop scanning");
            showWaiting("Listening for Dhumajana BLE beacons...");
            handler.removeCallbacks(watchSignal);
            handler.post(watchSignal);
        } catch (IllegalStateException | SecurityException exc) {
            stopScanInternal(false);
            status.setText("Scanning unavailable. Grant Nearby devices permission and enable Bluetooth.");
            settingsButton.setVisibility(View.VISIBLE);
        }
    }

    private void receive(ScanResult result) {
        if (!scanning || result == null) return;
        ScanRecord scan = result.getScanRecord();
        if (scan == null) return;

        BeaconPacket packet = BeaconPacket.decodeManufacturerData(
            scan.getManufacturerSpecificData(BeaconPacket.COMPANY_ID));
        if (packet == null) {
            packet = BeaconPacket.decodeScanRecordBytes(scan.getBytes());
        }
        if (packet == null) return;

        long now = SystemClock.elapsedRealtime();
        NodeState state = nodes.get(packet.nodeId);
        if (state == null) {
            state = new NodeState();
            state.smoothRssi = result.getRssi();
            state.prevRssi = result.getRssi();
            nodes.put(packet.nodeId, state);
        } else {
            boolean stale = (now - state.lastSeenMs) >= STALE_NODE_MS;
            state.prevRssi = stale ? result.getRssi() : state.smoothRssi;
            state.smoothRssi = stale ? result.getRssi() : (0.65 * state.smoothRssi + 0.35 * result.getRssi());
        }
        state.packet = packet;
        state.lastSeenMs = now;
        state.address = result.getDevice() != null ? result.getDevice().getAddress() : "";

        NodeState active = pickActiveNode(now);
        if (active != null && active.packet.nodeId == packet.nodeId) {
            renderActiveNode(active, now);
        }
    }

    private NodeState pickActiveNode(long now) {
        if (lockedNodeId != null) {
            NodeState locked = nodes.get(lockedNodeId);
            if (locked != null && (now - locked.lastSeenMs) < STALE_NODE_MS) {
                return locked;
            }
            return null;
        }
        NodeState best = null;
        for (NodeState state : nodes.values()) {
            if (now - state.lastSeenMs >= STALE_NODE_MS) continue;
            if (best == null) {
                best = state;
                continue;
            }
            boolean stateAlert = state.packet.flags != 0;
            boolean bestAlert = best.packet.flags != 0;
            if (stateAlert != bestAlert) {
                if (stateAlert) best = state;
            } else if (state.smoothRssi > best.smoothRssi) {
                best = state;
            }
        }
        return best;
    }

    private void renderActiveNode(NodeState state, long now) {
        BeaconPacket packet = state.packet;
        double sig = state.smoothRssi;
        String band = sig >= -55 ? "IMMEDIATE (<1m)" : sig >= -72 ? "NEAR (1-3m)" : "FAR (>3m)";
        double diff = sig - state.prevRssi;
        String trend = diff >= 1.5 ? "GETTING CLOSER" : diff <= -1.5 ? "MOVING AWAY" : "STEADY";

        status.setText(String.format(Locale.ROOT, "Node 0x%08X  |  %s  |  seq %d",
            packet.nodeId, packet.modeLabel(), packet.sequence));
        proximity.setText(band + " · " + trend);

        int clamped = (int) Math.max(0, Math.min(75, Math.round(sig + 100)));
        meter.setProgress(clamped);
        radar.invalidate();

        details.setText(String.format(Locale.ROOT, "RSSI: %d dBm  |  Alerts: %s",
            Math.round(sig), packet.flagsSummary()));

        telemetry.setVisibility(View.VISIBLE);
        telemetry.setText(String.format(Locale.ROOT,
            "MQ-4 Delta : %+d\nCO Trend   : %d\nPeak-G     : %.2f g (%d mg)\nBlackbox   : %d events\nUptime     : %d s",
            packet.mq4Delta, packet.coTrend, packet.peakGMg / 1000.0, packet.peakGMg,
            packet.eventCount, packet.uptimeS));

        scbaBanner.setVisibility(packet.isScbaLockout() ? View.VISIBLE : View.GONE);
    }

    private void refreshNodeList(long now) {
        List<NodeState> live = new ArrayList<>();
        for (NodeState state : nodes.values()) {
            if (now - state.lastSeenMs < STALE_NODE_MS) {
                live.add(state);
            }
        }
        nodesList.removeAllViews();
        if (live.isEmpty()) {
            nodesHeader.setVisibility(View.GONE);
            return;
        }
        nodesHeader.setVisibility(View.VISIBLE);
        for (NodeState state : live) {
            BeaconPacket p = state.packet;
            boolean isLocked = lockedNodeId != null && lockedNodeId == p.nodeId;
            Button row = new Button(this);
            row.setAllCaps(false);
            row.setText(String.format(Locale.ROOT, "%s0x%08X · %s · %d dBm · %s",
                isLocked ? "[LOCKED] " : "", p.nodeId, p.modeLabel(), Math.round(state.smoothRssi), p.flagsSummary()));
            row.setOnClickListener(v -> {
                if (isLocked) {
                    lockedNodeId = null;
                    nodeInput.setText("");
                } else {
                    lockedNodeId = p.nodeId;
                    nodeInput.setText(String.format(Locale.ROOT, "%08X", p.nodeId));
                }
                refreshNodeList(SystemClock.elapsedRealtime());
            });
            nodesList.addView(row);
        }
    }

    private void showWaiting(String message) {
        if (!message.contentEquals(status.getText())) status.setText(message);
        proximity.setText("--");
        meter.setProgress(0);
        radar.invalidate();
        details.setText("");
        telemetry.setVisibility(View.GONE);
        scbaBanner.setVisibility(View.GONE);
    }

    private void stopScanInternal(boolean resetUiText) {
        scanning = false;
        handler.removeCallbacks(watchSignal);
        if (scanner != null) {
            try {
                scanner.stopScan(callback);
            } catch (IllegalStateException | SecurityException ignored) {
                // Bluetooth may be disabled or permissions revoked while scanning.
            }
            scanner = null;
        }
        nodeInput.setEnabled(true);
        scanButton.setText("Start scanning");
        if (tone != null) tone.stopTone();
        cancelVibration();
        if (resetUiText) {
            showWaiting("Ready");
        }
    }

    private Vibrator getVibrator() {
        VibratorManager vm = getSystemService(VibratorManager.class);
        return vm != null ? vm.getDefaultVibrator() : null;
    }

    private void vibratePulse(int ms) {
        Vibrator v = getVibrator();
        if (v != null && v.hasVibrator()) {
            v.vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE));
        }
    }

    private void cancelVibration() {
        Vibrator v = getVibrator();
        if (v != null) v.cancel();
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != 1) return;
        for (String permission : PERMISSIONS) {
            if (checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) {
                userWantsScanning = false;
                status.setText("Allow Nearby devices permission to locate beacons (GPS not required).");
                settingsButton.setVisibility(View.VISIBLE);
                return;
            }
        }
        settingsButton.setVisibility(View.GONE);
        startScan();
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == 2 && userWantsScanning && !scanning) {
            startScan();
        }
    }

    @Override protected void onStart() {
        super.onStart();
        if (userWantsScanning && !scanning) {
            startScan();
        }
    }

    @Override protected void onStop() {
        stopScanInternal(true);
        super.onStop();
    }

    @Override protected void onDestroy() {
        if (tone != null) tone.release();
        super.onDestroy();
    }

    private TextView label(String value, int size) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setTextColor(Color.WHITE);
        text.setTextSize(size);
        text.setPadding(0, dp(6), 0, dp(6));
        return text;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private final class SignalRadar extends View {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

        SignalRadar() {
            super(FinderActivity.this);
        }

        @Override protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            float x = getWidth() / 2f;
            float y = getHeight() / 2f;
            float radius = Math.min(x, y) - dp(8);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(dp(2));
            int strength = meter.getProgress();
            for (int ring = 1; ring <= 3; ring++) {
                paint.setColor(strength >= 15 + (ring - 1) * 20 ? 0xFF00AEDB : 0xFF334155);
                canvas.drawCircle(x, y, radius * ring / 3, paint);
            }
        }
    }
}
