/*
 * ESP32 Whatsminer monitor (watchdog-safe)
 * Before uploading, edit the Configuration block below.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClient.h>
#include <ArduinoJson.h>
#include <esp_system.h>
#include <esp_task_wdt.h>

// ---- Configuration (edit these) ----
const char* WIFI_SSID = "77";
const char* WIFI_PASS = "12345677";
const char* SERVER_URL = "http://5.202.5.144:2727/api/report";
const char* SERVER_ESP_URL = "http://5.202.5.144:2727/api/esp";
const char* SERVER_CMD_URL = "http://5.202.5.144:2727/api/esp/command";
const char* ESP_TOKEN = "851290b4781ea7b0f1ad0a1614575683cc23f55f802140fa";

const int MAX_MINERS = 40;
const unsigned long POLL_INTERVAL_MS = 10000;
const unsigned long ESP_INFO_INTERVAL_MS = 30000;

const uint8_t DHT_PIN = 4;
const uint8_t RELAY1_PIN = 26;
const uint8_t RELAY2_PIN = 27;
const bool RELAY_ACTIVE_LOW = true;

// ---- runtime stats ----
int gLastReportCode = 0;
unsigned long gLastPollMs = 0;
int gLastMinersOk = 0;
unsigned long gLastEspInfoAt = 0;
uint32_t gHeapBootFree = 0;
uint32_t gMinFreeHeap = 0xFFFFFFFF;
int gCpuLoadPct = 0;
unsigned long gPostEspMs = 0;
int gLastRefreshSeq = 0;
int gManualRefresh = 0;
bool gRelay1 = false;
bool gRelay2 = false;
IPAddress gMinerIps[MAX_MINERS];
int gMinerCount = 0;
unsigned long gLastScanAttemptMs = 0;
const unsigned long DISCOVERY_RETRY_MS = 60000;

// ---- DHT11 (bit-bang, no library) ----
int readDht11(float& tempC, float& hum) {
  uint8_t data[5] = {0, 0, 0, 0, 0};
  pinMode(DHT_PIN, OUTPUT);
  digitalWrite(DHT_PIN, LOW);
  delay(20);
  noInterrupts();
  digitalWrite(DHT_PIN, HIGH);
  pinMode(DHT_PIN, INPUT_PULLUP);
  delayMicroseconds(20);
  unsigned long t = micros();
  while (digitalRead(DHT_PIN) == HIGH) { if (micros() - t > 300) { interrupts(); return 1; } }
  t = micros();
  while (digitalRead(DHT_PIN) == LOW) { if (micros() - t > 300) { interrupts(); return 2; } }
  t = micros();
  while (digitalRead(DHT_PIN) == HIGH) { if (micros() - t > 300) { interrupts(); return 1; } }
  for (int i = 0; i < 40; i++) {
    t = micros();
    while (digitalRead(DHT_PIN) == LOW) { if (micros() - t > 120) { interrupts(); return 3; } }
    t = micros();
    while (digitalRead(DHT_PIN) == HIGH) { if (micros() - t > 150) { interrupts(); return 3; } }
    data[i / 8] <<= 1;
    if (micros() - t > 40) data[i / 8] |= 1;
  }
  interrupts();
  if ((uint8_t)(data[0] + data[1] + data[2] + data[3]) != data[4]) return 4;
  hum = data[0] + data[1] * 0.1;
  tempC = (data[3] & 0x80) ? -((data[2] + (data[3] & 0x7F) * 0.1)) : (data[2] + data[3] * 0.1);
  return 0;
}

// ---- helpers ----
bool readNewFrame(WiFiClient& client, String& out, unsigned long timeoutMs) {
  unsigned long start = millis();
  uint8_t hdr[4];
  int got = 0;
  while (got < 4 && millis() - start < timeoutMs) {
    if (client.available()) hdr[got++] = client.read();
    else { delay(1); esp_task_wdt_reset(); }
  }
  if (got < 4) return false;
  uint32_t len = hdr[0] | (hdr[1] << 8) | (hdr[2] << 16) | (hdr[3] << 24);
  if (len == 0 || len > 65536) return false;
  out = "";
  out.reserve(len + 1);
  start = millis();
  while (out.length() < len && millis() - start < timeoutMs) {
    if (client.available()) out += (char)client.read();
    else { delay(1); esp_task_wdt_reset(); }
  }
  return out.length() == len;
}

bool sendNewCommand(const char* ip, const char* jsonCmd, String& resp) {
  WiFiClient client;
  client.setTimeout(1);
  if (!client.connect(ip, 4433, 100)) return false;
  String cmd = jsonCmd;
  uint32_t len = cmd.length();
  client.write((const uint8_t*)&len, 4);
  client.print(cmd);
  bool ok = readNewFrame(client, resp, 8000);
  client.stop();
  return ok;
}

bool sendOldCommand(const char* ip, const char* jsonCmd, String& resp) {
  WiFiClient client;
  client.setTimeout(1);
  if (!client.connect(ip, 4028, 100)) return false;
  client.print(jsonCmd);
  client.print("\n");
  resp = "";
  unsigned long start = millis();
  unsigned long lastData = millis();
  while (millis() - start < 8000) {
    if (client.available()) {
      resp += (char)client.read();
      lastData = millis();
    } else {
      if (!client.connected()) break;
      if (millis() - lastData > 1500) break;
      delay(1);
      esp_task_wdt_reset();
    }
  }
  client.stop();
  return resp.length() > 0;
}

bool fetchNew(const char* ip, DynamicJsonDocument& out) {
  String resp;
  if (!sendNewCommand(ip, "{\"cmd\":\"get.miner.status\",\"param\":\"summary+pools+edevs\"}", resp)) return false;
  DynamicJsonDocument doc(8192);
  DeserializationError err = deserializeJson(doc, resp);
  if (err) return false;
  if (!doc.containsKey("msg")) return false;
  if (doc.containsKey("code")) {
    int c = doc["code"].as<int>();
    if (c != 0) return false;
  }
  JsonObject msg = doc["msg"];
  if (!msg.containsKey("summary") && !msg.containsKey("pools")) return false;

  String devResp;
  sendNewCommand(ip, "{\"cmd\":\"get.device.info\",\"param\":\"error-code\"}", devResp);
  DynamicJsonDocument devDoc(8192);
  deserializeJson(devDoc, devResp);

  out.clear();
  out["api"] = "new";
  if (msg.containsKey("summary")) out["summary"] = msg["summary"];
  if (msg.containsKey("pools")) out["pools"] = msg["pools"];
  if (msg.containsKey("edevs")) out["edevs"] = msg["edevs"];
  if (devDoc.containsKey("msg")) out["device_info"] = devDoc["msg"];
  return true;
}

bool fetchOld(const char* ip, DynamicJsonDocument& out) {
  String r1, r2, r3;
  if (!sendOldCommand(ip, "{\"cmd\":\"summary\"}", r1)) return false;
  sendOldCommand(ip, "{\"cmd\":\"pools\"}", r2);
  if (!sendOldCommand(ip, "{\"cmd\":\"edevs\"}", r3) || r3.indexOf("{") < 0) {
    sendOldCommand(ip, "{\"cmd\":\"devs\"}", r3);
  }

  DynamicJsonDocument d1(8192), d2(8192), d3(8192);
  deserializeJson(d1, r1);
  deserializeJson(d2, r2);
  deserializeJson(d3, r3);

  out.clear();
  out["api"] = "old";
  if (d1.containsKey("Msg") && d1["Msg"].is<JsonObject>()) out["summary"] = d1["Msg"];
  else if (d1.containsKey("SUMMARY")) out["summary"] = d1["SUMMARY"];
  else if (d1.containsKey("summary")) out["summary"] = d1["summary"];
  if (d2.containsKey("POOLS")) out["pools"] = d2["POOLS"];
  else if (d2.containsKey("pools")) out["pools"] = d2["pools"];
  if (d3.containsKey("DEVS")) out["edevs"] = d3["DEVS"];
  else if (d3.containsKey("edevs")) out["edevs"] = d3["edevs"];

  return true;
}

int postJsonWithRetry(const char* url, const String& body, const char* tag, const char* ip) {
  const int tries = 4;
  int code = -1;
  for (int attempt = 1; attempt <= tries; attempt++) {
    if (WiFi.status() != WL_CONNECTED) { code = -101; break; }
    WiFiClient client;
    HTTPClient http;
    http.setTimeout(3000);
    http.begin(client, url);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-ESP-Token", ESP_TOKEN);
    code = http.POST(body);
    String err = (code <= 0) ? HTTPClient::errorToString(code) : "";
    http.end();
    if (code > 0) {
      Serial.print(tag); Serial.print(" ");
      if (ip && ip[0]) { Serial.print(ip); Serial.print(" "); }
      Serial.print("-> HTTP "); Serial.print(code);
      if (attempt > 1) { Serial.print(" (try "); Serial.print(attempt); Serial.print(")"); }
      Serial.println();
      return code;
    }
    Serial.print(tag); Serial.print(" ");
    if (ip && ip[0]) { Serial.print(ip); Serial.print(" "); }
    Serial.print("-> HTTP "); Serial.print(code);
    Serial.print(" try "); Serial.print(attempt); Serial.print("/"); Serial.print(tries);
    if (err.length()) { Serial.print(" ["); Serial.print(err); Serial.print("]"); }
    Serial.println();
    if (attempt < tries) delay(700 * attempt);
    esp_task_wdt_reset();
  }
  Serial.print(tag); Serial.print(" ");
  if (ip && ip[0]) { Serial.print(ip); Serial.print(" "); }
  Serial.println("-> failed after retries");
  return code;
}

void postReport(const char* ip, DynamicJsonDocument& doc) {
  if (WiFi.status() != WL_CONNECTED) return;
  doc["ip"] = ip;
  doc["received_at"] = (double)millis() / 1000.0;
  String body;
  serializeJson(doc, body);
  gLastReportCode = postJsonWithRetry(SERVER_URL, body, "postReport", ip);
}

void applyRelayState(bool s1, bool s2) {
  gRelay1 = s1;
  gRelay2 = s2;
  int level1 = (s1 ? (RELAY_ACTIVE_LOW ? LOW : HIGH) : (RELAY_ACTIVE_LOW ? HIGH : LOW));
  int level2 = (s2 ? (RELAY_ACTIVE_LOW ? LOW : HIGH) : (RELAY_ACTIVE_LOW ? HIGH : LOW));
  digitalWrite(RELAY1_PIN, level1);
  digitalWrite(RELAY2_PIN, level2);
}

void postEspInfo() {
  if (WiFi.status() != WL_CONNECTED) return;
  DynamicJsonDocument d(2048);
  d["chip_id"] = String(ESP.getEfuseMac(), HEX);
  d["mac"] = WiFi.macAddress();
  d["ip"] = WiFi.localIP().toString();
  d["ssid"] = WiFi.SSID();
  d["bssid"] = WiFi.BSSIDstr();
  d["channel"] = WiFi.channel();
  d["rssi"] = WiFi.RSSI();
  uint32_t freeHeap = ESP.getFreeHeap();
  if (freeHeap < gMinFreeHeap) gMinFreeHeap = freeHeap;
  uint32_t bootFree = gHeapBootFree ? gHeapBootFree : freeHeap;
  uint32_t heapUsed = bootFree > freeHeap ? (bootFree - freeHeap) : 0;
  d["free_heap"] = freeHeap;
  d["heap_boot_free"] = bootFree;
  d["heap_used"] = heapUsed;
  d["heap_used_pct"] = (int)((heapUsed * 100UL) / (bootFree ? bootFree : 1));
  d["heap_min_free"] = gMinFreeHeap == 0xFFFFFFFF ? freeHeap : gMinFreeHeap;
  d["cpu_load"] = gCpuLoadPct;
  d["post_esp_ms"] = gPostEspMs;
  d["uptime"] = millis() / 1000;
  d["reset_reason"] = (int)esp_reset_reason();
  d["cpu_mhz"] = ESP.getCpuFreqMHz();
  d["flash_size"] = ESP.getFlashChipSize();
  d["sketch_size"] = ESP.getSketchSize();
  d["free_sketch"] = ESP.getFreeSketchSpace();
  d["sdk"] = ESP.getSdkVersion();
  d["poll_interval"] = POLL_INTERVAL_MS / 1000;
  d["miners_count"] = gMinerCount;
  String minerIps;
  for (int i = 0; i < gMinerCount; i++) {
    if (i) minerIps += ",";
    minerIps += gMinerIps[i].toString();
  }
  d["miner_ips"] = minerIps;
  IPAddress lip = WiFi.localIP();
  d["subnet"] = String(lip[0]) + "." + String(lip[1]) + "." + String(lip[2]) + ".";
  d["miners_ok"] = gLastMinersOk;
  d["last_poll_ms"] = gLastPollMs;
  d["last_report_code"] = gLastReportCode;
  d["build"] = __DATE__ " " __TIME__;
  d["relay1"] = gRelay1;
  d["relay2"] = gRelay2;
  float dhtT = 0;
  float dhtH = 0;
  int dhtErr = readDht11(dhtT, dhtH);
  d["dht_ok"] = (dhtErr == 0);
  d["dht_err"] = dhtErr;
  if (dhtErr == 0) {
    d["temp_c"] = dhtT;
    d["humidity"] = dhtH;
  }
  String body;
  serializeJson(d, body);
  postJsonWithRetry(SERVER_ESP_URL, body, "postEspInfo", "");
}

int fetchRefreshSeq() {
  if (WiFi.status() != WL_CONNECTED) return 0;
  WiFiClient client;
  HTTPClient http;
  http.begin(client, SERVER_CMD_URL);
  http.addHeader("X-ESP-Token", ESP_TOKEN);
  http.setTimeout(2000);
  int code = http.GET();
  int seq = 0;
  if (code == 200) {
    JsonDocument doc;
    if (!deserializeJson(doc, http.getString())) {
      seq = doc["refresh_seq"] | 0;
      if (doc.containsKey("relay") && doc["relay"].is<JsonObject>()) {
        JsonObject r = doc["relay"];
        bool s1 = r["1"] | false;
        bool s2 = r["2"] | false;
        applyRelayState(s1, s2);
      }
    }
  }
  http.end();
  return seq;
}

void ackRefresh(int seq) {
  if (WiFi.status() != WL_CONNECTED) return;
  WiFiClient client;
  HTTPClient http;
  String url = String(SERVER_CMD_URL) + "?ack=" + String(seq);
  http.begin(client, url);
  http.addHeader("X-ESP-Token", ESP_TOKEN);
  http.setTimeout(2000);
  http.GET();
  http.end();
}

bool probeMiner(IPAddress ip) {
  esp_task_wdt_reset();
  WiFiClient c;
  c.setTimeout(1);
  unsigned long t0 = millis();
  if (c.connect(ip, 4028, 100)) {
    c.print("{\"cmd\":\"summary\"}\n");
    String resp;
    unsigned long t = millis();
    while (millis() - t < 1200) {
      if (c.available()) {
        char ch = (char)c.read();
        resp += ch;
        if (resp.indexOf("STATUS") >= 0) break;
        if (resp.length() > 600) break;
      } else if (!c.connected()) {
        break;
      } else {
        delay(1);
        esp_task_wdt_reset();
      }
    }
    c.stop();
    if (resp.indexOf("STATUS") >= 0 || resp.indexOf("\"Msg\"") >= 0) return true;
  } else {
    unsigned long elapsed = millis() - t0;
    if (elapsed < 150) {
      WiFiClient c2;
      c2.setTimeout(1);
      if (c2.connect(ip, 4433, 200)) {
        const char* cmd = "{\"cmd\":\"get.miner.status\",\"param\":\"summary\"}";
        uint32_t len = strlen(cmd);
        c2.write((const uint8_t*)&len, 4);
        c2.print(cmd);
        uint8_t hdr[4];
        int got = 0;
        unsigned long t = millis();
        while (got < 4 && millis() - t < 1200) {
          if (c2.available()) hdr[got++] = c2.read();
          else if (!c2.connected()) break;
          else { delay(1); esp_task_wdt_reset(); }
        }
        c2.stop();
        if (got == 4) return true;
      }
    }
  }
  return false;
}

bool discoverMiners() {
  IPAddress local = WiFi.localIP();
  if (local[0] == 0 && local[1] == 0 && local[2] == 0 && local[3] == 0) return false;
  int found = 0;
  for (int x = 1; x <= 254 && found < MAX_MINERS; x++) {
    esp_task_wdt_reset();
    if (x == local[3]) continue;
    IPAddress ip(local[0], local[1], local[2], (uint8_t)x);
    if (probeMiner(ip)) {
      gMinerIps[found] = ip;
      found++;
      Serial.print("miner found: ");
      Serial.println(ip);
    }
    delay(2);
  }
  gMinerCount = found;
  Serial.print("miners discovered: ");
  Serial.println(gMinerCount);
  return found > 0;
}

void setup() {
  esp_task_wdt_config_t twdt_config = {
    .timeout_ms = 30000,
    .idle_core_mask = (1 << portNUM_PROCESSORS) - 1,
    .trigger_panic = true
  };
  esp_task_wdt_init(&twdt_config);
  esp_task_wdt_add(NULL);
  gHeapBootFree = ESP.getFreeHeap();
  pinMode(RELAY1_PIN, OUTPUT);
  pinMode(RELAY2_PIN, OUTPUT);
  digitalWrite(RELAY1_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);
  digitalWrite(RELAY2_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);
  Serial.begin(115200);
  delay(100);
  Serial.println();
  Serial.println("=== ESP32 miner monitor boot ===");

  WiFi.setAutoReconnect(true);
  WiFi.mode(WIFI_STA);
  Serial.print("connecting to WiFi: "); Serial.println(WIFI_SSID);
  while (WiFi.status() != WL_CONNECTED) {
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    unsigned long start = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - start < 30000) {
      delay(500);
      Serial.print(".");
      esp_task_wdt_reset();
    }
    Serial.println();
    if (WiFi.status() != WL_CONNECTED) {
      Serial.println("WiFi not found; wait 30s and try again");
      delay(30000);
      esp_task_wdt_reset();
    }
  }
  Serial.print("WiFi connected, IP: "); Serial.println(WiFi.localIP());
  postEspInfo();
  Serial.print("postEspInfo done, last report code: "); Serial.println(gLastReportCode);
  gLastEspInfoAt = millis();
  discoverMiners();
  gLastScanAttemptMs = millis();
}

void pollMiners() {
  unsigned long pollStart = millis();
  int okCount = 0;
  for (int i = 0; i < gMinerCount; i++) {
    esp_task_wdt_reset();
    String ipStr = gMinerIps[i].toString();
    const char* ip = ipStr.c_str();
    DynamicJsonDocument doc(8192);
    bool ok = fetchOld(ip, doc);
    if (!ok) {
      doc.clear();
      ok = fetchNew(ip, doc);
    }
    if (ok) {
      okCount++;
      postReport(ip, doc);
    } else {
      DynamicJsonDocument d(512);
      d["ip"] = ip;
      d["offline"] = true;
      d["error"] = "unreachable";
      postReport(ip, d);
    }
    delay(200);
  }
  gLastMinersOk = okCount;
  gLastPollMs = millis() - pollStart;
}

void loop() {
  esp_task_wdt_reset();
  if (WiFi.status() != WL_CONNECTED) {
    static unsigned long lastRetry = 0;
    if (lastRetry == 0 || millis() - lastRetry >= 30000) {
      lastRetry = millis();
      Serial.println("WiFi lost; trying to reconnect");
      WiFi.disconnect();
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
    delay(500);
    return;
  }
  if (gMinerCount == 0 && millis() - gLastScanAttemptMs >= DISCOVERY_RETRY_MS) {
    discoverMiners();
    gLastScanAttemptMs = millis();
  }
  int seq = fetchRefreshSeq();
  if (seq > gManualRefresh) gManualRefresh = seq;
  bool manual = gManualRefresh > gLastRefreshSeq;
  if (manual) gLastRefreshSeq = gManualRefresh;
  pollMiners();
  if (manual || gLastEspInfoAt == 0 || millis() - gLastEspInfoAt >= ESP_INFO_INTERVAL_MS) {
    unsigned long espStart = millis();
    postEspInfo();
    gPostEspMs = millis() - espStart;
    gLastEspInfoAt = millis();
  }
  if (manual) ackRefresh(gLastRefreshSeq);
  unsigned long busyMs = gLastPollMs + gPostEspMs;
  unsigned long cycleMs = busyMs + POLL_INTERVAL_MS;
  gCpuLoadPct = (int)((busyMs * 100UL) / (cycleMs ? cycleMs : 1));
  unsigned long waitStart = millis();
  unsigned long lastCheck = millis();
  while (millis() - waitStart < POLL_INTERVAL_MS) {
    delay(100);
    esp_task_wdt_reset();
    if (millis() - lastCheck >= 1000) {
      lastCheck = millis();
      int s = fetchRefreshSeq();
      if (s > gLastRefreshSeq) {
        gManualRefresh = s;
        break;
      }
    }
  }
}
