# mouth_extractor.py
"""
从视频中自动提取口型精灵图
通过分析嘴部区域的像素变化，自动聚类成不同口型状态
"""

import cv2
import numpy as np
from pathlib import Path
from typing import List, Dict, Tuple, Optional
from sklearn.cluster import KMeans
from collections import defaultdict
import json


class MouthExtractor:
    """从视频中提取口型精灵图"""

    def __init__(self, n_mouth_shapes: int = 5):
        """
        n_mouth_shapes: 要提取的口型数量（默认5种：closed, half, open, e, u）
        """
        self.n_shapes = n_mouth_shapes
        self.shape_names = ['closed', 'half', 'open', 'e', 'u']

    def extract_mouth_sprites(
        self,
        video_path: str,
        regions_path: str,
        output_dir: str,
        padding: float = 1.3
    ) -> Dict:
        """
        从视频中提取口型精灵图

        Args:
            video_path: 原始视频路径
            regions_path: mouth_regions.json 路径
            output_dir: 输出目录
            padding: 裁剪区域的扩展倍数

        Returns:
            提取结果字典
        """
        output_dir = Path(output_dir)
        sprites_dir = output_dir / "extracted_sprites"
        sprites_dir.mkdir(parents=True, exist_ok=True)

        # 加载追踪数据
        with open(regions_path, 'r') as f:
            data = json.load(f)
        regions = data['regions']

        # 打开视频
        cap = cv2.VideoCapture(video_path)

        # 收集所有嘴部区域图片
        mouth_images = []
        frame_indices = []
        mouth_data = []

        frame_idx = 0
        while cap.isOpened():
            ret, frame = cap.read()
            if not ret or frame_idx >= len(regions):
                break

            region = regions[frame_idx]

            # 裁剪嘴部区域
            mouth_img, crop_info = self._crop_mouth_region(
                frame, region, padding
            )

            if mouth_img is not None:
                mouth_images.append(mouth_img)
                frame_indices.append(frame_idx)
                mouth_data.append({
                    'frame': frame_idx,
                    'region': region,
                    'crop_info': crop_info
                })

            frame_idx += 1

        cap.release()

        if len(mouth_images) < self.n_shapes:
            return {
                'success': False,
                'error': f'提取的嘴部图片数量不足 ({len(mouth_images)})'
            }

        # 分析并聚类
        clusters, features = self._cluster_mouth_shapes(mouth_images)

        # 为每个聚类选择代表帧
        representatives = self._select_representatives(
            mouth_images, clusters, features, frame_indices
        )

        # 保存提取的精灵图
        extracted_sprites = {}
        for i, (shape_name, rep_data) in enumerate(
            zip(self.shape_names[:len(representatives)], representatives)
        ):
            sprite_path = sprites_dir / f"{shape_name}.png"

            # 获取原始帧并裁剪（带透明背景）
            cap = cv2.VideoCapture(video_path)
            cap.set(cv2.CAP_PROP_POS_FRAMES, rep_data['frame_idx'])
            ret, frame = cap.read()
            cap.release()

            if ret:
                region = regions[rep_data['frame_idx']]
                sprite = self._create_sprite_with_alpha(frame, region, padding)
                cv2.imwrite(str(sprite_path), sprite)

                extracted_sprites[shape_name] = {
                    'path': str(sprite_path),
                    'frame_idx': rep_data['frame_idx'],
                    'cluster_size': rep_data['cluster_size'],
                    'openness': rep_data.get('openness', 0)
                }

        # 保存提取信息
        info_path = sprites_dir / "extraction_info.json"
        with open(info_path, 'w', encoding='utf-8') as f:
            json.dump({
                'total_frames': len(regions),
                'extracted_frames': len(mouth_images),
                'n_clusters': self.n_shapes,
                'sprites': extracted_sprites
            }, f, indent=2, ensure_ascii=False)

        return {
            'success': True,
            'sprites_dir': str(sprites_dir),
            'sprites': extracted_sprites,
            'total_frames_analyzed': len(mouth_images)
        }

    def _crop_mouth_region(
        self,
        frame: np.ndarray,
        region: Dict,
        padding: float
    ) -> Tuple[Optional[np.ndarray], Dict]:
        """裁剪嘴部区域"""
        h, w = frame.shape[:2]

        cx, cy = region['center']
        rw, rh = region['size']

        # 扩展裁剪区域
        crop_w = int(rw * padding)
        crop_h = int(rh * padding)

        x1 = max(0, int(cx - crop_w / 2))
        y1 = max(0, int(cy - crop_h / 2))
        x2 = min(w, int(cx + crop_w / 2))
        y2 = min(h, int(cy + crop_h / 2))

        if x2 <= x1 or y2 <= y1:
            return None, {}

        cropped = frame[y1:y2, x1:x2]

        # 统一尺寸（用于聚类）
        target_size = (64, 48)  # 宽x高
        resized = cv2.resize(cropped, target_size)

        return resized, {
            'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2,
            'original_size': (x2 - x1, y2 - y1)
        }

    def _cluster_mouth_shapes(
        self,
        mouth_images: List[np.ndarray]
    ) -> Tuple[np.ndarray, np.ndarray]:
        """使用 KMeans 聚类口型"""
        # 提取特征
        features = []
        for img in mouth_images:
            # 转灰度
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

            # 计算特征：
            # 1. 平均亮度（嘴巴张开时内部较暗）
            mean_brightness = np.mean(gray)

            # 2. 中心区域亮度（嘴巴中心）
            h, w = gray.shape
            center_region = gray[h//4:3*h//4, w//4:3*w//4]
            center_brightness = np.mean(center_region)

            # 3. 垂直梯度（嘴巴张开时上下边缘明显）
            sobel_y = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=3)
            v_gradient = np.mean(np.abs(sobel_y))

            # 4. 水平梯度
            sobel_x = cv2.Sobel(gray, cv2.CV_64F, 1, 0, ksize=3)
            h_gradient = np.mean(np.abs(sobel_x))

            # 5. 展平像素（降维后的）
            flat = cv2.resize(gray, (16, 12)).flatten() / 255.0

            feature = np.concatenate([
                [mean_brightness / 255, center_brightness / 255,
                 v_gradient / 100, h_gradient / 100],
                flat
            ])
            features.append(feature)

        features = np.array(features)

        # KMeans 聚类
        kmeans = KMeans(n_clusters=self.n_shapes, random_state=42, n_init=10)
        clusters = kmeans.fit_predict(features)

        return clusters, features

    def _select_representatives(
        self,
        mouth_images: List[np.ndarray],
        clusters: np.ndarray,
        features: np.ndarray,
        frame_indices: List[int]
    ) -> List[Dict]:
        """为每个聚类选择代表帧，并按"张开程度"排序"""
        # 计算每个聚类的"张开程度"（基于中心亮度反比）
        cluster_openness = {}
        cluster_data = defaultdict(list)

        for i, (cluster_id, feature, frame_idx) in enumerate(
            zip(clusters, features, frame_indices)
        ):
            cluster_data[cluster_id].append({
                'idx': i,
                'frame_idx': frame_idx,
                'feature': feature
            })

            # 中心亮度越低 = 嘴巴越张开（内部黑色）
            center_brightness = feature[1]  # 第二个特征是中心亮度
            if cluster_id not in cluster_openness:
                cluster_openness[cluster_id] = []
            cluster_openness[cluster_id].append(1 - center_brightness)

        # 计算每个聚类的平均张开程度
        avg_openness = {
            cid: np.mean(vals) for cid, vals in cluster_openness.items()
        }

        # 按张开程度排序聚类
        sorted_clusters = sorted(avg_openness.keys(), key=lambda x: avg_openness[x])

        # 为每个聚类选择最接近中心的样本作为代表
        representatives = []
        for cluster_id in sorted_clusters:
            data_list = cluster_data[cluster_id]

            # 计算聚类中心
            cluster_features = np.array([d['feature'] for d in data_list])
            center = np.mean(cluster_features, axis=0)

            # 找最接近中心的样本
            distances = [np.linalg.norm(d['feature'] - center) for d in data_list]
            best_idx = np.argmin(distances)
            best_data = data_list[best_idx]

            representatives.append({
                'frame_idx': best_data['frame_idx'],
                'cluster_id': cluster_id,
                'cluster_size': len(data_list),
                'openness': avg_openness[cluster_id]
            })

        return representatives

    def _create_sprite_with_alpha(
        self,
        frame: np.ndarray,
        region: Dict,
        padding: float
    ) -> np.ndarray:
        """创建带透明背景的口型精灵图"""
        h, w = frame.shape[:2]

        cx, cy = region['center']
        rw, rh = region['size']

        # 裁剪区域 - 使用固定的输出尺寸
        crop_w = int(rw * padding)
        crop_h = int(rh * padding)

        x1 = max(0, int(cx - crop_w / 2))
        y1 = max(0, int(cy - crop_h / 2))
        x2 = min(w, int(cx + crop_w / 2))
        y2 = min(h, int(cy + crop_h / 2))

        cropped = frame[y1:y2, x1:x2].copy()
        crop_height, crop_width = cropped.shape[:2]

        # 创建椭圆形遮罩 - 修正中心点和轴的计算
        mask = np.zeros((crop_height, crop_width), dtype=np.uint8)

        # 中心点相对于裁剪区域
        center_local = (crop_width // 2, crop_height // 2)

        # 椭圆轴 - 填满大部分裁剪区域
        axes = (int(crop_width * 0.48), int(crop_height * 0.48))
        cv2.ellipse(mask, center_local, axes, 0, 0, 360, 255, -1)

        # 轻微羽化边缘（保持椭圆形状清晰）
        mask = cv2.GaussianBlur(mask, (7, 7), 0)

        # 增强对比度，使边缘更清晰
        mask = np.clip(mask * 1.5, 0, 255).astype(np.uint8)

        # 创建 BGRA 图片
        bgra = cv2.cvtColor(cropped, cv2.COLOR_BGR2BGRA)
        bgra[:, :, 3] = mask

        return bgra


def extract_sprites_from_task(task_dir: str) -> Dict:
    """从任务目录提取口型精灵图"""
    task_dir = Path(task_dir)

    # 查找必要文件
    regions_path = task_dir / "mouth_regions.json"
    if not regions_path.exists():
        return {'success': False, 'error': 'mouth_regions.json 不存在'}

    # 从 regions 获取视频路径（或使用上传的视频）
    # 这里需要传入原始视频路径

    extractor = MouthExtractor()
    # 需要在调用时提供 video_path
    return {'success': False, 'error': '需要提供视频路径'}
