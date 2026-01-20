# mouth_detector_vl.py
"""
使用 VL 模型检测图片中的嘴巴位置
支持 Gemini 和 Claude
"""

import json
import re
import base64
import numpy as np
from pathlib import Path
from typing import Optional, Dict
from abc import ABC, abstractmethod


class BaseMouthDetector(ABC):
    """嘴巴检测器基类"""
    
    @abstractmethod
    def detect_mouth(self, image_path: str) -> Optional[Dict]:
        """检测嘴巴位置，返回边界框和多边形"""
        pass
    
    def _bbox_to_polygon(self, bbox: Dict, expand: float = 1.1) -> Dict:
        """
        将边界框转换为椭圆形多边形
        expand: 扩大系数，默认扩大 10%
        """
        x, y, w, h = bbox['x'], bbox['y'], bbox['width'], bbox['height']
        center = (x + w/2, y + h/2)
        
        # 生成椭圆上的点
        angles = np.linspace(0, 2*np.pi, 16, endpoint=False)
        polygon = np.array([
            [center[0] + (w/2 * expand) * np.cos(a),
             center[1] + (h/2 * expand) * np.sin(a)]
            for a in angles
        ])
        
        return {
            'center': center,
            'size': (w * expand, h * expand),
            'angle': 0,
            'polygon': polygon,
            'bbox': bbox
        }
    
    def _parse_json_from_text(self, text: str) -> Optional[Dict]:
        """从文本中提取 JSON"""
        # 尝试匹配 JSON 对象
        patterns = [
            r'\{[^{}]*"x"[^{}]*\}',  # 简单 JSON
            r'```json\s*(\{[^`]+\})\s*```',  # Markdown 代码块
            r'```\s*(\{[^`]+\})\s*```',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                try:
                    json_str = match.group(1) if match.lastindex else match.group(0)
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    continue
        
        return None


class GeminiMouthDetector(BaseMouthDetector):
    """使用 Gemini 检测嘴巴"""
    
    def __init__(self, api_key: str):
        import google.generativeai as genai
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel('gemini-3-flash-preview')
    
    def detect_mouth(self, image_path: str) -> Optional[Dict]:
        from PIL import Image
        image = Image.open(image_path)
        img_width, img_height = image.size

        # 明确要求返回 0-1000 归一化坐标
        prompt = f"""Task: Locate the LIPS/MOUTH on the character's face in this image.

IMPORTANT: Return coordinates normalized to 0-1000 scale.
- x=0 means left edge, x=1000 means right edge
- y=0 means top edge, y=1000 means bottom edge

Find the mouth/lips - the part below the nose used for speaking.

Return ONLY this JSON format:
{{"x": LEFT_0_TO_1000, "y": TOP_0_TO_1000, "width": WIDTH_0_TO_1000, "height": HEIGHT_0_TO_1000}}

CRITICAL hints:
- The mouth is typically around y=300-450 (upper third to middle of face area)
- Do NOT detect the body or chest area (that would be y > 600)
- The mouth should be horizontally centered on the face (x around 400-600)

Output only the JSON, nothing else."""

        try:
            response = self.model.generate_content([prompt, image])
            print(f"[DEBUG] Gemini raw response: {response.text}")
            bbox = self._parse_json_from_text(response.text)
            print(f"[DEBUG] Parsed bbox (raw): {bbox}")
            print(f"[DEBUG] Image size: {img_width}x{img_height}")

            if bbox and all(k in bbox for k in ['x', 'y', 'width', 'height']):
                # 智能判断坐标类型
                max_coord = max(bbox['x'], bbox['y'], bbox['x'] + bbox['width'], bbox['y'] + bbox['height'])

                if max_coord <= 1000:
                    # 归一化坐标 (0-1000)，需要转换
                    print(f"[DEBUG] Detected normalized coords (0-1000), converting...")
                    bbox['x'] = int(bbox['x'] / 1000 * img_width)
                    bbox['y'] = int(bbox['y'] / 1000 * img_height)
                    bbox['width'] = int(bbox['width'] / 1000 * img_width)
                    bbox['height'] = int(bbox['height'] / 1000 * img_height)
                else:
                    # 已经是像素坐标，直接使用
                    print(f"[DEBUG] Detected pixel coords, using directly...")
                    bbox['x'] = int(bbox['x'])
                    bbox['y'] = int(bbox['y'])
                    bbox['width'] = int(bbox['width'])
                    bbox['height'] = int(bbox['height'])

                print(f"[DEBUG] Final bbox (pixels): {bbox}")

                # 验证坐标合理性
                if (0 <= bbox['x'] < img_width and
                    0 <= bbox['y'] < img_height and
                    bbox['width'] > 0 and bbox['height'] > 0 and
                    bbox['x'] + bbox['width'] <= img_width and
                    bbox['y'] + bbox['height'] <= img_height):
                    return self._bbox_to_polygon(bbox)
                else:
                    print(f"[DEBUG] Invalid bbox coordinates, out of image bounds")

            return None
        except Exception as e:
            print(f"Gemini API error: {e}")
            return None


class ClaudeMouthDetector(BaseMouthDetector):
    """使用 Claude 检测嘴巴"""
    
    def __init__(self, api_key: str):
        import anthropic
        self.client = anthropic.Anthropic(api_key=api_key)
    
    def detect_mouth(self, image_path: str) -> Optional[Dict]:
        from PIL import Image
        
        # 读取图片
        with open(image_path, 'rb') as f:
            image_data = base64.standard_b64encode(f.read()).decode('utf-8')
        
        # 获取图片尺寸
        img = Image.open(image_path)
        img_width, img_height = img.size
        
        # 确定媒体类型
        suffix = Path(image_path).suffix.lower()
        media_type_map = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.webp': 'image/webp'
        }
        media_type = media_type_map.get(suffix, 'image/png')
        
        try:
            response = self.client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=256,
                messages=[{
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": image_data
                            }
                        },
                        {
                            "type": "text",
                            "text": f"""Detect the mouth/lips region of the character in this image.

Image dimensions: {img_width} x {img_height} pixels

Return ONLY a JSON object with pixel coordinates:
{{"x": <left>, "y": <top>, "width": <width>, "height": <height>}}

Be precise - the bounding box should tightly fit the mouth area with a small margin."""
                        }
                    ]
                }]
            )
            
            bbox = self._parse_json_from_text(response.content[0].text)
            
            if bbox and all(k in bbox for k in ['x', 'y', 'width', 'height']):
                if (0 <= bbox['x'] < img_width and 
                    0 <= bbox['y'] < img_height and
                    bbox['width'] > 0 and bbox['height'] > 0):
                    return self._bbox_to_polygon(bbox)
            
            return None
        except Exception as e:
            print(f"Claude API error: {e}")
            return None


def create_detector(model_type: str, api_key: str) -> BaseMouthDetector:
    """工厂函数：创建检测器"""
    if model_type.lower() == "gemini":
        return GeminiMouthDetector(api_key)
    elif model_type.lower() == "claude":
        return ClaudeMouthDetector(api_key)
    else:
        raise ValueError(f"Unsupported model type: {model_type}")
