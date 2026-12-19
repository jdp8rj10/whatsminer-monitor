/*
 * ESP8266 Whatsminer monitor
 * Connects to WiFi "77", polls miners, posts to server.
 */

#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClient.h>
#include <ArduinoJson.h>

// ---- Configuration (edit these) ----
const char* WIFI_SSID = "77";
const char* WIFI_PASS = "12345677";
const char* SERVER_URL = "http://5.202.5.144:2727/api/report";

const char* MINER_IPS[] = {
  "192.168.69.250",
  "192.168.69.251",
  "192.168.69.252",
  "192.168.69.253"
};
const int MINER_COUNT = 4;

const unsigned long POLL_INTERVAL_MS = 10000;

// ---- helpers ----

bool readNewFrame(WiFiClient& client, String& out, unsigned long timeoutMs) {
  unsigned long start = millis();
  // read 4-byte length
  uint8_t hdr[4];
  int got = 0;
  while (got < 4 && millis() - start < timeoutMs) {
    if (client.available()) {
      hdr[got++] = client.read();
    } else {
      delay(1);
    }
  }
  if (got < 4) return false;
  uint32_t len = hdr[0] | (hdr[1] << 8) | (hdr[2] << 16) | (hdr[3] << 24);
  if (len == 0 || len > 65536) return false;
  out = "";
  out.reserve(len + 1);
  start = millis();
  while (out.length() < len && millis() - start < timeoutMs) {
    if (client.available()) {
      out += (char)client.read();
    } else {
      delay(1);
    }
  }
  return out.length() == len;
}

bool sendNewCommand(const char* ip, const char* jsonCmd, String& resp) {
  WiFiClient client;
  client.setTimeout(5000);
  if (!client.connect(ip, 4433)) return false;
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
  client.setTimeout(5000);
  if (!client.connect(ip, 4028)) return false;
  client.print(jsonCmd);
  client.print("\n");
  // read until close or timeout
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
    }
  }
  client.stop();
  return resp.length() > 0;
}

// Try new API first
bool fetchNew(const char* ip, DynamicJsonDocument& out) {
  String resp;
  if (!sendNewCommand(ip, "{\"cmd\":\"get.miner.status\",\"param\":\"summary+pools+edevs\"}", resp)) return false;
  DynamicJsonDocument doc(16384);
  DeserializationError err = deserializeJson(doc, resp);
  if (err) return false;
  if (doc["code"] != 0 && doc["code"] != nullptr) {
    // some firmwares may omit; continue if msg present
  }
  // device info (errors)
  String devResp;
  sendNewCommand(ip, "{\"cmd\":\"get.device.info\",\"param\":\"error-code\"}", devResp);
  DynamicJsonDocument devDoc(8192);
  deserializeJson(devDoc, devResp);

  out.clear();
  out["api"] = "new";
  if (doc.containsKey("msg")) {
    JsonObject msg = doc["msg"];
    if (msg.containsKey("summary")) out["summary"] = msg["summary"];
    if (msg.containsKey("pools")) out["pools"] = msg["pools"];
    if (msg.containsKey("edevs")) out["edevs"] = msg["edevs"];
  }
  if (devDoc.containsKey("msg")) out["device_info"] = devDoc["msg"];
  else if (devDoc.containsKey("msg")) out["errors"] = devDoc["msg"];
  return true;
}

bool fetchOld(const char* ip, DynamicJsonDocument& out) {
  // summary
  String r1, r2, r3;
  if (!sendOldCommand(ip, "{\"cmd\":\"summary\"}", r1)) return false;
  // pools
  sendOldCommand(ip, "{\"cmd\":\"pools\"}", r2);
  // edevs
  sendOldCommand(ip, "{\"cmd\":\"edevs\"}", r3);

  DynamicJsonDocument d1(8192), d2(8192), d3(8192);
  deserializeJson(d1, r1);
  deserializeJson(d2, r2);
  deserializeJson(d3, r3);

  out.clear();
  out["api"] = "old";
  // old summary is array under SUMMARY
  if (d1.containsKey("SUMMARY")) out["summary"] = d1["SUMMARY"];
  else if (d1.containsKey("summary")) out["summary"] = d1["summary"];
  if (d2.containsKey("POOLS")) out["pools"] = d2["POOLS"];
  else if (d2.containsKey("pools")) out["pools"] = d2["pools"];
  if (d3.containsKey("DEVS")) out["edevs"] = d3["DEVS"];
  else if (d3.containsKey("edevs")) out["edevs"] = d3["edevs"];

  // try error code
  String re;
  if (sendOldCommand(ip, "{\"cmd\":\"get_error_code\"}", re)) {
    DynamicJsonDocument de(4096);
    if (!deserializeJson(de, re)) out["errors"] = de;
  }
  return true;
}

void postReport(const char* ip, DynamicJsonDocument& doc) {
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  // add ip
  doc["ip"] = ip;
  doc["received_at"] = (double)millis() / 1000.0;
  String body;
  serializeJson(doc, body);
  int code = http.POST(body);
  http.end();
  (void)code;
}

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    delay(500);
  }
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.reconnect();
    delay(2000);
    return;
  }
  for (int i = 0; i < MINER_COUNT; i++) {
    const char* ip = MINER_IPS[i];
    DynamicJsonDocument doc(16384);
    bool ok = fetchNew(ip, doc);
    if (!ok) {
      doc.clear();
      ok = fetchOld(ip, doc);
    }
    if (ok) {
      postReport(ip, doc);
    } else {
      // post offline marker
      DynamicJsonDocument d(512);
      d["ip"] = ip;
      d["offline"] = true;
      d["error"] = "unreachable";
      postReport(ip, d);
    }
    delay(200);
  }
  delay(POLL_INTERVAL_MS);
}
