# main.py
"""
MotionPNGTuber 后端服务
FastAPI + WebSocket
"""

import os
import uuid
import json
import asyncio
import base64
from pathlib import Path
from typing import Optional, List
from datetime import datetime

from fastapi import FastAPI, WebSocket, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import aiofiles

import config
from src.video_processor import VideoProcessor, generate_preview_video
from src.audio_analyzer import AudioAnalyzer, smooth_mouth_shapes
from src.mouth_extractor import MouthExtractor

# ============ App Setup ============

app = FastAPI(
    title="MotionPNGTuber",
    description="PNGTuber 以上 Live2D 未満",
    version="1.0.0"
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 静态文件
app.mount("/static", StaticFiles(directory="static"), name="static")

# 确保目录存在
Path(config.UPLOAD_DIR).mkdir(exist_ok=True)
Path(config.OUTPUT_DIR).mkdir(exist_ok=True)

# ============ 全局状态 ============

class AppState:
    def __init__(self):
        self.processing_tasks = {}  # task_id -> status
        self.connected_clients: List[WebSocket] = []
        self.current_avatar = {
            "expression": "neutral",
            "mouth_shape": "closed",
            "is_speaking": False
        }

state = AppState()
audio_analyzer = AudioAnalyzer()

# ============ WebSocket ============

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket 连接，用于实时状态同步"""
    await websocket.accept()
    state.connected_clients.append(websocket)
    
    try:
        # 发送初始状态
        await websocket.send_json(state.current_avatar)
        
        while True:
            # 保持连接，接收客户端消息
            data = await websocket.receive_text()
            # 可以处理客户端发来的消息
            
    except Exception:
        pass
    finally:
        if websocket in state.connected_clients:
            state.connected_clients.remove(websocket)


async def broadcast_state():
    """广播状态到所有客户端"""
    for client in state.connected_clients:
        try:
            await client.send_json(state.current_avatar)
        except:
            pass

# ============ API Routes ============

@app.get("/")
async def root():
    """返回主页"""
    return FileResponse("static/index.html")


@app.post("/api/upload-video")
async def upload_video(
    video: UploadFile = File(...),
    background_tasks: BackgroundTasks = None
):
    """
    上传视频文件
    """
    # 验证文件类型
    suffix = Path(video.filename).suffix.lower()
    if suffix not in config.ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件格式。支持: {', '.join(config.ALLOWED_VIDEO_EXTENSIONS)}"
        )
    
    # 生成唯一 ID
    task_id = str(uuid.uuid4())[:8]
    
    # 保存文件
    upload_path = Path(config.UPLOAD_DIR) / f"{task_id}{suffix}"
    
    async with aiofiles.open(upload_path, 'wb') as f:
        content = await video.read()
        
        # 检查文件大小
        size_mb = len(content) / (1024 * 1024)
        if size_mb > config.MAX_VIDEO_SIZE_MB:
            raise HTTPException(
                status_code=400,
                detail=f"文件过大。最大允许 {config.MAX_VIDEO_SIZE_MB}MB"
            )
        
        await f.write(content)
    
    # 初始化任务状态
    state.processing_tasks[task_id] = {
        "status": "uploaded",
        "progress": 0,
        "message": "视频已上传，等待处理",
        "video_path": str(upload_path),
        "created_at": datetime.now().isoformat()
    }
    
    return {
        "task_id": task_id,
        "filename": video.filename,
        "size_mb": round(size_mb, 2)
    }


@app.post("/api/use-sample-video")
async def use_sample_video():
    """
    使用示例视频
    """
    import shutil

    sample_path = Path("static/sample_video.mp4")
    if not sample_path.exists():
        raise HTTPException(status_code=404, detail="示例视频不存在")

    # 生成唯一 ID
    task_id = str(uuid.uuid4())[:8]

    # 复制文件到 uploads
    upload_path = Path(config.UPLOAD_DIR) / f"{task_id}.mp4"
    shutil.copy(sample_path, upload_path)

    size_mb = sample_path.stat().st_size / (1024 * 1024)

    # 初始化任务状态
    state.processing_tasks[task_id] = {
        "status": "uploaded",
        "progress": 0,
        "message": "示例视频已加载，等待处理",
        "video_path": str(upload_path),
        "created_at": datetime.now().isoformat()
    }

    return {
        "task_id": task_id,
        "filename": "sample_video.mp4",
        "size_mb": round(size_mb, 2)
    }


@app.post("/api/process/{task_id}")
async def process_video(task_id: str, background_tasks: BackgroundTasks):
    """
    开始处理视频（VL 检测 + 光流追踪）
    """
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")
    
    task = state.processing_tasks[task_id]
    
    if task["status"] not in ["uploaded", "failed"]:
        raise HTTPException(status_code=400, detail="任务已在处理中或已完成")
    
    # 更新状态
    task["status"] = "processing"
    task["message"] = "开始处理..."
    
    # 后台处理
    background_tasks.add_task(process_video_task, task_id)
    
    return {"task_id": task_id, "status": "processing"}


async def process_video_task(task_id: str):
    """后台处理视频任务"""
    task = state.processing_tasks[task_id]
    
    try:
        # 创建输出目录
        output_dir = Path(config.OUTPUT_DIR) / task_id
        output_dir.mkdir(parents=True, exist_ok=True)
        
        # 进度回调
        def progress_callback(current: int, total: int, message: str):
            task["progress"] = int(current / total * 100) if total > 0 else 0
            task["message"] = message
        
        # 创建处理器并处理视频
        processor = VideoProcessor()
        result = await processor.process_video(
            task["video_path"],
            str(output_dir),
            progress_callback
        )
        
        # 生成追踪预览视频
        tracking_preview_path = output_dir / "tracking_preview.mp4"
        try:
            print(f"[DEBUG] Generating tracking preview: {tracking_preview_path}")
            print(f"[DEBUG] Video path: {task['video_path']}")
            print(f"[DEBUG] Regions path: {output_dir / 'mouth_regions.json'}")
            generate_preview_video(
                task["video_path"],
                str(output_dir / "mouth_regions.json"),
                str(tracking_preview_path)
            )
            result["output_files"]["tracking_preview"] = str(tracking_preview_path)
            print(f"[DEBUG] Tracking preview generated successfully")
        except Exception as preview_error:
            import traceback
            print(f"[WARNING] Failed to generate tracking preview: {preview_error}")
            traceback.print_exc()

        # 更新任务结果
        task["status"] = "completed"
        task["progress"] = 100
        task["message"] = "处理完成"
        task["result"] = result
        
    except Exception as e:
        task["status"] = "failed"
        task["message"] = f"处理失败: {str(e)}"
        task["error"] = str(e)


@app.get("/api/task/{task_id}")
async def get_task_status(task_id: str):
    """获取任务状态"""
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")
    
    return state.processing_tasks[task_id]


@app.get("/api/task/{task_id}/preview")
async def get_preview_image(task_id: str):
    """获取检测预览图"""
    preview_path = Path(config.OUTPUT_DIR) / task_id / "detection_preview.png"
    
    if not preview_path.exists():
        raise HTTPException(status_code=404, detail="预览图不存在")
    
    return FileResponse(preview_path, media_type="image/png")


@app.get("/api/task/{task_id}/regions")
async def get_mouth_regions(task_id: str):
    """获取口部位置数据"""
    regions_path = Path(config.OUTPUT_DIR) / task_id / "mouth_regions.json"
    
    if not regions_path.exists():
        raise HTTPException(status_code=404, detail="数据不存在")
    
    with open(regions_path, 'r') as f:
        return json.load(f)


@app.get("/api/task/{task_id}/video/mouthless")
async def get_mouthless_video(task_id: str):
    """获取无口视频"""
    video_path = Path(config.OUTPUT_DIR) / task_id / "mouthless_video.mp4"

    if not video_path.exists():
        raise HTTPException(status_code=404, detail="视频不存在")

    return FileResponse(video_path, media_type="video/mp4")


@app.get("/api/task/{task_id}/video/tracking-preview")
async def get_tracking_preview_video(task_id: str):
    """获取追踪预览视频（带有嘴部追踪标记）"""
    video_path = Path(config.OUTPUT_DIR) / task_id / "tracking_preview.mp4"

    if not video_path.exists():
        raise HTTPException(status_code=404, detail="追踪预览视频不存在")

    return FileResponse(video_path, media_type="video/mp4")


@app.get("/api/task/{task_id}/first-frame")
async def get_first_frame(task_id: str):
    """获取第一帧图片（用于嘴部区域调整）"""
    frame_path = Path(config.OUTPUT_DIR) / task_id / "first_frame.png"

    if not frame_path.exists():
        raise HTTPException(status_code=404, detail="首帧图片不存在")

    return FileResponse(frame_path, media_type="image/png")


@app.post("/api/task/{task_id}/adjust-region")
async def adjust_mouth_region(task_id: str, request: dict, background_tasks: BackgroundTasks):
    """
    调整嘴部区域并重新处理视频
    request: {
        center: [x, y],
        size: [width, height],
        angle: float
    }
    """
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")

    task = state.processing_tasks[task_id]
    output_dir = Path(config.OUTPUT_DIR) / task_id

    # 验证参数
    center = request.get("center")
    size = request.get("size")
    angle = request.get("angle", 0)

    if not center or not size:
        raise HTTPException(status_code=400, detail="缺少必要参数: center, size")

    # 保存调整后的区域配置
    adjusted_region = {
        "center": center,
        "size": size,
        "angle": angle,
        "bbox": {
            "x": center[0] - size[0] / 2,
            "y": center[1] - size[1] / 2,
            "width": size[0],
            "height": size[1]
        }
    }

    # 保存调整配置
    adjusted_path = output_dir / "adjusted_region.json"
    with open(adjusted_path, 'w') as f:
        json.dump(adjusted_region, f, indent=2)

    # 更新任务状态
    task["status"] = "processing"
    task["progress"] = 0
    task["message"] = "使用调整后的区域重新处理..."

    # 后台重新处理
    background_tasks.add_task(reprocess_with_adjusted_region, task_id, adjusted_region)

    return {"task_id": task_id, "status": "reprocessing", "adjusted_region": adjusted_region}


async def reprocess_with_adjusted_region(task_id: str, adjusted_region: dict):
    """使用调整后的嘴部区域重新处理视频"""
    import cv2
    import numpy as np
    from mouth_tracker import MouthTracker, smooth_results, fix_loop_discontinuity

    task = state.processing_tasks[task_id]
    output_dir = Path(config.OUTPUT_DIR) / task_id

    try:
        # 进度回调
        def progress_callback(current: int, total: int, message: str):
            task["progress"] = int(current / total * 100) if total > 0 else 0
            task["message"] = message

        # 打开视频
        cap = cv2.VideoCapture(task["video_path"])
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # 读取第一帧
        ret, first_frame = cap.read()
        if not ret:
            raise ValueError("无法读取视频首帧")

        # 从调整后的区域生成多边形（考虑旋转角度）
        center = adjusted_region["center"]
        size = adjusted_region["size"]
        rotation_angle = adjusted_region.get("angle", 0)
        rotation_rad = np.radians(rotation_angle)

        # 先生成未旋转的椭圆点
        angles = np.linspace(0, 2*np.pi, 16, endpoint=False)
        polygon_unrotated = np.array([
            [(size[0]/2) * np.cos(a),
             (size[1]/2) * np.sin(a)]
            for a in angles
        ])

        # 应用旋转
        cos_r, sin_r = np.cos(rotation_rad), np.sin(rotation_rad)
        rotation_matrix = np.array([[cos_r, -sin_r], [sin_r, cos_r]])
        polygon_rotated = polygon_unrotated @ rotation_matrix.T

        # 平移到中心位置
        polygon = polygon_rotated + np.array(center)

        # 初始化光流追踪
        tracker = MouthTracker()
        tracker.initialize(first_frame, polygon)

        results = [{
            'frame': 0,
            'center': list(center),
            'size': list(size),
            'angle': float(adjusted_region.get("angle", 0)),
            'confidence': 1.0,
            'source': 'manual_adjusted'
        }]

        # 准备输出无口视频
        from video_processor import convert_to_h264
        mouthless_video_path = output_dir / "mouthless_video.mp4"
        mouthless_temp_path = output_dir / "mouthless_video_temp.mp4"
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out_video = cv2.VideoWriter(
            str(mouthless_temp_path), fourcc, fps, (width, height)
        )

        # 处理第一帧
        mouthless_frame = erase_mouth_region(first_frame, adjusted_region)
        out_video.write(mouthless_frame)

        progress_callback(1, total_frames, "使用调整后的区域追踪中...")

        # 处理后续帧
        frame_idx = 1
        failed_count = 0

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break

            result = tracker.track(frame)

            if result is None:
                failed_count += 1
                results.append({
                    'frame': frame_idx,
                    'center': results[-1]['center'].copy(),
                    'size': results[-1]['size'].copy(),
                    'angle': results[-1]['angle'],
                    'confidence': 0.5,
                    'source': 'interpolated'
                })
                current_region = {
                    'center': results[-1]['center'],
                    'size': results[-1]['size'],
                    'angle': results[-1]['angle']
                }
            else:
                results.append({
                    'frame': frame_idx,
                    'center': list(result.center),
                    'size': list(result.size),
                    'angle': float(result.angle),
                    'confidence': float(result.confidence),
                    'source': 'optical_flow'
                })
                current_region = {
                    'center': result.center,
                    'size': result.size,
                    'angle': result.angle
                }

            mouthless_frame = erase_mouth_region(frame, current_region)
            out_video.write(mouthless_frame)

            frame_idx += 1

            if frame_idx % 10 == 0:
                progress_callback(frame_idx, total_frames,
                                  f"重新处理中... ({frame_idx}/{total_frames})")

        cap.release()
        out_video.release()

        # 转换为 H.264
        convert_to_h264(str(mouthless_temp_path), str(mouthless_video_path))

        # 后处理
        progress_callback(total_frames, total_frames, "后处理...")
        results = smooth_results(results)
        results = fix_loop_discontinuity(results)

        # 保存结果
        output_data = {
            'video_info': {
                'fps': fps,
                'total_frames': total_frames,
                'width': width,
                'height': height,
                'duration_seconds': total_frames / fps
            },
            'detection_info': {
                'adjusted_region': adjusted_region,
                'tracking_success_rate': (total_frames - failed_count) / total_frames
            },
            'regions': results
        }

        regions_path = output_dir / "mouth_regions.json"
        with open(regions_path, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, indent=2, ensure_ascii=False)

        # 生成新的预览图
        preview_path = output_dir / "detection_preview.png"
        save_adjusted_preview(first_frame, adjusted_region, str(preview_path))

        # 生成追踪预览视频
        tracking_preview_path = output_dir / "tracking_preview.mp4"
        try:
            generate_preview_video(
                task["video_path"],
                str(regions_path),
                str(tracking_preview_path)
            )
        except Exception as e:
            print(f"[WARNING] Failed to generate tracking preview: {e}")

        # 更新任务结果
        task["status"] = "completed"
        task["progress"] = 100
        task["message"] = "重新处理完成"
        task["result"] = {
            'success': True,
            'total_frames': total_frames,
            'failed_frames': failed_count,
            'success_rate': (total_frames - failed_count) / total_frames,
            'mouth_bbox': adjusted_region['bbox'],
            'adjusted': True
        }

    except Exception as e:
        import traceback
        traceback.print_exc()
        task["status"] = "failed"
        task["message"] = f"重新处理失败: {str(e)}"


def erase_mouth_region(frame, region):
    """消除嘴巴区域"""
    import cv2
    import numpy as np

    h, w = frame.shape[:2]
    mask = np.zeros((h, w), dtype=np.uint8)

    center = tuple(map(int, region['center']))
    axes = tuple(map(int, [s/2 for s in region['size']]))
    angle = region.get('angle', 0)

    cv2.ellipse(mask, center, axes, angle, 0, 360, 255, -1)

    kernel = np.ones((5, 5), np.uint8)
    mask = cv2.dilate(mask, kernel, iterations=1)

    result = cv2.inpaint(frame, mask, inpaintRadius=5, flags=cv2.INPAINT_TELEA)
    return result


def save_adjusted_preview(frame, region, output_path):
    """保存调整后的预览图"""
    import cv2

    preview = frame.copy()
    center = tuple(map(int, region['center']))
    axes = tuple(map(int, [s/2 for s in region['size']]))
    angle = region.get('angle', 0)

    cv2.ellipse(preview, center, axes, angle, 0, 360, (0, 255, 0), 2)
    cv2.circle(preview, center, 4, (0, 0, 255), -1)

    bbox = region['bbox']
    cv2.rectangle(
        preview,
        (int(bbox['x']), int(bbox['y'])),
        (int(bbox['x'] + bbox['width']), int(bbox['y'] + bbox['height'])),
        (255, 0, 0), 2
    )

    cv2.putText(preview, "Adjusted Mouth Region", (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)

    cv2.imwrite(output_path, preview)


@app.post("/api/task/{task_id}/mouth-sprites")
async def upload_mouth_sprites(
    task_id: str,
    expression: str = Form("neutral"),
    closed: UploadFile = File(...),
    half: UploadFile = File(...),
    open_mouth: UploadFile = File(...),
    e_mouth: UploadFile = File(...),
    u_mouth: UploadFile = File(...)
):
    """
    上传口型精灵图
    需要 5 张图片：closed, half, open, e, u
    """
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")
    
    # 保存目录
    sprites_dir = Path(config.OUTPUT_DIR) / task_id / "mouth_sprites" / expression
    sprites_dir.mkdir(parents=True, exist_ok=True)
    
    files = {
        "closed.png": closed,
        "half.png": half,
        "open.png": open_mouth,
        "e.png": e_mouth,
        "u.png": u_mouth
    }
    
    for filename, file in files.items():
        content = await file.read()
        async with aiofiles.open(sprites_dir / filename, 'wb') as f:
            await f.write(content)
    
    return {
        "task_id": task_id,
        "expression": expression,
        "sprites_uploaded": list(files.keys())
    }


@app.post("/api/task/{task_id}/extract-sprites")
async def extract_mouth_sprites(task_id: str):
    """
    从视频中自动提取口型精灵图
    基于嘴部区域的像素变化自动聚类成不同口型
    """
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")

    task = state.processing_tasks[task_id]
    output_dir = Path(config.OUTPUT_DIR) / task_id

    regions_path = output_dir / "mouth_regions.json"
    if not regions_path.exists():
        raise HTTPException(status_code=400, detail="请先处理视频")

    video_path = task.get("video_path")
    if not video_path or not Path(video_path).exists():
        raise HTTPException(status_code=400, detail="原始视频不存在")

    try:
        extractor = MouthExtractor(n_mouth_shapes=5)
        result = extractor.extract_mouth_sprites(
            video_path=video_path,
            regions_path=str(regions_path),
            output_dir=str(output_dir),
            padding=1.3
        )

        if not result['success']:
            raise HTTPException(status_code=500, detail=result.get('error', '提取失败'))

        return result

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"提取口型失败: {str(e)}")


@app.get("/api/task/{task_id}/extracted-sprites")
async def get_extracted_sprites(task_id: str):
    """获取提取的口型精灵图信息"""
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")

    sprites_dir = Path(config.OUTPUT_DIR) / task_id / "extracted_sprites"
    info_path = sprites_dir / "extraction_info.json"

    if not info_path.exists():
        raise HTTPException(status_code=404, detail="尚未提取口型精灵图")

    with open(info_path, 'r', encoding='utf-8') as f:
        return json.load(f)


@app.get("/api/task/{task_id}/extracted-sprite/{shape}")
async def get_extracted_sprite_image(task_id: str, shape: str):
    """获取单个提取的口型精灵图"""
    valid_shapes = ['closed', 'half', 'open', 'e', 'u']
    if shape not in valid_shapes:
        raise HTTPException(status_code=400, detail=f"无效的口型。有效值: {', '.join(valid_shapes)}")

    sprite_path = Path(config.OUTPUT_DIR) / task_id / "extracted_sprites" / f"{shape}.png"

    if not sprite_path.exists():
        raise HTTPException(status_code=404, detail=f"口型精灵图不存在: {shape}")

    return FileResponse(sprite_path, media_type="image/png")


@app.post("/api/task/{task_id}/use-extracted-sprites")
async def use_extracted_sprites(task_id: str, expression: str = "neutral"):
    """将提取的口型精灵图复制到正式目录使用"""
    if task_id not in state.processing_tasks:
        raise HTTPException(status_code=404, detail="任务不存在")

    import shutil

    extracted_dir = Path(config.OUTPUT_DIR) / task_id / "extracted_sprites"
    target_dir = Path(config.OUTPUT_DIR) / task_id / "mouth_sprites" / expression
    target_dir.mkdir(parents=True, exist_ok=True)

    shapes = ['closed', 'half', 'open', 'e', 'u']
    copied = []

    for shape in shapes:
        src = extracted_dir / f"{shape}.png"
        dst = target_dir / f"{shape}.png"
        if src.exists():
            shutil.copy(src, dst)
            copied.append(shape)

    if not copied:
        raise HTTPException(status_code=404, detail="没有找到提取的精灵图")

    return {
        "task_id": task_id,
        "expression": expression,
        "sprites_used": copied
    }


# ============ TTS 和实时口型 ============

@app.post("/api/speak")
async def speak(request: dict):
    """
    TTS 生成语音并驱动口型（使用 Gemini TTS）
    """
    text = request.get("text", "")

    if not text:
        raise HTTPException(status_code=400, detail="文本不能为空")

    try:
        from google import genai
        from google.genai import types
        import io
        import wave
        import numpy as np
        import base64 as b64

        # 创建 Gemini 客户端
        client = genai.Client(api_key=config.GEMINI_API_KEY)

        # 使用 Gemini 2.5 Flash 生成语音
        # 注意：contents 需要明确说明是 TTS 任务
        response = client.models.generate_content(
            model='gemini-2.5-flash-preview-tts',
            contents=f"Say the following text exactly as written, with natural intonation: {text}",
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=types.SpeechConfig(
                    voice_config=types.VoiceConfig(
                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                            voice_name="Aoede"  # 可选: Aoede, Charon, Fenrir, Kore, Puck
                        )
                    )
                )
            )
        )

        # 获取音频数据
        if not response.candidates or not response.candidates[0].content.parts:
            raise ValueError("TTS 返回空响应")

        audio_part = response.candidates[0].content.parts[0]
        if not hasattr(audio_part, 'inline_data') or not audio_part.inline_data:
            raise ValueError(f"TTS 返回格式错误: {audio_part}")

        audio_data = audio_part.inline_data.data
        audio_bytes = b64.b64decode(audio_data) if isinstance(audio_data, str) else audio_data

        # Gemini 返回的是 PCM 格式，需要转换
        # 尝试用 pydub 处理
        try:
            from pydub import AudioSegment
            audio = AudioSegment.from_wav(io.BytesIO(audio_bytes))
        except Exception:
            # 如果 pydub 失败，尝试直接处理 PCM 数据
            # Gemini TTS 返回 24kHz 16-bit mono PCM
            sample_rate = 24000
            # 创建 WAV 格式
            wav_buffer = io.BytesIO()
            with wave.open(wav_buffer, 'wb') as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(sample_rate)
                wav_file.writeframes(audio_bytes)
            wav_buffer.seek(0)
            from pydub import AudioSegment
            audio = AudioSegment.from_wav(wav_buffer)

        # 导出为 MP3
        mp3_buffer = io.BytesIO()
        audio.export(mp3_buffer, format="mp3")
        mp3_data = mp3_buffer.getvalue()

        # 分析口型
        samples = np.array(audio.get_array_of_samples())
        analyzer = AudioAnalyzer(sample_rate=audio.frame_rate)
        mouth_sequence = analyzer.analyze_audio_to_dict(samples)
        mouth_sequence = smooth_mouth_shapes(mouth_sequence)

        # 开始播放
        state.current_avatar["is_speaking"] = True
        await broadcast_state()

        # 在后台同步口型
        asyncio.create_task(sync_mouth_shapes(mouth_sequence))

        return {
            "audio_base64": base64.b64encode(mp3_data).decode(),
            "duration_ms": len(mouth_sequence) * config.AUDIO_FRAME_DURATION_MS,
            "mouth_sequence": mouth_sequence
        }

    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"TTS 生成失败: {str(e)}")


async def sync_mouth_shapes(sequence: List[dict]):
    """同步推送口型状态"""
    for frame in sequence:
        state.current_avatar["mouth_shape"] = frame["mouth_shape"]
        await broadcast_state()
        await asyncio.sleep(config.AUDIO_FRAME_DURATION_MS / 1000)
    
    # 结束
    state.current_avatar["is_speaking"] = False
    state.current_avatar["mouth_shape"] = "closed"
    await broadcast_state()


@app.post("/api/expression/{expression}")
async def set_expression(expression: str):
    """切换表情"""
    valid = ["neutral", "happy", "sad", "angry", "excited"]
    if expression not in valid:
        raise HTTPException(
            status_code=400,
            detail=f"无效的表情。有效值: {', '.join(valid)}"
        )
    
    state.current_avatar["expression"] = expression
    await broadcast_state()
    
    return {"expression": expression}


# ============ 启动 ============

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
