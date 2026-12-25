#ifndef STRATAGUARD_BLACKBOX_H
#define STRATAGUARD_BLACKBOX_H

#include <Arduino.h>

class BlackboxLogger {
 public:
  BlackboxLogger();

  // Mount LittleFS and recover the existing hash-chain tail if present.
  bool begin();

  // Append a hash-chained event record to LittleFS as a JSON line.
  bool appendEvent(uint32_t timestampMs, const char* eventType, uint16_t peakGMg, uint8_t mode, uint32_t nodeId);

  // Export all stored JSON-line records as a single JSON array string.
  String exportJson() const;

  // Tamper with a stored record's peak_g_mg without updating the hash chain (Act 4 demo).
  bool simulateTamper();

  uint16_t getEventCount() const { return m_eventCount; }
  const String& getLastHash() const { return m_lastHash; }

 private:
  uint16_t m_eventCount;
  String   m_lastHash;

  static String computeSha256Hex(const String& input);
  static String genesisHash();
  static bool extractJsonStringField(const String& jsonLine, const char* fieldName, String& outValue);
  static bool extractJsonUIntField(const String& jsonLine, const char* fieldName, uint32_t& outValue);
};

#endif  // STRATAGUARD_BLACKBOX_H
