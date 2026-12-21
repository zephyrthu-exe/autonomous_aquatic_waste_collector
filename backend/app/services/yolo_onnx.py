"""Reusable single-class "trash" YOLO detector powered by pure ONNX Runtime.

Supports common YOLO ONNX export layouts:
- YOLOv8 / YOLOv11 anchor-free: (1, 4 + num_classes, N)  e.g. (1, 5, 8400)
- Transposed anchor-free:       (1, N, 4 + num_classes)  e.g. (1, 8400, 5)
- YOLOv5 anchor-based:          (1, N, 5 + num_classes)  e.g. (1, 25200, 6)
- End-to-end NMS output:        (1, N, 6) or (N, 6) with [x1, y1, x2, y2, score, cls]
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time
from typing import Any, Mapping, Sequence

import cv2
import numpy as np
import onnxruntime as ort

from app import config


@dataclass(frozen=True, slots=True)
class Detection:
    """Single detected bounding box in original frame pixel coordinates."""

    x1: int
    y1: int
    x2: int
    y2: int
    confidence: float
    class_id: int = config.CLASS_ID_TRASH
    class_name: str = config.CLASS_NAMES[0]

    @property
    def width(self) -> int:
        return max(0, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(0, self.y2 - self.y1)

    @property
    def center(self) -> tuple[float, float]:
        return ((self.x1 + self.x2) * 0.5, (self.y1 + self.y2) * 0.5)

    @property
    def area(self) -> int:
        return self.width * self.height

    def to_dict(self) -> dict[str, Any]:
        """Serialize detection for downstream WebSocket payloads."""
        cx, cy = self.center
        return {
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": round(float(self.confidence), 4),
            "bbox": [self.x1, self.y1, self.x2, self.y2],
            "center": [round(cx, 1), round(cy, 1)],
        }


def letterbox(
    image: np.ndarray,
    new_shape: tuple[int, int] = (640, 640),
    color: tuple[int, int, int] = (114, 114, 114),
) -> tuple[np.ndarray, float, tuple[float, float]]:
    """Resize and pad image while preserving aspect ratio (Ultralytics-style)."""
    src_h, src_w = image.shape[:2]
    dst_h, dst_w = new_shape

    ratio = min(dst_h / src_h, dst_w / src_w)
    unpad_w = int(round(src_w * ratio))
    unpad_h = int(round(src_h * ratio))

    pad_w = (dst_w - unpad_w) / 2.0
    pad_h = (dst_h - unpad_h) / 2.0

    if (src_w, src_h) != (unpad_w, unpad_h):
        resized = cv2.resize(image, (unpad_w, unpad_h), interpolation=cv2.INTER_LINEAR)
    else:
        resized = image

    top = int(round(pad_h - 0.1))
    bottom = int(round(pad_h + 0.1))
    left = int(round(pad_w - 0.1))
    right = int(round(pad_w + 0.1))

    padded = cv2.copyMakeBorder(
        resized,
        top,
        bottom,
        left,
        right,
        cv2.BORDER_CONSTANT,
        value=color,
    )
    return padded, ratio, (left, top)


class TrashDetectorONNX:
    """Single-class ONNX Runtime YOLO detector for floating aquatic trash."""

    def __init__(
        self,
        model_path: str | Path | None = None,
        conf_threshold: float = config.CONF_THRESHOLD,
        iou_threshold: float = config.IOU_THRESHOLD,
        input_size: int = config.INPUT_SIZE,
        class_names: Sequence[str] = config.CLASS_NAMES,
        max_detections: int = config.MAX_DETECTIONS,
        providers: Sequence[str] | None = None,
    ) -> None:
        self.model_path = config.resolve_model_path(model_path)
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"ONNX model not found at: {self.model_path}\n"
                f"Place your single-class 'trash' .onnx file in {config.MODELS_DIR} "
                "or pass --model / set MODEL_PATH."
            )

        self.conf_threshold = float(conf_threshold)
        self.iou_threshold = float(iou_threshold)
        self.class_names = tuple(class_names)
        self.num_classes = len(self.class_names)
        self.max_detections = int(max_detections)

        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        requested_providers = list(providers or config.ONNX_PROVIDERS)
        available_providers = set(ort.get_available_providers())
        active_providers = [p for p in requested_providers if p in available_providers]
        if not active_providers:
            active_providers = ["CPUExecutionProvider"]

        self.session = ort.InferenceSession(
            str(self.model_path),
            sess_options=sess_options,
            providers=active_providers,
        )
        self.active_providers = tuple(self.session.get_providers())

        model_input = self.session.get_inputs()[0]
        self.input_name: str = model_input.name
        self.input_shape: tuple[Any, ...] = tuple(model_input.shape)
        self.input_type: str = model_input.type
        self.input_dtype: Any = np.float16 if "float16" in self.input_type else np.float32

        in_h = self.input_shape[2] if len(self.input_shape) >= 4 else None
        in_w = self.input_shape[3] if len(self.input_shape) >= 4 else None
        self.input_h = int(in_h) if isinstance(in_h, int) and in_h > 0 else int(input_size)
        self.input_w = int(in_w) if isinstance(in_w, int) and in_w > 0 else int(input_size)

        outputs = self.session.get_outputs()
        self.output_names: tuple[str, ...] = tuple(out.name for out in outputs)
        self.output_shapes: tuple[tuple[Any, ...], ...] = tuple(tuple(out.shape) for out in outputs)

        meta = self.session.get_modelmeta()
        self.model_metadata: dict[str, str] = dict(meta.custom_metadata_map or {})
        self.end2end_nms = self._infer_end2end_nms()

    def _infer_end2end_nms(self) -> bool:
        """Detect Ultralytics/ONNX end-to-end NMS outputs such as (1, N, 6)."""
        out_shape = self.output_shapes[0]
        if len(out_shape) == 3 and out_shape[-1] == 6:
            if self.model_metadata.get("end2end", "").lower() == "true":
                return True
            if isinstance(out_shape[1], int) and out_shape[1] <= 1000:
                return True
        if len(out_shape) == 2 and out_shape[-1] == 6:
            return True
        return False

    def describe(self) -> dict[str, Any]:
        """Return compact metadata dictionary useful for startup logging."""
        return {
            "model_path": str(self.model_path),
            "providers": list(self.active_providers),
            "input_name": self.input_name,
            "input_shape": [self.input_shape[0] if self.input_shape else None, 3, self.input_h, self.input_w],
            "input_dtype": str(np.dtype(self.input_dtype)),
            "output_names": list(self.output_names),
            "output_shapes": [list(s) for s in self.output_shapes],
            "class_names": list(self.class_names),
            "end2end_nms": self.end2end_nms,
            "conf_threshold": self.conf_threshold,
            "iou_threshold": self.iou_threshold,
        }

    def preprocess(self, frame_bgr: np.ndarray) -> tuple[np.ndarray, float, tuple[float, float]]:
        """Convert a BGR uint8 frame to NCHW float tensor with letterbox metadata."""
        if frame_bgr is None or frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3:
            raise ValueError(
                f"Expected BGR image of shape (H, W, 3), got {None if frame_bgr is None else frame_bgr.shape}"
            )

        padded, ratio, pad = letterbox(frame_bgr, new_shape=(self.input_h, self.input_w))
        rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
        chw = np.transpose(rgb, (2, 0, 1))
        tensor = np.ascontiguousarray(chw, dtype=self.input_dtype)
        tensor *= self.input_dtype(1.0 / 255.0)
        return tensor[np.newaxis, ...], ratio, pad

    def _scale_boxes(
        self,
        boxes_xyxy: np.ndarray,
        orig_shape: tuple[int, int],
        ratio: float,
        pad: tuple[float, float],
    ) -> np.ndarray:
        """Map xyxy boxes from letterboxed model coordinates back to original frame."""
        orig_h, orig_w = orig_shape
        pad_w, pad_h = pad

        scaled = boxes_xyxy.copy().astype(np.float32)
        scaled[:, [0, 2]] -= pad_w
        scaled[:, [1, 3]] -= pad_h
        scaled /= max(ratio, 1e-6)

        scaled[:, [0, 2]] = np.clip(scaled[:, [0, 2]], 0, orig_w)
        scaled[:, [1, 3]] = np.clip(scaled[:, [1, 3]], 0, orig_h)
        return scaled

    def _class_name(self, class_id: int) -> str:
        if 0 <= class_id < self.num_classes:
            return self.class_names[class_id]
        return self.class_names[0]

    def _decode_end2end(
        self,
        output: np.ndarray,
        orig_shape: tuple[int, int],
        ratio: float,
        pad: tuple[float, float],
    ) -> list[Detection]:
        preds = output[0] if output.ndim == 3 else output
        if preds.size == 0:
            return []

        scores = preds[:, 4].astype(np.float32)
        mask = scores >= self.conf_threshold
        if not np.any(mask):
            return []

        preds = preds[mask]
        scores = scores[mask]
        boxes = preds[:, :4].astype(np.float32)
        if np.max(boxes) <= 2.0:
            boxes[:, [0, 2]] *= self.input_w
            boxes[:, [1, 3]] *= self.input_h
        boxes = self._scale_boxes(boxes, orig_shape, ratio, pad)

        detections: list[Detection] = []
        order = np.argsort(-scores)[: self.max_detections]
        for idx in order:
            x1, y1, x2, y2 = np.round(boxes[idx]).astype(int).tolist()
            if x2 <= x1 or y2 <= y1:
                continue
            cid = int(round(float(preds[idx, 5])))
            detections.append(
                Detection(
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    confidence=float(scores[idx]),
                    class_id=cid,
                    class_name=self._class_name(cid),
                )
            )
        return detections

    def postprocess(
        self,
        raw_output: np.ndarray,
        orig_shape: tuple[int, int],
        ratio: float,
        pad: tuple[float, float],
    ) -> list[Detection]:
        """Decode raw YOLO ONNX output, map boxes to original frame, and apply NMS."""
        output = np.asarray(raw_output, dtype=np.float32)

        if self.end2end_nms or (output.ndim == 2 and output.shape[1] == 6):
            return self._decode_end2end(output, orig_shape, ratio, pad)

        if output.ndim == 3:
            output = output[0]
        if output.ndim != 2 or output.shape[0] == 0:
            return []

        c_v8 = 4 + self.num_classes
        c_v5 = 5 + self.num_classes

        has_objectness = False
        if output.shape[0] == c_v8 and output.shape[1] > c_v8:
            preds = output.T
        elif output.shape[1] == c_v8:
            preds = output
        elif output.shape[1] == c_v5:
            preds = output
            has_objectness = True
        elif output.shape[0] == c_v5 and output.shape[1] > c_v5:
            preds = output.T
            has_objectness = True
        elif output.shape[0] < output.shape[1]:
            preds = output.T
        else:
            preds = output

        cx = preds[:, 0]
        cy = preds[:, 1]
        bw = preds[:, 2]
        bh = preds[:, 3]

        if has_objectness:
            obj_conf = preds[:, 4]
            cls_scores = preds[:, 5:]
            cls_ids = np.argmax(cls_scores, axis=1)
            scores = obj_conf * cls_scores[np.arange(len(preds)), cls_ids]
        else:
            cls_scores = preds[:, 4:]
            if cls_scores.shape[1] == 1:
                cls_ids = np.zeros(len(preds), dtype=np.int32)
                scores = cls_scores[:, 0]
            else:
                cls_ids = np.argmax(cls_scores, axis=1)
                scores = cls_scores[np.arange(len(preds)), cls_ids]

        mask = scores >= self.conf_threshold
        if not np.any(mask):
            return []

        cx = cx[mask]
        cy = cy[mask]
        bw = bw[mask]
        bh = bh[mask]
        scores = scores[mask]
        cls_ids = cls_ids[mask]

        if max(float(np.max(bw)), float(np.max(bh))) <= 2.0:
            cx = cx * self.input_w
            cy = cy * self.input_h
            bw = bw * self.input_w
            bh = bh * self.input_h

        x1 = cx - bw * 0.5
        y1 = cy - bh * 0.5
        x2 = cx + bw * 0.5
        y2 = cy + bh * 0.5
        boxes_xyxy = self._scale_boxes(np.stack([x1, y1, x2, y2], axis=1), orig_shape, ratio, pad)

        boxes_xywh = np.stack(
            [
                boxes_xyxy[:, 0],
                boxes_xyxy[:, 1],
                boxes_xyxy[:, 2] - boxes_xyxy[:, 0],
                boxes_xyxy[:, 3] - boxes_xyxy[:, 1],
            ],
            axis=1,
        ).tolist()

        keep = cv2.dnn.NMSBoxes(
            bboxes=boxes_xywh,
            scores=scores.tolist(),
            score_threshold=self.conf_threshold,
            nms_threshold=self.iou_threshold,
        )
        if len(keep) == 0:
            return []

        indices = np.asarray(keep).reshape(-1)
        order = indices[np.argsort(-scores[indices])][: self.max_detections]

        detections: list[Detection] = []
        for idx in order:
            bx1, by1, bx2, by2 = np.round(boxes_xyxy[idx]).astype(int).tolist()
            if bx2 <= bx1 or by2 <= by1:
                continue
            cid = int(cls_ids[idx])
            detections.append(
                Detection(
                    x1=bx1,
                    y1=by1,
                    x2=bx2,
                    y2=by2,
                    confidence=float(scores[idx]),
                    class_id=cid,
                    class_name=self._class_name(cid),
                )
            )
        return detections

    def predict(self, frame_bgr: np.ndarray) -> tuple[list[Detection], float]:
        """Run full ONNX inference on one BGR frame. Returns (detections, yolo_ms)."""
        t0 = time.perf_counter()
        orig_h, orig_w = frame_bgr.shape[:2]
        tensor, ratio, pad = self.preprocess(frame_bgr)
        raw_outputs = self.session.run(list(self.output_names), {self.input_name: tensor})
        detections = self.postprocess(raw_outputs[0], (orig_h, orig_w), ratio, pad)
        yolo_ms = (time.perf_counter() - t0) * 1000.0
        return detections, yolo_ms

    @staticmethod
    def draw_detections(
        frame_bgr: np.ndarray,
        detections: Sequence[Detection],
        stats: Mapping[str, Any] | None = None,
    ) -> np.ndarray:
        """Return a copy of frame_bgr annotated with 'trash' boxes and optional latency HUD."""
        canvas = frame_bgr.copy()
        box_color = (0, 210, 255)
        text_color = (15, 15, 15)

        for det in detections:
            cv2.rectangle(canvas, (det.x1, det.y1), (det.x2, det.y2), box_color, 2, cv2.LINE_AA)
            label = f"{det.class_name} {det.confidence:.2f}"
            (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            top = max(det.y1 - th - baseline - 6, 0)
            cv2.rectangle(
                canvas,
                (det.x1, top),
                (det.x1 + tw + 8, top + th + baseline + 6),
                box_color,
                cv2.FILLED,
            )
            cv2.putText(
                canvas,
                label,
                (det.x1 + 4, top + th + 3),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                text_color,
                1,
                cv2.LINE_AA,
            )

        if stats:
            hud_lines = [
                f"Cam: {stats.get('cam_ms', 0.0):5.1f} ms | YOLO: {stats.get('yolo_ms', 0.0):5.1f} ms | Total: {stats.get('total_ms', 0.0):5.1f} ms",
                f"Trash: {len(detections)} | FPS: {stats.get('fps', 0.0):4.1f} | Mode: {stats.get('mode', 'live')}",
            ]
            overlay = canvas.copy()
            hud_h = 12 + len(hud_lines) * 22
            cv2.rectangle(overlay, (8, 8), (520, 8 + hud_h), (18, 22, 28), cv2.FILLED)
            cv2.addWeighted(overlay, 0.72, canvas, 0.28, 0, canvas)
            for i, line in enumerate(hud_lines):
                cv2.putText(
                    canvas,
                    line,
                    (16, 28 + i * 22),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (230, 240, 245),
                    1,
                    cv2.LINE_AA,
                )

        return canvas
