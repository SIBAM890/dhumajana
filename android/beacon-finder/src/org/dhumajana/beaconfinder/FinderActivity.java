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
import android.graphics.Color;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.os.VibrationEffect;
import android.os.VibratorManager;
import android.text.InputFilter;
import android.view.WindowInsets;
import android.view.View;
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
    private TextView status;
    private TextView proximity;
    private TextView details;
    private ProgressBar meter;
    private SignalRadar radar;
    private Button scanButton;
    private CheckBox cues;
    private ToneGenerator tone;
    private Long targetNode;
    private long lastSeen;
    private long lastCue;
    private double signal;

    private final Runnable watchSignal = new Runnable() {
        @Override public void run() {
            if (scanner == null) return;
            long now = SystemClock.elapsedRealtime();
            if (lastSeen == 0 || now - lastSeen >= 4000) {
                showWaiting(lastSeen == 0 ? "Listening for a beacon…" : "Signal lost");
            } else if (cues.isChecked()) {
                long interval = signal >= -55 ? 260 : signal >= -72 ? 540 : 1000;
                if (now - lastCue >= interval) {
                    lastCue = now;
                    getSystemService(VibratorManager.class).getDefaultVibrator().vibrate(
                        VibrationEffect.createOneShot(45, VibrationEffect.DEFAULT_AMPLITUDE));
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
        content.setBackgroundColor(0xFF101B22);
        content.setOnApplyWindowInsetsListener((view, insets) -> {
            var bars = insets.getInsets(WindowInsets.Type.systemBars());
            view.setPadding(bars.left + dp(24), bars.top + dp(28), bars.right + dp(24), bars.bottom + dp(24));
            return insets;
        });
        scroll.addView(content);
        setContentView(scroll);

        content.addView(label("StrataGuard Finder", 30));
        content.addView(label("Offline BLE proximity for bench exercises", 16));
        nodeInput = new EditText(this);
        nodeInput.setSingleLine();
        nodeInput.setHint("Optional node ID in hex");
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
        cues.setText("Sound and vibration cues");
        content.addView(cues);
        status = label("Ready", 17);
        status.setAccessibilityLiveRegion(TextView.ACCESSIBILITY_LIVE_REGION_POLITE);
        proximity = label("—", 48);
        radar = new SignalRadar();
        radar.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        meter = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        meter.setMax(60);
        meter.setProgressTintList(ColorStateList.valueOf(0xFF63DAB7));
        meter.setContentDescription("Relative signal strength");
        details = label("", 16);
        content.addView(status);
        content.addView(proximity);
        content.addView(radar, new LinearLayout.LayoutParams(-1, dp(136)));
        content.addView(meter);
        content.addView(details);
        content.addView(label("Use the signal trend as you move. Walls and obstacles can change the reading.", 16));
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
        BluetoothAdapter adapter = getSystemService(BluetoothManager.class).getAdapter();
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
        signal = lastSeen == 0 || now - lastSeen >= 4000
            ? result.getRssi() : 0.7 * signal + 0.3 * result.getRssi();
        lastSeen = now;
        status.setText("Tracking " + String.format(Locale.ROOT, "%08X", packet.nodeId));
        proximity.setText(signal >= -55 ? "Hot" : signal >= -72 ? "Warm" : "Cold");
        meter.setProgress((int) Math.round(signal + 100));
        radar.invalidate();
        details.setText(String.format(Locale.ROOT, "%d dBm · seq %d · %s · flags 0x%02X",
            Math.round(signal), packet.sequence, packet.mode == 1 ? "Handheld" : "Static", packet.flags));
    }

    private void showWaiting(String message) {
        if (!message.contentEquals(status.getText())) status.setText(message);
        proximity.setText("—");
        meter.setProgress(0);
        radar.invalidate();
        details.setText("");
    }

    private void stopScan() {
        handler.removeCallbacks(watchSignal);
        if (scanner != null) {
            try {
                scanner.stopScan(callback);
            } catch (IllegalStateException | SecurityException ignored) {
                // The user can disable Bluetooth or revoke permission while a scan is active.
            }
            scanner = null;
        }
        nodeInput.setEnabled(true);
        scanButton.setText("Start scanning");
        if (tone != null) tone.stopTone();
        getSystemService(VibratorManager.class).getDefaultVibrator().cancel();
        showWaiting("Ready");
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
        text.setPadding(0, dp(8), 0, dp(8));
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
                paint.setColor(strength >= 10 + (ring - 1) * 17 ? 0xFF63DAB7 : 0xFF46616A);
                canvas.drawCircle(x, y, radius * ring / 3, paint);
            }
        }
    }
}
