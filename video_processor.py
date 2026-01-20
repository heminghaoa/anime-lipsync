# video_processor.py
"""
视频处理模块：VL 检测 + 光流追踪 + 生成无口视频
"""

import cv2
import numpy as np
import json
import subprocess
import shutil
from pathlib import Path
from typing import Optional, Dict, List, Callable
import asyncio

from mouth_detector_vl import create_detector, BaseMouthDetector
from mouth_tracker import MouthTracker, smooth_results, fix_loop_discontinuity, TrackingResult
import config


def convert_to_h264(input_path: str, output_path: str) -> bool:
    """
    将视频转换为 H.264 编码（浏览器兼容）
    如果 ffmpeg 不可用，则直接移动文件
    返回是否成功转换
    """
    ffmpeg_path = None

    # 尝试使用 imageio-ffmpeg 提供的 ffmpeg
    try:
        import imageio_ffmpeg
        ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        pass

    # 尝试使用系统 ffmpeg
    if not ffmpeg_path:
        try:
            result = subprocess.run(['ffmpeg', '-version'], capture_output=True, timeout=5)
            if result.returncode == 0:
                ffmpeg_path = 'ffmpeg'
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass

    if ffmpeg_path:
        try:
            # 使用 ffmpeg 转换
            subprocess.run([
                ffmpeg_path, '-y', '-i', input_path,
                '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
                '-pix_fmt', 'yuv420p',  # 确保浏览器兼容
                '-movflags', '+faststart',  # 支持流式播放
                output_path
            ], capture_output=True, timeout=300)
            # 删除临时文件
            if input_path != output_path:
                Path(input_path).unlink(missing_ok=True)
            return True
        except subprocess.TimeoutExpired:
            pass

    # ffmpeg 不可用，直接移动/重命名
    if input_path != output_path:
        shutil.move(input_path, output_path)
    return False


class VideoProcessor:
    """
    视频处理器（关键帧 VL + 插值方案）
    1. 关键帧用 VL 模型检测嘴巴位置
    2. 中间帧使用线性插值
    3. 生成无口视频
    4. 输出口部位置数据
    """

    def __init__(self, vl_model: str = None, api_key: str = None):
        """
        vl_model: "gemini" 或 "claude"
        api_key: API 密钥
        """
        model = vl_model or config.VL_MODEL
        key = api_key or (config.GEMINI_API_KEY if model == "gemini" else config.CLAUDE_API_KEY)

        if not key:
            raise ValueError(f"未配置 {model.upper()}_API_KEY")

        self.detector = create_detector(model, key)
        self.keyframe_interval = 15  # 每 15 帧检测一次（约 0.5-0.6 秒）

    async def process_video(
        self,
        video_path: str,
        output_dir: str,
        progress_callback: Optional[Callable[[int, int, str], None]] = None
    ) -> Dict:
        """
        处理视频（关键帧 VL + 插值）

        Args:
            video_path: 输入视频路径
            output_dir: 输出目录
            progress_callback: 进度回调函数 (current, total, message)

        Returns:
            处理结果字典
        """
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            raise ValueError(f"无法打开视频: {video_path}")

        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # 计算关键帧索引
        keyframe_indices = list(range(0, total_frames, self.keyframe_interval))
        if keyframe_indices[-1] != total_frames - 1:
            keyframe_indices.append(total_frames - 1)  # 确保最后一帧也是关键帧

        # 1. 第一阶段：提取所有关键帧并用 VL 检测
        if progress_callback:
            progress_callback(0, total_frames, "提取关键帧...")

        keyframe_data = {}  # {frame_idx: region_data}
        temp_frame_path = output_dir / "temp_frame.png"
        first_frame = None
        first_mouth_region = None

        for i, kf_idx in enumerate(keyframe_indices):
            cap.set(cv2.CAP_PROP_POS_FRAMES, kf_idx)
            ret, frame = cap.read()
            if not ret:
                continue

            if kf_idx == 0:
                first_frame = frame.copy()
                first_frame_path = output_dir / "first_frame.png"
                cv2.imwrite(str(first_frame_path), first_frame)

            cv2.imwrite(str(temp_frame_path), frame)

            if progress_callback:
                progress_callback(i, len(keyframe_indices),
                                  f"VL 检测关键帧 {i+1}/{len(keyframe_indices)}...")

            try:
                mouth_region = self.detector.detect_mouth(str(temp_frame_path))
                if mouth_region is not None:
                    keyframe_data[kf_idx] = {
                        'center': list(mouth_region['center']),
                        'size': list(mouth_region['size']),
                        'angle': float(mouth_region['angle']),
                        'bbox': mouth_region['bbox']
                    }
                    if kf_idx == 0:
                        first_mouth_region = mouth_region
            except Exception as e:
                print(f"[WARNING] VL detect failed at frame {kf_idx}: {e}")

        # 清理临时文件
        temp_frame_path.unlink(missing_ok=True)

        if not keyframe_data or first_mouth_region is None:
            raise ValueError("AI 未能检测到嘴巴，请确保视频中有清晰的角色面部")

        # 2. 第二阶段：插值生成所有帧的数据
        if progress_callback:
            progress_callback(0, total_frames, "生成插值数据...")

        results = self._interpolate_all_frames(keyframe_data, total_frames)

        # 3. 第三阶段：生成无口视频
        if progress_callback:
            progress_callback(0, total_frames, "生成无口视频...")

        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)

        mouthless_video_path = output_dir / "mouthless_video.mp4"
        mouthless_temp_path = output_dir / "mouthless_video_temp.mp4"
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        out_video = cv2.VideoWriter(
            str(mouthless_temp_path), fourcc, fps, (width, height)
        )

        frame_idx = 0
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break

            region = results[frame_idx]
            current_region = {
                'center': region['center'],
                'size': region['size'],
                'angle': region['angle']
            }

            mouthless_frame = self._erase_mouth(frame, current_region)
            out_video.write(mouthless_frame)

            frame_idx += 1

            if progress_callback and frame_idx % 20 == 0:
                progress_callback(frame_idx, total_frames,
                                  f"生成无口视频... ({frame_idx}/{total_frames})")

        cap.release()
        out_video.release()

        # 转换为 H.264 编码
        convert_to_h264(str(mouthless_temp_path), str(mouthless_video_path))

        # 4. 后处理
        if progress_callback:
            progress_callback(total_frames, total_frames, "后处理...")

        results = smooth_results(results)
        results = fix_loop_discontinuity(results)

        # 5. 保存结果
        vl_count = sum(1 for r in results if r.get('source') == 'vl_model')
        output_data = {
            'video_info': {
                'fps': fps,
                'total_frames': total_frames,
                'width': width,
                'height': height,
                'duration_seconds': total_frames / fps
            },
            'detection_info': {
                'vl_model_bbox': first_mouth_region['bbox'],
                'keyframe_count': len(keyframe_data),
                'keyframe_interval': self.keyframe_interval,
                'tracking_success_rate': vl_count / total_frames if total_frames > 0 else 0
            },
            'regions': results
        }

        regions_path = output_dir / "mouth_regions.json"
        with open(regions_path, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, indent=2, ensure_ascii=False)

        # 6. 生成预览图
        preview_path = output_dir / "detection_preview.png"
        self._save_preview(first_frame, first_mouth_region, str(preview_path))

        if progress_callback:
            progress_callback(total_frames, total_frames, "完成!")

        return {
            'success': True,
            'total_frames': total_frames,
            'keyframe_count': len(keyframe_data),
            'success_rate': 1.0,  # 关键帧+插值方案成功率总是 100%
            'mouth_bbox': first_mouth_region['bbox'],
            'output_files': {
                'regions_json': str(regions_path),
                'mouthless_video': str(mouthless_video_path),
                'preview_image': str(preview_path),
                'first_frame': str(first_frame_path)
            }
        }

    def _interpolate_all_frames(self, keyframe_data: Dict, total_frames: int) -> List[Dict]:
        """
        使用关键帧数据插值生成所有帧的嘴巴位置
        """
        results = []
        sorted_keyframes = sorted(keyframe_data.keys())

        for frame_idx in range(total_frames):
            if frame_idx in keyframe_data:
                # 关键帧，直接使用 VL 检测结果
                kf = keyframe_data[frame_idx]
                results.append({
                    'frame': frame_idx,
                    'center': kf['center'],
                    'size': kf['size'],
                    'angle': kf['angle'],
                    'confidence': 1.0,
                    'source': 'vl_model'
                })
            else:
                # 非关键帧，使用线性插值
                # 找前后关键帧
                prev_kf = None
                next_kf = None

                for kf_idx in sorted_keyframes:
                    if kf_idx < frame_idx:
                        prev_kf = kf_idx
                    elif kf_idx > frame_idx and next_kf is None:
                        next_kf = kf_idx
                        break

                if prev_kf is not None and next_kf is not None:
                    # 线性插值
                    t = (frame_idx - prev_kf) / (next_kf - prev_kf)
                    prev_data = keyframe_data[prev_kf]
                    next_data = keyframe_data[next_kf]

                    interpolated = {
                        'frame': frame_idx,
                        'center': [
                            prev_data['center'][0] * (1 - t) + next_data['center'][0] * t,
                            prev_data['center'][1] * (1 - t) + next_data['center'][1] * t
                        ],
                        'size': [
                            prev_data['size'][0] * (1 - t) + next_data['size'][0] * t,
                            prev_data['size'][1] * (1 - t) + next_data['size'][1] * t
                        ],
                        'angle': prev_data['angle'] * (1 - t) + next_data['angle'] * t,
                        'confidence': 0.9,
                        'source': 'interpolated'
                    }
                    results.append(interpolated)
                elif prev_kf is not None:
                    # 只有前一个关键帧，使用它
                    kf = keyframe_data[prev_kf]
                    results.append({
                        'frame': frame_idx,
                        'center': kf['center'].copy(),
                        'size': kf['size'].copy(),
                        'angle': kf['angle'],
                        'confidence': 0.8,
                        'source': 'extrapolated'
                    })
                elif next_kf is not None:
                    # 只有后一个关键帧，使用它
                    kf = keyframe_data[next_kf]
                    results.append({
                        'frame': frame_idx,
                        'center': kf['center'].copy(),
                        'size': kf['size'].copy(),
                        'angle': kf['angle'],
                        'confidence': 0.8,
                        'source': 'extrapolated'
                    })

        return results

    def _erase_mouth(self, frame: np.ndarray, region: Dict) -> np.ndarray:
        """
        消除嘴巴区域（使用 inpainting）
        """
        h, w = frame.shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)
        
        center = tuple(map(int, region['center']))
        axes = tuple(map(int, [s/2 for s in region['size']]))
        angle = region.get('angle', 0)
        
        # 绘制椭圆遮罩
        cv2.ellipse(mask, center, axes, angle, 0, 360, 255, -1)
        
        # 稍微膨胀遮罩以确保完全覆盖
        kernel = np.ones((5, 5), np.uint8)
        mask = cv2.dilate(mask, kernel, iterations=1)
        
        # 使用 inpainting 填充
        result = cv2.inpaint(frame, mask, inpaintRadius=5, flags=cv2.INPAINT_TELEA)
        
        return result
    
    def _save_preview(self, frame: np.ndarray, region: Dict, output_path: str):
        """保存检测预览图"""
        preview = frame.copy()
        
        center = tuple(map(int, region['center']))
        axes = tuple(map(int, [s/2 for s in region['size']]))
        angle = region.get('angle', 0)
        
        # 绘制检测框
        cv2.ellipse(preview, center, axes, angle, 0, 360, (0, 255, 0), 2)
        cv2.circle(preview, center, 4, (0, 0, 255), -1)
        
        # 绘制边界框
        bbox = region['bbox']
        cv2.rectangle(
            preview,
            (int(bbox['x']), int(bbox['y'])),
            (int(bbox['x'] + bbox['width']), int(bbox['y'] + bbox['height'])),
            (255, 0, 0), 2
        )
        
        # 添加文字
        cv2.putText(preview, "Detected Mouth Region", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        
        cv2.imwrite(output_path, preview)


def generate_preview_video(
    video_path: str,
    regions_path: str,
    output_path: str
):
    """
    生成带追踪标注的预览视频
    """
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    with open(regions_path, 'r') as f:
        data = json.load(f)
    regions = data['regions']

    # 尝试使用 H.264 编码（浏览器兼容），如果不可用则用 mp4v
    # avc1/H264 是浏览器原生支持的编码
    temp_output = output_path.replace('.mp4', '_temp.mp4')
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    out = cv2.VideoWriter(temp_output, fourcc, fps, (width, height))
    
    for i, region in enumerate(regions):
        ret, frame = cap.read()
        if not ret:
            break
        
        # 绘制嘴巴区域
        center = tuple(map(int, region['center']))
        axes = tuple(map(int, [s/2 for s in region['size']]))
        angle = region['angle']
        
        # 根据来源选择颜色
        color_map = {
            'vl_model': (0, 255, 0),       # 绿色 - VL 检测
            'interpolated': (0, 255, 255), # 黄色 - 插值
            'extrapolated': (0, 165, 255)  # 橙色 - 外推
        }
        color = color_map.get(region.get('source', ''), (255, 255, 255))
        
        cv2.ellipse(frame, center, axes, angle, 0, 360, color, 2)
        cv2.circle(frame, center, 3, (0, 0, 255), -1)
        
        # 显示信息
        cv2.putText(frame, f"Frame: {i}", (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        cv2.putText(frame, f"Conf: {region['confidence']:.2f}", (10, 60),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        cv2.putText(frame, f"Source: {region.get('source', 'N/A')}", (10, 90),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        
        out.write(frame)

    cap.release()
    out.release()

    # 转换为 H.264 编码（浏览器兼容）
    convert_to_h264(temp_output, output_path)
