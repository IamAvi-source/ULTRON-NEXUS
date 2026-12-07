import math
import threading
import time
from typing import Callable, Optional

try:
    import cv2
    import mediapipe as mp
except Exception:
    cv2 = None
    mp = None

try:
    import pyautogui
except Exception:
    pyautogui = None


class IronManGestureController:
    def __init__(self, on_gesture: Optional[Callable[[str], None]] = None):
        self.running = False
        self.thread: Optional[threading.Thread] = None
        self.on_gesture = on_gesture
        self.last_action_time = 0.0
        self.prev_wrist_x: Optional[float] = None
        self.prev_pinch_dist: Optional[float] = None

    def is_available(self) -> bool:
        return cv2 is not None and mp is not None and hasattr(mp, "solutions") and pyautogui is not None

    def start(self) -> tuple[bool, str]:
        if self.running:
            return True, "Air Gestures already active."
        if not self.is_available():
            return False, "Install opencv-python, mediapipe, and pyautogui to enable Air Gestures."
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        return True, "Iron Man Air Gestures activated."

    def stop(self):
        self.running = False
        t = self.thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)

    def _emit(self, label: str):
        self.last_action_time = time.time()
        if self.on_gesture:
            try:
                self.on_gesture(label)
            except Exception:
                pass

    def _loop(self):
        try:
            self._run()
        except Exception as exc:
            self._emit(f"GESTURE ENGINE STOPPED: {exc}")
        finally:
            self.running = False

    def _run(self):
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            self.running = False
            self._emit("WEBCAM NOT FOUND (check camera permissions / other apps using it)")
            return

        mp_hands = mp.solutions.hands
        hands = mp_hands.Hands(max_num_hands=1, min_detection_confidence=0.72, min_tracking_confidence=0.65)
        try:
            while self.running:
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.05)
                    continue
                rgb = cv2.cvtColor(cv2.flip(frame, 1), cv2.COLOR_BGR2RGB)
                res = hands.process(rgb)
                if res.multi_hand_landmarks:
                    lm = res.multi_hand_landmarks[0].landmark
                    now = time.time()
                    wrist_x = lm[0].x
                    thumb, index = lm[4], lm[8]
                    pinch_dist = math.hypot(thumb.x - index.x, thumb.y - index.y)
                    index_up = lm[8].y < lm[6].y
                    middle_up = lm[12].y < lm[10].y
                    ring_up = lm[16].y < lm[14].y
                    pinky_up = lm[20].y < lm[18].y

                    if now - self.last_action_time > 0.75:
                        if index_up and middle_up and ring_up and pinky_up:
                            if self.prev_wrist_x is not None:
                                dx = wrist_x - self.prev_wrist_x
                                if dx > 0.14:
                                    pyautogui.hotkey("alt", "right")
                                    self._emit("GESTURE: SWIPE NEXT")
                                elif dx < -0.14:
                                    pyautogui.hotkey("alt", "left")
                                    self._emit("GESTURE: SWIPE PREVIOUS")
                        elif index_up and middle_up and not ring_up and not pinky_up:
                            if index.y < 0.38:
                                pyautogui.scroll(350)
                                self._emit("GESTURE: SCROLL UP")
                            elif index.y > 0.62:
                                pyautogui.scroll(-350)
                                self._emit("GESTURE: SCROLL DOWN")
                        elif index_up and not middle_up and not ring_up:
                            if self.prev_pinch_dist is not None:
                                dp = pinch_dist - self.prev_pinch_dist
                                if dp > 0.07:
                                    pyautogui.hotkey("ctrl", "+")
                                    self._emit("GESTURE: ZOOM IN")
                                elif dp < -0.07:
                                    pyautogui.hotkey("ctrl", "-")
                                    self._emit("GESTURE: ZOOM OUT")
                    self.prev_wrist_x = wrist_x
                    self.prev_pinch_dist = pinch_dist
                else:
                    self.prev_wrist_x = None
                    self.prev_pinch_dist = None
                time.sleep(0.03)
        finally:
            hands.close()
            cap.release()
