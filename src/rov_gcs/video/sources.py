import cv2
import numpy as np


def encode_jpeg(image, quality: int) -> bytes:
    ok, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return buffer.tobytes()


class OpenCvCamera:
    """A real camera through OpenCV. open() raises OSError; read() returns None on failure."""

    def __init__(self, device: int, width: int, height: int, fps: int):
        self._device = device
        self._width = width
        self._height = height
        self._fps = fps
        self._cap = None

    def open(self) -> None:
        cap = cv2.VideoCapture(self._device)
        if not cap.isOpened():
            cap.release()
            raise OSError(f"cannot open camera {self._device}")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
        cap.set(cv2.CAP_PROP_FPS, self._fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # always the newest frame, never a backlog
        self._cap = cap

    def read(self):
        if self._cap is None:
            return None
        ok, frame = self._cap.read()
        return frame if ok else None

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


class SyntheticCamera:
    """A test-pattern camera for development and tests (no hardware needed).

    Set .available = False to simulate the camera being unplugged.
    """

    def __init__(self, camera_id: int, width: int = 320, height: int = 240):
        self._id = camera_id
        self._width = width
        self._height = height
        self.available = True
        self._open = False
        self._count = 0

    def open(self) -> None:
        if not self.available:
            raise OSError("camera unavailable")
        self._open = True

    def read(self):
        if not self._open or not self.available:
            return None
        self._count += 1
        image = np.full((self._height, self._width, 3), 40 + 50 * self._id, np.uint8)
        x = (self._count * 8) % max(1, self._width - 40)
        cv2.rectangle(image, (x, self._height // 2 - 20), (x + 40, self._height // 2 + 20), (0, 255, 0), -1)
        cv2.putText(image, f"CAM {self._id} #{self._count}", (10, self._height - 15),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        return image

    def close(self) -> None:
        self._open = False