# config.py
import os
from dotenv import load_dotenv

load_dotenv()

# API Keys (从环境变量读取)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
CLAUDE_API_KEY = os.getenv("CLAUDE_API_KEY", "")

# 选择使用的 VL 模型: "gemini" 或 "claude"
VL_MODEL = os.getenv("VL_MODEL", "gemini")

# 路径配置
UPLOAD_DIR = "uploads"
OUTPUT_DIR = "output"
STATIC_DIR = "static"

# 视频处理配置
MAX_VIDEO_SIZE_MB = 50
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".avi"}

# 光流追踪配置
TRACKING_QUALITY_THRESHOLD = 0.3  # 降低阈值，适应动漫风格（纹理较少）
MAX_DISPLACEMENT_PER_FRAME = 80   # 增大最大位移，适应动态视频
SMOOTHING_WINDOW = 5

# 音频分析配置
AUDIO_FRAME_DURATION_MS = 50
VOLUME_THRESHOLD_LOW = 0.02
VOLUME_THRESHOLD_MID = 0.08
VOLUME_THRESHOLD_HIGH = 0.15
FREQ_CUTOFF_HZ = 700
