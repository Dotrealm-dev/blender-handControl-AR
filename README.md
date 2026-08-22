



https://github.com/user-attachments/assets/c8c07bc1-d7ca-4d13-bb51-197fed512bf3





# ESP32-CAM Or pHone // Hand Tracking → Blender Camera Control

ควบคุมกล้อง viewport ใน Blender ด้วยท่ามือ ผ่านภาพจาก ESP32-CAM

## ท่ามือ 4 แบบ

| ท่ามือ | การกระทำ |
|---|---|
| 🖐️ กำมือ แล้วเคลื่อนมือ | Orbit (หมุนกล้อง) |
| ✌️ ชี้ 2 นิ้ว (index+middle) แล้วเลื่อน | Pan (เลื่อนกล้อง) |
| 🤏 มือประกบ | Zoom เข้า-ออก |
| ☝️ ชี้นิ้วเดียวค้าง 0.5 วินาที | Reset View |

## ขั้นตอนติดตั้ง

### 1. ESP32-CAM
- เปิด `esp32/camera_stream.ino` ใน Arduino IDE
- ใส่ WiFi SSID/Password
- เลือกบอร์ด "AI Thinker ESP32-CAM"
- Upload แล้วดู IP จาก Serial Monitor

### 2. Python
```bash
pip install opencv-python mediapipe numpy
```
- แก้ `ESP32_STREAM_URL` ใน `python/hand_tracker.py` ให้ตรงกับ IP ของ ESP32-CAM
- รัน:
```bash
python python/hand_tracker.py
```

### 3. Blender Addon
- Blender > Edit > Preferences > Add-ons > Install...
- เลือกไฟล์ `blender_addon/__init__.py`
- เปิดใช้งาน addon
- ไปที่ 3D Viewport กด `N` เปิด side panel > แท็บ "Hand Track" > กด **Start**
- 

## หมายเหตุ
- รันสคริปต์ Python ก่อน แล้วค่อยกด Start ใน Blender (หรือสลับก็ได้ เพราะ UDP ไม่ต้องรอ handshake)
- ปรับค่าความไวได้ที่ `ORBIT_SENSITIVITY` / `PAN_SENSITIVITY` ในไฟล์ addon
- ถ้าภาพมืดหรือ mediapipe ตรวจจับมือไม่ได้ ให้เพิ่มแสงหรือขยับมือให้อยู่กลางเฟรม



## FOr phone คัดลอก IPv4 มาใช้  เช่น https://192.168.1.2:8080/video
