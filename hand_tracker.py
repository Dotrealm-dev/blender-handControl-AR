"""
hand_tracker_phone.py  (v5 — no flick, ท่ากำมือแม่นขึ้น, ซูมสองมือคำนวณถูกต้อง)
รับภาพจากมือถือ (MJPEG, เช่นแอป IP Webcam) -> MediaPipe -> UDP -> Blender addon

สิ่งที่แก้จาก v4:
  1. เอาระบบ "สะบัด/flick" ออกทั้งหมด -> กำมือ = หมุนตรงตามมือเสมอ (เหมือน v3)
     ความไว (sensitivity) ของ pan/zoom ย้ายไปปรับที่ฝั่ง Blender addon แทน
     (มี slider ใน N-panel ไม่ต้องมาแก้ค่าฝั่งนี้)
  2. ท่ากำมือติดยากขึ้นบางที -> เปลี่ยนวิธีเช็คนิ้วงอ/เหยียด จากเดิมเทียบ
     "แกน y ปลายนิ้ว vs ข้อนิ้ว" (พังง่ายถ้ามือเอียง/หมุนตามมุมกล้องมือถือ)
     เป็น "ระยะห่างจากข้อมือ" แทน (ทนต่อการเอียงมือในเฟรมได้ดีกว่ามาก)
     พร้อมเพิ่ม margin กันขอบๆ + smoothing (โหวตจากหลายเฟรม) กันอาการสั่น/หลุด
  3. ซูมสองมือ "ไม่มีอะไรเกิดขึ้น" ที่เจอ เกิดจากคำนวณระยะห่างสองมือแบบผสม
     พิกัด x/y ที่ normalize คนละสเกลกัน (ภาพไม่ใช่จัตุรัส) ทำให้ค่าที่ได้ไม่
     สัมพันธ์กับ TWO_HAND_ZOOM_MIN/MAX ที่ตั้งไว้ -> แก้ให้แปลงเป็นพิกัดจริง
     ตามสัดส่วนภาพก่อนคำนวณระยะ แล้วปรับช่วง min/max ให้ใช้งานได้จริง

ติดตั้ง dependency:
    pip install opencv-python mediapipe numpy

ค่าที่อาจต้องลองปรับหน้างานจริง:
    - FOLD_MARGIN : ยิ่งสูง ยิ่งต้องเหยียดนิ้วชัดๆ ถึงจะนับว่า "เหยียด"
      (ถ้ากำมือแล้วยังไม่ค่อยติด ลองเพิ่มค่านี้ขึ้นอีกนิด)
    - FINGER_SMOOTH_FRAMES : จำนวนเฟรมที่ใช้โหวตกันสั่น ยิ่งเยอะยิ่งนิ่งแต่หน่วงขึ้น
    - TWO_HAND_ZOOM_MIN / MAX : ระยะห่างสองมือ (หน่วย "เท่าของความกว้างเฟรม")
      ลองประกบมือใกล้สุด/กางไกลสุดหน้ากล้องจริงแล้วดูตัวเลขในหน้าต่างแสดงผล
"""

import cv2
import json
import socket
import time
import math
import threading
from collections import deque
import mediapipe as mp

# ---------- ตั้งค่า ----------
PHONE_STREAM_URL = "http://192.168.4.3:8080/video"   # เปลี่ยนเป็น IP ของมือถือ

UDP_IP = "127.0.0.1"
UDP_PORT = 7770

RESET_HOLD_SECONDS = 0.5
SMOOTHING = 0.5

HAND_PREFERENCE = "any"

THUMB_STRAIGHT_ANGLE_DEG = 150

# ---------- ความแม่นการจับนิ้ว ----------
FOLD_MARGIN = 1.12            # ปลายนิ้วต้องไกลจากข้อมือกว่าข้อกลาง*ค่านี้ ถึงนับว่าเหยียด
FINGER_SMOOTH_FRAMES = 3      # โหวตจากกี่เฟรมล่าสุด กันสั่น/กันหลุด

# ---------- ซูมสองมือ (หน่วย: เท่าของความกว้างเฟรม) ----------
TWO_HAND_ZOOM_MIN = 0.20   # สองมือประกบใกล้สุด -> ซูม 0.0
TWO_HAND_ZOOM_MAX = 0.90   # สองมือกางไกลสุด    -> ซูม 1.0

# ---------- ตั้งค่าความเร็ว (ปรับได้) ----------
PROCESS_WIDTH = 480     # ความกว้างภาพตอนส่งเข้า MediaPipe (เล็ก = เร็ว)
DISPLAY_WIDTH = 480     # ความกว้างหน้าต่างที่โชว์ (เล็ก = เร็ว)

mp_hands = mp.solutions.hands
hands = mp_hands.Hands(
    max_num_hands=2,
    min_detection_confidence=0.6,
    min_tracking_confidence=0.6,
)

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


# ==================== ตัวอ่านเฟรมแบบไม่ค้างคิว ====================
class FreshestFrame:
    """
    อ่านจาก VideoCapture ใน thread แยกตลอดเวลา แล้วเก็บไว้แค่ "เฟรมล่าสุด"
    ทับของเก่าทิ้งเสมอ กัน delay สะสม (ปัญหาคลาสสิกของ MJPEG stream ผ่าน OpenCV)
    """

    def __init__(self, url):
        self.cap = cv2.VideoCapture(url)
        try:
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        self.lock = threading.Lock()
        self.frame = None
        self.stopped = False
        self.new_frame_event = threading.Event()
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self):
        while not self.stopped:
            ok, frame = self.cap.read()
            if not ok:
                time.sleep(0.005)
                continue
            with self.lock:
                self.frame = frame
            self.new_frame_event.set()

    def read(self, timeout=1.0):
        got = self.new_frame_event.wait(timeout)
        if not got:
            with self.lock:
                frame = self.frame
            return frame is not None, frame
        self.new_frame_event.clear()
        with self.lock:
            frame = self.frame
        return frame is not None, frame

    def isOpened(self):
        return self.cap.isOpened()

    def release(self):
        self.stopped = True
        self.thread.join(timeout=1.0)
        self.cap.release()


def dist(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def dist_frame_aware(a, b, frame_w, frame_h):
    """ระยะห่างจริงตามสัดส่วนภาพ (แปลง normalized coord -> pixel ก่อน แล้ว
    normalize กลับด้วยความกว้างเฟรม) กันปัญหาภาพไม่เป็นจัตุรัสทำให้ค่าเพี้ยน"""
    px_dx = (a.x - b.x) * frame_w
    px_dy = (a.y - b.y) * frame_h
    return math.hypot(px_dx, px_dy) / frame_w


def angle_deg(p1, p2, p3):
    v1 = (p1.x - p2.x, p1.y - p2.y)
    v2 = (p3.x - p2.x, p3.y - p2.y)
    dot = v1[0] * v2[0] + v1[1] * v2[1]
    m1 = math.hypot(*v1)
    m2 = math.hypot(*v2)
    if m1 < 1e-6 or m2 < 1e-6:
        return 180.0
    cos_a = max(-1.0, min(1.0, dot / (m1 * m2)))
    return math.degrees(math.acos(cos_a))


def get_finger_states(lm):
    """เช็คนิ้วเหยียด/งอ จากระยะห่างถึงข้อมือ แทนแกน y ตรงๆ
    -> ทนต่อมือเอียง/หมุนในเฟรมได้ดีกว่ามาก (กล้องมือถือมักไม่ได้ถ่ายมือตั้งตรง)"""
    wrist = lm[0]
    states = []

    thumb_angle = angle_deg(lm[2], lm[3], lm[4])
    states.append(1 if thumb_angle > THUMB_STRAIGHT_ANGLE_DEG else 0)

    tips = [8, 12, 16, 20]
    pips = [6, 10, 14, 18]
    for tip, pip in zip(tips, pips):
        tip_d = dist(lm[tip], wrist)
        pip_d = dist(lm[pip], wrist)
        states.append(1 if tip_d > pip_d * FOLD_MARGIN else 0)
    return states


class GestureState:
    def __init__(self):
        self.prev_pos = None
        self.smooth_pos = None
        self.index_hold_start = None
        self.reset_sent = False
        self.finger_history = deque(maxlen=FINGER_SMOOTH_FRAMES)

    def reset_tracking(self):
        self.prev_pos = None
        self.smooth_pos = None


def stable_fingers(raw_fingers, state: GestureState):
    """โหวตจากหลายเฟรมล่าสุด กันอาการสั่น/หลุดเป็นเฟรมๆ ของท่ามือ"""
    state.finger_history.append(raw_fingers)
    hist = state.finger_history
    if len(hist) < hist.maxlen:
        return raw_fingers
    result = []
    for i in range(5):
        votes = sum(f[i] for f in hist)
        result.append(1 if votes > len(hist) / 2 else 0)
    return result


def classify(lm, state: GestureState):
    raw_fingers = get_finger_states(lm)
    fingers = stable_fingers(raw_fingers, state)
    wrist = lm[0]

    if fingers == [0, 1, 0, 0, 0]:
        now = time.time()
        if state.index_hold_start is None:
            state.index_hold_start = now
        elif not state.reset_sent and (now - state.index_hold_start) >= RESET_HOLD_SECONDS:
            state.reset_sent = True
            state.reset_tracking()
            return {"type": "reset"}
        state.reset_tracking()
        return {"type": "idle"}
    else:
        state.index_hold_start = None
        state.reset_sent = False

    if fingers == [0, 0, 0, 0, 0]:
        return _delta_gesture("orbit", (wrist.x, wrist.y), state)

    if fingers[1] == 1 and fingers[2] == 1 and fingers[3] == 0 and fingers[4] == 0:
        mid_x = (lm[8].x + lm[12].x) / 2
        mid_y = (lm[8].y + lm[12].y) / 2
        return _delta_gesture("pan", (mid_x, mid_y), state)

    # ท่าอื่นๆ ที่ไม่ตรงเงื่อนไข -> ไม่ทำอะไร (ซูมย้ายไปใช้สองมือแล้ว)
    state.reset_tracking()
    return {"type": "idle"}


def _delta_gesture(gtype, pos, state: GestureState):
    if state.smooth_pos is None:
        state.smooth_pos = pos
        state.prev_pos = pos
        return {"type": "idle"}

    sx = SMOOTHING * state.smooth_pos[0] + (1 - SMOOTHING) * pos[0]
    sy = SMOOTHING * state.smooth_pos[1] + (1 - SMOOTHING) * pos[1]
    state.smooth_pos = (sx, sy)

    dx = sx - state.prev_pos[0]
    dy = sy - state.prev_pos[1]
    state.prev_pos = (sx, sy)

    return {"type": gtype, "dx": round(dx, 5), "dy": round(dy, 5)}


def resize_keep_aspect(frame, target_width):
    h, w = frame.shape[:2]
    if w <= target_width:
        return frame
    scale = target_width / w
    new_size = (target_width, int(h * scale))
    return cv2.resize(frame, new_size, interpolation=cv2.INTER_AREA)


def main():
    global HAND_PREFERENCE

    print("\n" + "=" * 60)
    print("Phone Hand Tracker v5 (no flick, accurate fist + 2-hand zoom)")
    print("=" * 60)
    print(f"\n[*] Connecting to {PHONE_STREAM_URL}...")

    cap = FreshestFrame(PHONE_STREAM_URL)

    if not cap.isOpened():
        print(f"[!] เปิดสตรีมไม่ได้: {PHONE_STREAM_URL}")
        print("      ตรวจสอบว่ามือถือต่อ WiFi เดียวกัน และ URL/IP ถูกต้อง")
        return

    print("[✓] เชื่อมต่อสำเร็จ!")
    print(f"[*] UDP endpoint: {UDP_IP}:{UDP_PORT}")
    print(f"[*] Process width: {PROCESS_WIDTH}px")
    print("[*] กำมือ=หมุน | 2นิ้ว(ชี้+กลาง)=Pan | สองมือประกบเข้า/ออก=ซูม")
    print("[*] ความไวปรับได้ที่ N-panel ใน Blender | กด L/R/A เลือกมือ, Q=ออก")
    print("\n" + "=" * 60 + "\n")

    state = GestureState()
    fps_t0 = time.time()
    fps_count = 0
    fps_display = 0.0

    while True:
        ok, raw_frame = cap.read()
        if not ok or raw_frame is None:
            continue

        frame = resize_keep_aspect(raw_frame, PROCESS_WIDTH)
        frame = cv2.flip(frame, 1)
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = hands.process(rgb)
        frame_h, frame_w = frame.shape[:2]

        hand_list = results.multi_hand_landmarks or []
        num_hands = len(hand_list)

        payload = {"type": "idle"}
        used_label = "-"
        zoom_dist_debug = None

        if num_hands >= 2:
            # ---- โหมดซูม: สองมือประกบเข้า/กางออก ----
            c1 = hand_list[0].landmark[9]
            c2 = hand_list[1].landmark[9]
            raw = dist_frame_aware(c1, c2, frame_w, frame_h)
            zoom_dist_debug = raw
            raw = max(TWO_HAND_ZOOM_MIN, min(TWO_HAND_ZOOM_MAX, raw))
            norm = (raw - TWO_HAND_ZOOM_MIN) / (TWO_HAND_ZOOM_MAX - TWO_HAND_ZOOM_MIN)
            payload = {"type": "zoom", "value": round(norm, 4)}
            used_label = "Two-hand"
            state.reset_tracking()
            state.index_hold_start = None
            state.reset_sent = False
            for lm_set in hand_list:
                mp.solutions.drawing_utils.draw_landmarks(
                    frame, lm_set, mp_hands.HAND_CONNECTIONS
                )

        elif num_hands == 1:
            handed_label = "Any"
            if results.multi_handedness:
                handed_label = results.multi_handedness[0].classification[0].label

            want_ok = (
                HAND_PREFERENCE == "any"
                or (HAND_PREFERENCE == "left" and handed_label == "Left")
                or (HAND_PREFERENCE == "right" and handed_label == "Right")
            )

            if want_ok:
                lm = hand_list[0].landmark
                payload = classify(lm, state)
                used_label = handed_label
                mp.solutions.drawing_utils.draw_landmarks(
                    frame, hand_list[0], mp_hands.HAND_CONNECTIONS
                )
            else:
                state.reset_tracking()
                state.index_hold_start = None
                state.reset_sent = False
        else:
            state.reset_tracking()
            state.index_hold_start = None
            state.reset_sent = False

        if payload["type"] != "idle":
            sock.sendto(json.dumps(payload).encode(), (UDP_IP, UDP_PORT))

        # ---- FPS counter ----
        fps_count += 1
        if time.time() - fps_t0 >= 1.0:
            fps_display = fps_count / (time.time() - fps_t0)
            fps_count = 0
            fps_t0 = time.time()

        disp = resize_keep_aspect(frame, DISPLAY_WIDTH)

        cv2.putText(disp, f"Gesture: {payload['type']}", (10, 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.putText(disp, f"Hand: {HAND_PREFERENCE} ({used_label})  FPS: {fps_display:.1f}",
                    (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 2)
        if payload["type"] == "zoom":
            cv2.putText(disp, f"zoom: {payload['value']:.2f}  raw_dist: {zoom_dist_debug:.2f}",
                        (10, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 200, 0), 2)
        cv2.putText(disp, "[L]eft [R]ight [A]ny [Q]uit",
                    (10, disp.shape[0] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (150, 150, 150), 1)

        cv2.imshow("Hand Tracker", disp)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        elif key == ord("l"):
            HAND_PREFERENCE = "left"
            state.reset_tracking()
            print("[*] เปลี่ยนเป็นใช้มือซ้ายเท่านั้น")
        elif key == ord("r"):
            HAND_PREFERENCE = "right"
            state.reset_tracking()
            print("[*] เปลี่ยนเป็นใช้มือขวาเท่านั้น")
        elif key == ord("a"):
            HAND_PREFERENCE = "any"
            state.reset_tracking()
            print("[*] เปลี่ยนเป็นใช้มือไหนก็ได้")

    cap.release()
    cv2.destroyAllWindows()
    print("\n[*] Exit")


if __name__ == "__main__":
    main()