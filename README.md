# Anime Lipsync

Turn looping character videos into talking avatars with AI-powered mouth detection and TTS-driven lip sync.

**Beyond PNGTuber, Before Live2D** - Keep natural motion (hair swaying, clothes moving) while adding real-time lip sync.

## Features

- **Looping Video Support** - Preserve dynamic effects like hair and clothing movement
- **AI Mouth Detection** - Automatic mouth localization using Gemini/Claude vision models
- **Optical Flow Tracking** - Efficient frame-by-frame mouth position tracking
- **TTS-Driven Lip Sync** - Edge TTS integration with real-time mouth shape synchronization
- **Expression Switching** - Support for multiple character expressions

## Quick Start

### 1. Install Dependencies

```bash
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or: venv\Scripts\activate  # Windows

pip install -r requirements.txt
```

### 2. Configure API Key

Create a `.env` file:

```env
VL_MODEL=gemini  # or claude

# Gemini API Key (recommended)
GEMINI_API_KEY=your_gemini_api_key

# Or Claude API Key
CLAUDE_API_KEY=your_claude_api_key
```

Get your API key:
- Gemini: https://aistudio.google.com/app/apikey
- Claude: https://console.anthropic.com/

### 3. Start Server

```bash
python main.py
```

Open http://localhost:8000 in your browser.

## Usage

### Step 1: Upload Video

Upload a looping video (2-5 seconds, MP4 format) with:
- Clear visible face
- Unobstructed mouth
- Smooth loop transition

### Step 2: AI Detection + Tracking

The system will automatically:
1. Detect mouth position in the first frame using VL model
2. Track subsequent frames with optical flow
3. Generate mouthless video
4. Output mouth position data

### Step 3: Upload Mouth Sprites

Prepare 5 transparent PNG images:
- `closed.png` - Closed mouth
- `half.png` - Half open
- `open.png` - Fully open
- `e.png` - "E" vowel shape
- `u.png` - "U" vowel shape

### Step 4: Real-time Preview

- Switch between expressions
- Test TTS-driven lip sync with text input

## Project Structure

```
anime-lipsync/
├── main.py                 # FastAPI backend
├── config.py               # Configuration
├── requirements.txt        # Dependencies
├── .env.example            # Environment template
├── src/
│   ├── __init__.py
│   ├── mouth_detector_vl.py   # VL model detection
│   ├── mouth_tracker.py       # Optical flow tracking
│   ├── mouth_extractor.py     # Mouth extraction
│   ├── video_processor.py     # Video processing
│   └── audio_analyzer.py      # Audio analysis
└── static/
    ├── index.html          # Frontend page
    ├── css/style.css       # Styles
    └── js/app.js           # Frontend logic
```

## Configuration

Edit `config.py` to adjust parameters:

```python
# VL model selection
VL_MODEL = "gemini"  # gemini or claude

# Video limits
MAX_VIDEO_SIZE_MB = 50
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".avi"}

# Optical flow tracking
TRACKING_QUALITY_THRESHOLD = 0.7
MAX_DISPLACEMENT_PER_FRAME = 15

# Audio analysis
VOLUME_THRESHOLD_LOW = 0.02
VOLUME_THRESHOLD_MID = 0.08
VOLUME_THRESHOLD_HIGH = 0.15
FREQ_CUTOFF_HZ = 700
```

## API Reference

### Speak Endpoint

```http
POST /api/speak
Content-Type: application/json

{
    "text": "Hello! Nice to meet you!",
    "expression": "happy"
}
```

## Troubleshooting

**VL model can't detect mouth?**
- Ensure the character's face is clearly visible
- Try switching VL model
- Verify API key is correct

**Optical flow tracking drift?**
- Reduce video motion amplitude
- Adjust `TRACKING_QUALITY_THRESHOLD`
- Check video loop continuity

**No TTS audio?**
- Check browser audio permissions
- Ensure network access to Edge TTS service

## License

MIT License
