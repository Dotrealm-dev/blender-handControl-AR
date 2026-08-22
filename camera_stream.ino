/*
  camera_stream_sta.ino
  ESP32-CAM (AI-Thinker) — ต่อเป็น WiFi Client (STA) เข้ากับ ESP8266 Router
  (แทนที่จะเปิด AP เอง เพราะตอนนี้ ESP8266 ทำหน้าที่ Router แทนแล้ว)

  วิธีใช้:
    1. Upload esp8266_router.ino ไปที่บอร์ด ESP8266 ก่อน แล้วเปิดใช้งาน
    2. Upload ไฟล์นี้ไปที่ ESP32-CAM
    3. เปิด Serial Monitor (115200) เพื่อดู IP ที่ ESP32-CAM ได้รับจาก ESP8266
    4. แก้ ESP32_STREAM_URL ใน hand_tracker_ap.py ให้ตรงกับ IP นั้น
       (ไม่ใช่ 192.168.4.1 อีกต่อไป เพราะ IP นั้นเป็นของ ESP8266 Router)
*/

#include "esp_camera.h"
#include <WiFi.h>
#include "esp_http_server.h"
#include "img_converters.h"
#include "soc/soc.h"
#include "soc/rtc_cntl_reg.h"

// ==================== WiFi (เชื่อมต่อไปที่ ESP8266 Router) ====================
#define WIFI_SSID "ESP32-CAM-TRACKER"
#define WIFI_PASSWORD "1234567890"
#define WIFI_TIMEOUT_SEC 20

// ==================== Pin Map: AI-Thinker ====================
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22

httpd_handle_t stream_httpd = NULL;

static const char *STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=frame";
static const char *STREAM_BOUNDARY = "\r\n--frame\r\n";
static const char *STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static esp_err_t stream_handler(httpd_req_t *req)
{
    camera_fb_t *fb = NULL;
    esp_err_t res = ESP_OK;
    size_t jpg_buf_len = 0;
    uint8_t *jpg_buf = NULL;
    char part_buf[64];

    res = httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
    if (res != ESP_OK)
        return res;

    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    httpd_resp_set_hdr(req, "Cache-Control", "no-cache, no-store, must-revalidate");

    while (true)
    {
        fb = esp_camera_fb_get();
        if (!fb)
        {
            res = ESP_FAIL;
            break;
        }

        if (fb->format != PIXFORMAT_JPEG)
        {
            bool jpeg_converted = frame2jpg(fb, 80, &jpg_buf, &jpg_buf_len);
            esp_camera_fb_return(fb);
            fb = NULL;
            if (!jpeg_converted)
            {
                res = ESP_FAIL;
                break;
            }
        }
        else
        {
            jpg_buf_len = fb->len;
            jpg_buf = fb->buf;
        }

        if (res == ESP_OK)
            res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
        if (res == ESP_OK)
        {
            size_t hlen = snprintf(part_buf, 64, STREAM_PART, jpg_buf_len);
            res = httpd_resp_send_chunk(req, part_buf, hlen);
        }
        if (res == ESP_OK)
            res = httpd_resp_send_chunk(req, (const char *)jpg_buf, jpg_buf_len);

        if (fb)
        {
            esp_camera_fb_return(fb);
            fb = NULL;
            jpg_buf = NULL;
        }
        else if (jpg_buf)
        {
            free(jpg_buf);
            jpg_buf = NULL;
        }

        if (res != ESP_OK)
            break;
    }
    return res;
}

static esp_err_t index_handler(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/plain");
    char response[200];
    snprintf(response, sizeof(response),
             "ESP32-CAM Hand Tracker (STA mode)\nIP: %s\nStream: http://%s/stream\n",
             WiFi.localIP().toString().c_str(), WiFi.localIP().toString().c_str());
    return httpd_resp_send(req, response, strlen(response));
}

void startCameraServer()
{
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.server_port = 80;
    config.max_uri_handlers = 2;

    httpd_uri_t index_uri = {.uri = "/", .method = HTTP_GET, .handler = index_handler, .user_ctx = NULL};
    httpd_uri_t stream_uri = {.uri = "/stream", .method = HTTP_GET, .handler = stream_handler, .user_ctx = NULL};

    Serial.print("[HTTP] Starting server... ");
    if (httpd_start(&stream_httpd, &config) == ESP_OK)
    {
        httpd_register_uri_handler(stream_httpd, &index_uri);
        httpd_register_uri_handler(stream_httpd, &stream_uri);
        Serial.println("✓");
    }
    else
    {
        Serial.println("✗ FAILED");
    }
}

void setup()
{
    WRITE_PERI_REG(RTC_CNTL_BROWN_OUT_REG, 0);

    Serial.begin(115200);
    delay(1000);
    Serial.println("\n\n=== ESP32-CAM (STA mode -> ESP8266 Router) ===");

    // ==================== Camera Init ====================
    Serial.print("[Camera] Init... ");
    camera_config_t config;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer = LEDC_TIMER_0;
    config.pin_d0 = Y2_GPIO_NUM;
    config.pin_d1 = Y3_GPIO_NUM;
    config.pin_d2 = Y4_GPIO_NUM;
    config.pin_d3 = Y5_GPIO_NUM;
    config.pin_d4 = Y6_GPIO_NUM;
    config.pin_d5 = Y7_GPIO_NUM;
    config.pin_d6 = Y8_GPIO_NUM;
    config.pin_d7 = Y9_GPIO_NUM;
    config.pin_xclk = XCLK_GPIO_NUM;
    config.pin_pclk = PCLK_GPIO_NUM;
    config.pin_vsync = VSYNC_GPIO_NUM;
    config.pin_href = HREF_GPIO_NUM;
#if defined(CAMERA_PIN_SIOD) || defined(SOC_LCDCAM_CAM_SUPPORTED)
    config.pin_sccb_sda = SIOD_GPIO_NUM;
    config.pin_sccb_scl = SIOC_GPIO_NUM;
#else
    config.pin_sscb_sda = SIOD_GPIO_NUM;
    config.pin_sscb_scl = SIOC_GPIO_NUM;
#endif
    config.pin_pwdn = PWDN_GPIO_NUM;
    config.pin_reset = RESET_GPIO_NUM;
    config.xclk_freq_hz = 20000000;
    config.pixel_format = PIXFORMAT_JPEG;

    if (psramFound())
    {
        config.frame_size = FRAMESIZE_QVGA;
        config.jpeg_quality = 12;
        config.fb_count = 2;
    }
    else
    {
        config.frame_size = FRAMESIZE_QVGA;
        config.jpeg_quality = 15;
        config.fb_count = 1;
    }

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK)
    {
        Serial.printf("✗ FAILED (0x%x)\n", err);
        return;
    }
    Serial.println("✓");

    sensor_t *s = esp_camera_sensor_get();
    if (s)
    {
        s->set_vflip(s, 1);
        s->set_hmirror(s, 1);
    }

    // ==================== WiFi STA (ต่อไปที่ ESP8266 Router) ====================
    Serial.printf("[WiFi] Connecting to \"%s\"...\n", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    int attempts = 0;
    int max_attempts = WIFI_TIMEOUT_SEC * 10;
    while (WiFi.status() != WL_CONNECTED && attempts < max_attempts)
    {
        delay(100);
        Serial.print(".");
        attempts++;
    }
    Serial.println();

    if (WiFi.status() == WL_CONNECTED)
    {
        Serial.println("✓ Connected to ESP8266 Router!");
        Serial.printf("  ESP32-CAM IP: %s\n", WiFi.localIP().toString().c_str());
        Serial.println("\n========================================");
        Serial.printf("  Stream URL: http://%s/stream\n", WiFi.localIP().toString().c_str());
        Serial.println("========================================\n");
        Serial.println("⚠️  แก้ ESP32_STREAM_URL ใน hand_tracker_ap.py ให้ตรงกับ IP ข้างบนนี้!");
        startCameraServer();
    }
    else
    {
        Serial.println("✗ WiFi connect FAILED!");
        Serial.println("  → เช็คว่า ESP8266 Router เปิดอยู่และตั้งชื่อ/รหัสตรงกันไหม");
    }
}

void loop()
{
    if (WiFi.status() != WL_CONNECTED)
    {
        Serial.println("[WiFi] Reconnecting...");
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        delay(5000);
    }
    delay(100);
}
