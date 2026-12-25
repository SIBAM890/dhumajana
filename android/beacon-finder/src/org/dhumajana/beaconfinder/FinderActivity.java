package org.dhumajana.beaconfinder;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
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

import java.util.List;
import java.util.Locale;

public final class FinderActivity extends Activity {
    private static final String[] PERMISSIONS = {
        Manifest.permission.BLUETOOTH_SCAN,
        Manifest.permission.BLUETOOTH_CONNECT,
        Manifest.permission.ACCESS_COARSE_LOCATION,
        Manifest.permission.ACCESS_FINE_LOCATION
    };
    private final Handler handler = new Handler(Looper.getMainLooper());
    private BluetoothLeScanner scanner;
    private EditText nodeInput;
    private TextView scbaBanner;
    private TextView status;
    private TextView proximity;
    private TextView details;
    private TextView telemetry;
    private ProgressBar meter;
    private SignalRadar radar;
    private Button scanButton;
    private CheckBox cues;
    private ToneGenerator tone;
    private Long targetNode;
    private long lastSeen;
    private long lastCue;
    private double signal;
    private double prevSignal;

    private final Runnable watchSignal = new Runnable() {
        @Override public void run() {
            if (scanner == null) return;
            long now = SystemClock.elapsedRealtime();
            if (lastSeen == 0 || now - lastSeen >= 4000) {
                showWaiting(lastSeen == 0 ? "Listening for a Dhumajana beacon..." : "Signal lost");
            } else if (cues.isChecked()) {
                long interval = signal >= -55 ? 260 : signal >= -72 ? 540 : 1000;
                if (now - lastCue >= interval) {
                    lastCue = now;
                    vibratePulse(45);
                    if (tone != null) tone.startTone(ToneGenerator.TONE_PROP_BEEP, 45);
                }
            }
            handler.postDelayed(this, 80);
        }
    };

    private final ScanCallback callback = new ScanCallback() {
        @Override public void onScanResult(int type, ScanResult result) {
            runOnUiThread(() -> receive(result));
        }

        @Override public void onScanFailed(int error) {
            runOnUiThread(() -> {
                if (scanner != null) {
                    stopScan();
                    status.setText("Android could not start BLE scanning (" + error + ").");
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
        nodeInput.setHint("Optional node ID in hex (e.g. 53470001)");
        nodeInput.setContentDescription("Optional target node ID in hexadecimal");
        nodeInput.setFilters(new InputFilter[] {new InputFilter.LengthFilter(10)});
        content.addView(nodeInput);

        scanButton = new Button(this);
        scanButton.setText("Start scanning");
        scanButton.setOnClickListener(view -> {
            if (scanner == null) startScan();
            else stopScan();
        });
        content.addView(scanButton);

        cues = new CheckBox(this);
        cues.setText("Sound and vibration proximity cues");
        cues.setTextColor(Color.WHITE);
        content.addView(cues);

        status = label("Ready", 16);
        status.setAccessibilityLiveRegion(TextView.ACCESSIBILITY_LIVE_REGION_POLITE);
        proximity = label("--", 34);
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

        content.addView(status);
        content.addView(proximity);
        content.addView(radar, new LinearLayout.LayoutParams(-1, dp(128)));
        content.addView(meter);
        content.addView(details);
        content.addView(telemetry);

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
        String input = nodeInput.getText().toString().trim().replaceFirst("(?i)^0x", "");
        if (!input.isEmpty() && !input.matches("[0-9a-fA-F]{1,8}")) {
            nodeInput.setError("Enter up to eight hexadecimal digits.");
            return;
        }
        targetNode = input.isEmpty() ? null : Long.parseLong(input, 16);
        BluetoothManager btManager = getSystemService(BluetoothManager.class);
        BluetoothAdapter adapter = btManager != null ? btManager.getAdapter() : null;
        if (adapter == null || !adapter.isEnabled() || (scanner = adapter.getBluetoothLeScanner()) == null) {
            status.setText("Turn on Bluetooth to scan.");
            return;
        }
        try {
            ScanFilter filter = new ScanFilter.Builder()
                .setManufacturerData(BeaconPacket.COMPANY_ID, new byte[0]).build();
            scanner.startScan(List.of(filter), new ScanSettings.Builder()
                .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), callback);
            lastSeen = 0;
            lastCue = 0;
            signal = 0;
            prevSignal = 0;
            nodeInput.setEnabled(false);
            scanButton.setText("Stop scanning");
            handler.post(watchSignal);
        } catch (IllegalStateException | SecurityException exc) {
            stopScan();
            status.setText("Scanning is unavailable. Check Bluetooth and app permissions.");
        }
    }

    private void receive(ScanResult result) {
        if (scanner == null) return;
        ScanRecord scan = result.getScanRecord();
        if (scan == null) return;
        BeaconPacket packet = BeaconPacket.decodeManufacturerData(
            scan.getManufacturerSpecificData(BeaconPacket.COMPANY_ID));
        if (packet == null || (targetNode != null && targetNode != packet.nodeId)) return;
        targetNode = packet.nodeId;

        long now = SystemClock.elapsedRealtime();
        boolean reset = lastSeen == 0 || now - lastSeen >= 4000;
        prevSignal = reset ? result.getRssi() : signal;
        signal = reset ? result.getRssi() : 0.7 * signal + 0.3 * result.getRssi();
        lastSeen = now;

        String band = signal >= -55 ? "IMMEDIATE (<1m)" : signal >= -72 ? "NEAR (1-3m)" : "FAR (>3m)";
        double diff = signal - prevSignal;
        String trend = reset ? "LOCKED" : diff >= 1.5 ? "GETTING CLOSER" : diff <= -1.5 ? "MOVING AWAY" : "STEADY";

        status.setText(String.format(Locale.ROOT, "Node 0x%08X  |  %s  |  seq %d",
            packet.nodeId, packet.modeLabel(), packet.sequence));
        proximity.setText(band + " · " + trend);

        int clamped = (int) Math.max(0, Math.min(75, Math.round(signal + 100)));
        meter.setProgress(clamped);
        radar.invalidate();

        details.setText(String.format(Locale.ROOT, "RSSI: %d dBm  |  Alerts: %s",
            Math.round(signal), packet.flagsSummary()));

        telemetry.setVisibility(View.VISIBLE);
        telemetry.setText(String.format(Locale.ROOT,
            "MQ-4 Delta : %+d\nCO Trend   : %d\nPeak-G     : %.2f g (%d mg)\nBlackbox   : %d events\nUptime     : %d s",
            packet.mq4Delta, packet.coTrend, packet.peakGMg / 1000.0, packet.peakGMg,
            packet.eventCount, packet.uptimeS));

        scbaBanner.setVisibility(packet.isScbaLockout() ? View.VISIBLE : View.GONE);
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

    private void stopScan() {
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
        showWaiting("Ready");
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
                status.setText("Allow Nearby devices and precise location to locate a beacon.");
                return;
            }
        }
        startScan();
    }

    @Override protected void onStop() {
        stopScan();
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
