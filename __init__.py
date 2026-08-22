"""
Blender Addon: Hand Tracker Camera Control (v3 — ไม่มี flick, ปรับ pan/zoom ได้จาก N-panel)
รับข้อมูล gesture ผ่าน UDP จาก hand_tracker_phone_v5.py แล้วควบคุมมุมกล้อง viewport

สิ่งที่แก้จาก v2:
  - เอาระบบ momentum/flick ออกทั้งหมด -> orbit หมุนตรงตามมือเสมอ ไม่มีหมุนค้าง
  - เพิ่ม slider "Pan Sensitivity" และ "Zoom Sensitivity" ใน N-panel ปรับสดได้
    เลย ไม่ต้องแก้โค้ด/reload addon

ติดตั้ง:
  Edit > Preferences > Add-ons > Install... เลือกไฟล์นี้ แล้วเปิดใช้งาน
  เปิดใช้จาก N-panel แท็บ "Hand Track" ในหน้าต่าง 3D Viewport
"""

bl_info = {
    "name": "Hand Tracker Camera Control",
    "author": "Claude",
    "version": (3, 0, 0),
    "blender": (3, 6, 0),
    "location": "View3D > N-Panel > Hand Track",
    "description": "Control viewport camera (orbit/pan/zoom/reset) with hand gestures via UDP",
    "category": "3D View",
}

import bpy
import socket
import json
import mathutils

UDP_IP = "127.0.0.1"
UDP_PORT = 7770

ORBIT_SENSITIVITY = 6.0     # ความไวการหมุน (กำมือ)
ZOOM_MIN_DIST = 2.0
ZOOM_MAX_DIST = 60.0
ZOOM_LERP_SPEED = 0.15      # ความนุ่มนวลตอนซูม (0-1) ยิ่งมากยิ่งไวแต่กระตุกง่าย


def apply_orbit(rv3d, dx, dy):
    yaw = -dx * ORBIT_SENSITIVITY
    pitch = -dy * ORBIT_SENSITIVITY
    rot_z = mathutils.Quaternion((0, 0, 1), yaw)
    rot_x = mathutils.Quaternion((1, 0, 0), pitch)
    rv3d.view_rotation = rot_z @ rv3d.view_rotation @ rot_x


def apply_pan(rv3d, dx, dy, pan_sensitivity):
    right = rv3d.view_rotation @ mathutils.Vector((1, 0, 0))
    up = rv3d.view_rotation @ mathutils.Vector((0, 1, 0))
    scale = rv3d.view_distance * pan_sensitivity * 0.1
    rv3d.view_location += (-right * dx + up * dy) * scale


def apply_zoom(rv3d, norm_value, zoom_sensitivity):
    # norm_value: 0 (สองมือประกบใกล้) .. 1 (สองมือกางไกล)
    # zoom_sensitivity: ทวีคูณช่วงระยะซูม (1.0 = ช่วงปกติ, มากขึ้น = ซูมได้ไกล/ใกล้กว่าเดิม)
    zoom_range = (ZOOM_MAX_DIST - ZOOM_MIN_DIST) * zoom_sensitivity
    target = ZOOM_MIN_DIST + norm_value * zoom_range
    rv3d.view_distance += (target - rv3d.view_distance) * ZOOM_LERP_SPEED


def apply_reset(rv3d):
    rv3d.view_rotation = mathutils.Quaternion((0.70711, 0.70711, 0.0, 0.0))
    rv3d.view_distance = 12.0
    rv3d.view_location = mathutils.Vector((0.0, 0.0, 0.0))


def find_view3d_rv3d(context):
    for area in context.window.screen.areas:
        if area.type == 'VIEW_3D':
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    return space.region_3d, area
    return None, None


class HANDTRACK_OT_run(bpy.types.Operator):
    bl_idname = "handtrack.run"
    bl_label = "Start Hand Tracking"

    _timer = None
    _sock = None

    def modal(self, context, event):
        if not context.window_manager.handtrack_running:
            self.cancel(context)
            return {'CANCELLED'}

        if event.type == 'TIMER':
            try:
                while True:
                    data, _ = self._sock.recvfrom(2048)
                    self.process(context, json.loads(data.decode()))
            except BlockingIOError:
                pass
            except Exception as e:
                print("[HandTrack] error:", e)

        return {'PASS_THROUGH'}

    def process(self, context, msg):
        rv3d, area = find_view3d_rv3d(context)
        if rv3d is None:
            return
        wm = context.window_manager
        gtype = msg.get("type")

        if gtype == "orbit":
            apply_orbit(rv3d, msg.get("dx", 0), msg.get("dy", 0))
        elif gtype == "pan":
            apply_pan(rv3d, msg.get("dx", 0), msg.get("dy", 0), wm.handtrack_pan_sensitivity)
        elif gtype == "zoom":
            apply_zoom(rv3d, msg.get("value", 0.5), wm.handtrack_zoom_sensitivity)
        elif gtype == "reset":
            apply_reset(rv3d)

        if area:
            area.tag_redraw()

    def execute(self, context):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((UDP_IP, UDP_PORT))
        self._sock.setblocking(False)
        wm = context.window_manager
        self._timer = wm.event_timer_add(0.03, window=context.window)
        wm.modal_handler_add(self)
        wm.handtrack_running = True
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        wm = context.window_manager
        if self._timer:
            wm.event_timer_remove(self._timer)
        if self._sock:
            self._sock.close()
        wm.handtrack_running = False


class HANDTRACK_OT_stop(bpy.types.Operator):
    bl_idname = "handtrack.stop"
    bl_label = "Stop Hand Tracking"

    def execute(self, context):
        context.window_manager.handtrack_running = False
        return {'FINISHED'}


class HANDTRACK_PT_panel(bpy.types.Panel):
    bl_label = "Hand Track"
    bl_idname = "HANDTRACK_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Hand Track"

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        running = wm.handtrack_running
        layout.label(text=f"UDP {UDP_IP}:{UDP_PORT}")
        if running:
            layout.operator("handtrack.stop", icon='PAUSE', text="Stop")
            layout.label(text="สถานะ: กำลังทำงาน", icon='CHECKMARK')
        else:
            layout.operator("handtrack.run", icon='PLAY', text="Start")
            layout.label(text="สถานะ: หยุดอยู่")

        layout.separator()
        layout.label(text="ความไว (ปรับสดได้เลย)")
        layout.prop(wm, "handtrack_pan_sensitivity", text="Pan")
        layout.prop(wm, "handtrack_zoom_sensitivity", text="Zoom")

        layout.separator()
        col = layout.column(align=True)
        col.label(text="กำมือ = Orbit")
        col.label(text="2 นิ้ว (ชี้+กลาง) = Pan")
        col.label(text="สองมือประกบเข้า/ออก = Zoom")
        col.label(text="นิ้วชี้ค้าง 0.5s = Reset")


classes = (
    HANDTRACK_OT_run,
    HANDTRACK_OT_stop,
    HANDTRACK_PT_panel,
)


def register():
    bpy.types.WindowManager.handtrack_running = bpy.props.BoolProperty(default=False)
    bpy.types.WindowManager.handtrack_pan_sensitivity = bpy.props.FloatProperty(
        name="Pan Sensitivity", default=4.0, min=0.1, max=20.0
    )
    bpy.types.WindowManager.handtrack_zoom_sensitivity = bpy.props.FloatProperty(
        name="Zoom Sensitivity", default=1.0, min=0.1, max=5.0
    )
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    del bpy.types.WindowManager.handtrack_running
    del bpy.types.WindowManager.handtrack_pan_sensitivity
    del bpy.types.WindowManager.handtrack_zoom_sensitivity


if __name__ == "__main__":
    register()