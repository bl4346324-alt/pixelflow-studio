"""离线视觉分类层：负责 YuNet 人脸前置检测与 SigLIP2 ONNX 离线场景分类及语义搜图。"""

from .detector import YUNET_FILENAME, FaceDetection, YuNetFaceDetector
from .pipeline import OfflineSceneClassifier, SearchHit
from .siglip_engine import SigLIP2Engine

__all__ = [
    "FaceDetection",
    "OfflineSceneClassifier",
    "SearchHit",
    "SigLIP2Engine",
    "YUNET_FILENAME",
    "YuNetFaceDetector",
]
