#include "blackbox.h"
#include "config.h"

#include <FS.h>
#include <LittleFS.h>
#include <mbedtls/version.h>
#if MBEDTLS_VERSION_MAJOR >= 4
#include <psa/crypto.h>
#else
#include <mbedtls/sha256.h>
#endif

BlackboxLogger::BlackboxLogger()
    : m_eventCount(0), m_lastHash(genesisHash()) {}

String BlackboxLogger::genesisHash() {
  String h;
  h.reserve(64);
  for (int i = 0; i < 64; ++i) {
    h += '0';
  }
  return h;
}

String BlackboxLogger::computeSha256Hex(const String& input) {
  uint8_t digest[32] = {0};
#if MBEDTLS_VERSION_MAJOR >= 4
  size_t hashLen = 0;
  psa_crypto_init();
  psa_hash_compute(
      PSA_ALG_SHA_256,
      reinterpret_cast<const uint8_t*>(input.c_str()),
      input.length(),
      digest,
      sizeof(digest),
      &hashLen);
#else
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  mbedtls_sha256_starts(&ctx, 0);  // 0 = SHA-256
  mbedtls_sha256_update(&ctx, reinterpret_cast<const unsigned char*>(input.c_str()), input.length());
  mbedtls_sha256_finish(&ctx, digest);
  mbedtls_sha256_free(&ctx);
#endif

  static const char hexChars[] = "0123456789abcdef";
  String hex;
  hex.reserve(64);
  for (size_t i = 0; i < sizeof(digest); ++i) {
    hex += hexChars[(digest[i] >> 4) & 0x0F];
    hex += hexChars[digest[i] & 0x0F];
  }
  return hex;
}

bool BlackboxLogger::extractJsonStringField(const String& jsonLine, const char* fieldName, String& outValue) {
  String key = String("\"") + fieldName + "\":\"";
  int startIdx = jsonLine.indexOf(key);
  if (startIdx < 0) {
    return false;
  }
  startIdx += key.length();
  int endIdx = jsonLine.indexOf('"', startIdx);
  if (endIdx < 0) {
    return false;
  }
  outValue = jsonLine.substring(startIdx, endIdx);
  return true;
}

bool BlackboxLogger::extractJsonUIntField(const String& jsonLine, const char* fieldName, uint32_t& outValue) {
  String key = String("\"") + fieldName + "\":";
  int startIdx = jsonLine.indexOf(key);
  if (startIdx < 0) {
    return false;
  }
  startIdx += key.length();
  while (startIdx < static_cast<int>(jsonLine.length()) && jsonLine[startIdx] == ' ') {
    startIdx++;
  }
  if (startIdx >= static_cast<int>(jsonLine.length()) || !isDigit(jsonLine[startIdx])) {
    return false;
  }
  int endIdx = startIdx;
  while (endIdx < static_cast<int>(jsonLine.length()) && isDigit(jsonLine[endIdx])) {
    endIdx++;
  }
  outValue = static_cast<uint32_t>(strtoul(jsonLine.substring(startIdx, endIdx).c_str(), nullptr, 10));
  return true;
}

bool BlackboxLogger::begin() {
  if (!LittleFS.begin(true)) {
    return false;
  }

  m_eventCount = 0;
  m_lastHash = genesisHash();

  if (!LittleFS.exists(BLACKBOX_FILE_PATH)) {
    return true;
  }

  File file = LittleFS.open(BLACKBOX_FILE_PATH, FILE_READ);
  if (!file) {
    return false;
  }

  uint32_t lineCount = 0;
  uint32_t maxNextIndex = 0;
  while (file.available()) {
    String line = file.readStringUntil('\n');
    line.trim();
    if (line.length() == 0) {
      continue;
    }
    lineCount++;
    uint32_t parsedIndex = 0;
    if (extractJsonUIntField(line, "index", parsedIndex) && parsedIndex + 1U > maxNextIndex) {
      maxNextIndex = parsedIndex + 1U;
    }
    String parsedHash;
    if (extractJsonStringField(line, "hash", parsedHash) && parsedHash.length() == 64) {
      m_lastHash = parsedHash;
    }
  }
  file.close();

  uint32_t nextIdx = (maxNextIndex > lineCount) ? maxNextIndex : lineCount;
  m_eventCount = (nextIdx > 65535U) ? 65535U : static_cast<uint16_t>(nextIdx);
  return true;
}

bool BlackboxLogger::appendEvent(uint32_t timestampMs, const char* eventType, uint16_t peakGMg, uint8_t mode, uint32_t nodeId) {
  uint32_t idx = m_eventCount;
  String canonical = String(idx) + "|" +
                     String(timestampMs) + "|" +
                     eventType + "|" +
                     String(peakGMg) + "|" +
                     String(mode) + "|" +
                     String(nodeId) + "|" +
                     m_lastHash;

  String currentHash = computeSha256Hex(canonical);

  String jsonLine = String("{\"index\":") + String(idx) +
                    ",\"timestamp_ms\":" + String(timestampMs) +
                    ",\"event_type\":\"" + eventType + "\"" +
                    ",\"peak_g_mg\":" + String(peakGMg) +
                    ",\"mode\":" + String(mode) +
                    ",\"node_id\":" + String(nodeId) +
                    ",\"prev_hash\":\"" + m_lastHash + "\"" +
                    ",\"hash\":\"" + currentHash + "\"}";

  File file = LittleFS.open(BLACKBOX_FILE_PATH, FILE_APPEND);
  if (!file) {
    return false;
  }

  size_t written = file.println(jsonLine);
  file.close();
  if (written == 0) {
    return false;
  }

  m_lastHash = currentHash;
  m_eventCount++;
  return true;
}

String BlackboxLogger::exportJson() const {
  if (!LittleFS.exists(BLACKBOX_FILE_PATH)) {
    return "[]";
  }

  File file = LittleFS.open(BLACKBOX_FILE_PATH, FILE_READ);
  if (!file) {
    return "[]";
  }

  String out = "[";
  bool first = true;
  while (file.available()) {
    String line = file.readStringUntil('\n');
    line.trim();
    if (line.length() == 0) {
      continue;
    }
    if (!first) {
      out += ",";
    }
    out += line;
    first = false;
  }
  file.close();
  out += "]";
  return out;
}

bool BlackboxLogger::simulateTamper() {
  if (!LittleFS.exists(BLACKBOX_FILE_PATH)) {
    return false;
  }

  File readFile = LittleFS.open(BLACKBOX_FILE_PATH, FILE_READ);
  if (!readFile) {
    return false;
  }

  String contents;
  bool tampered = false;
  while (readFile.available()) {
    String line = readFile.readStringUntil('\n');
    line.trim();
    if (line.length() == 0) {
      continue;
    }
    if (!tampered) {
      const char* key = "\"peak_g_mg\":";
      int keyPos = line.indexOf(key);
      if (keyPos >= 0) {
        int valStart = keyPos + strlen(key);
        int valEnd = line.indexOf(',', valStart);
        if (valEnd > valStart) {
          long origVal = line.substring(valStart, valEnd).toInt();
          long fakeVal = origVal + 999;
          line = line.substring(0, valStart) + String(fakeVal) + line.substring(valEnd);
          tampered = true;
        }
      }
    }
    contents += line + "\n";
  }
  readFile.close();

  if (!tampered) {
    return false;
  }

  String tmpPath = String(BLACKBOX_FILE_PATH) + ".tmp";
  File writeFile = LittleFS.open(tmpPath, FILE_WRITE);
  if (!writeFile) {
    return false;
  }
  size_t written = writeFile.print(contents);
  writeFile.close();
  if (written != contents.length()) {
    LittleFS.remove(tmpPath);
    return false;
  }
  if (!LittleFS.rename(tmpPath, BLACKBOX_FILE_PATH)) {
    LittleFS.remove(tmpPath);
    return false;
  }
  return true;
}
