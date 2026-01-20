# 🎭 MotionPNGTuber

**PNGTuber 以上 Live2D 未満** - 用循环视频 + 口型合成实现动态虚拟形象

## ✨ 功能特点

- 📹 **循环视频支持**：保留头发飘动、衣服摆动等动态效果
- 🤖 **AI 自动检测嘴巴**：使用 Gemini/Claude VL 模型自动定位口部
- 🔄 **光流追踪**：高效追踪后续帧的口部位置
- 🗣️ **TTS 驱动**：通过 Edge TTS 生成语音并同步口型
- 😊 **表情切换**：支持多种表情状态

## 🚀 快速开始

### 1. 安装依赖

```bash
# 创建虚拟环境（推荐）
python -m venv venv
source venv/bin/activate  # Linux/Mac
# 或 venv\Scripts\activate  # Windows

# 安装依赖
pip install -r requirements.txt
```

### 2. 配置 API Key

创建 `.env` 文件：

```env
# 选择一个 VL 模型
VL_MODEL=gemini  # 或 claude

# Gemini API Key (推荐，便宜)
GEMINI_API_KEY=your_gemini_api_key

# 或 Claude API Key
CLAUDE_API_KEY=your_claude_api_key
```

获取 API Key：
- Gemini: https://aistudio.google.com/app/apikey
- Claude: https://console.anthropic.com/

### 3. 启动服务

```bash
python main.py
```

然后打开浏览器访问：http://localhost:8000

## 📖 使用流程

### Step 1: 上传视频

上传一个带有动态效果的循环视频（2-5秒，MP4 格式）

**视频要求：**
- 角色脸部清晰可见
- 嘴巴没有被遮挡
- 循环流畅

### Step 2: AI 检测 + 光流追踪

系统会自动：
1. 用 VL 模型检测首帧的嘴巴位置
2. 用光流追踪后续帧
3. 生成无口视频
4. 输出口部位置数据

### Step 3: 上传口型精灵

准备 5 张透明背景的 PNG 图片：
- `closed.png` - 闭合
- `half.png` - 半张
- `open.png` - 张开
- `e.png` - 发「え」音
- `u.png` - 发「う」音

### Step 4: 实时预览

- 切换表情
- 输入文字测试 TTS 驱动的口型同步

## 📁 项目结构

```
motion_pngtuber/
├── main.py              # FastAPI 后端
├── config.py            # 配置文件
├── mouth_detector_vl.py # VL 模型检测
├── mouth_tracker.py     # 光流追踪
├── video_processor.py   # 视频处理
├── audio_analyzer.py    # 音频分析
├── requirements.txt     # 依赖
├── .env                 # 环境变量（需创建）
├── uploads/             # 上传文件目录
├── output/              # 输出文件目录
└── static/
    ├── index.html       # 前端页面
    ├── css/style.css    # 样式
    └── js/app.js        # 前端逻辑
```

## 🔧 配置说明

编辑 `config.py` 调整参数：

```python
# VL 模型选择
VL_MODEL = "gemini"  # gemini 或 claude

# 视频限制
MAX_VIDEO_SIZE_MB = 50
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".avi"}

# 光流追踪
TRACKING_QUALITY_THRESHOLD = 0.7  # 追踪质量阈值
MAX_DISPLACEMENT_PER_FRAME = 15   # 单帧最大位移

# 音频分析
VOLUME_THRESHOLD_LOW = 0.02   # 静音阈值
VOLUME_THRESHOLD_MID = 0.08   # 半张阈值
VOLUME_THRESHOLD_HIGH = 0.15  # 大张阈值
FREQ_CUTOFF_HZ = 700          # 高低频分界点
```

## 🎯 后续 LLM 集成

预留了 LLM 驱动表情的接口：

```python
# 调用示例
POST /api/speak
{
    "text": "你好呀！今天心情很好！",
    "expression": "happy"  # 可选，由 LLM 决定
}
```

## ❓ 常见问题

**Q: VL 模型检测不到嘴巴？**
- 确保图片中角色脸部清晰
- 尝试换一个 VL 模型
- 检查 API Key 是否正确

**Q: 光流追踪漂移？**
- 视频运动幅度尽量小
- 调整 `TRACKING_QUALITY_THRESHOLD`
- 检查视频是否循环流畅

**Q: TTS 没有声音？**
- 检查浏览器是否允许播放音频
- 确保网络可以访问 Edge TTS 服务

## 📄 License

MIT License
