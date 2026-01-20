# mouth_tracker.py
"""
光流追踪器：追踪视频中的嘴巴位置
"""

import cv2
import numpy as np
from dataclasses import dataclass
from typing import Optional, Tuple, List
import config


@dataclass
class TrackingResult:
    """追踪结果"""
    center: Tuple[float, float]
    size: Tuple[float, float]
    angle: float
    confidence: float
    polygon: np.ndarray
    source: str = "optical_flow"


class MouthTracker:
    """
    增强版光流追踪器
    - 多点追踪提高鲁棒性
    - 异常检测防止跳变
    - 平滑处理减少抖动
    """
    
    def __init__(self):
        # 光流参数
        self.lk_params = dict(
            winSize=(21, 21),
            maxLevel=3,
            criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01)
        )
        
        # 状态
        self.prev_gray = None
        self.prev_points = None
        self.initial_polygon = None
        self.initial_frame = None
        self.cumulative_transform = np.eye(2, 3, dtype=np.float32)
        
        # 配置
        self.quality_threshold = config.TRACKING_QUALITY_THRESHOLD
        self.max_displacement = config.MAX_DISPLACEMENT_PER_FRAME
    
    def initialize(self, frame: np.ndarray, polygon: np.ndarray):
        """
        初始化追踪
        frame: BGR 图像
        polygon: 嘴巴多边形顶点 shape (N, 2)
        """
        self.initial_frame = frame.copy()
        self.initial_polygon = polygon.astype(np.float32).copy()
        self.prev_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        self.cumulative_transform = np.eye(2, 3, dtype=np.float32)
        
        # 在多边形上采样追踪点
        self.prev_points = self._sample_tracking_points(polygon)
        
        return self._polygon_to_result(polygon, 1.0, "initial")
    
    def _sample_tracking_points(self, polygon: np.ndarray, 
                                 num_edge_points: int = 2) -> np.ndarray:
        """
        在多边形上采样追踪点
        包括：顶点、边上的点、质心、质心到顶点的中点
        """
        points = []
        polygon = polygon.astype(np.float32)
        
        # 1. 多边形顶点
        points.extend(polygon.tolist())
        
        # 2. 每条边上的点
        for i in range(len(polygon)):
            p1 = polygon[i]
            p2 = polygon[(i + 1) % len(polygon)]
            for j in range(1, num_edge_points + 1):
                t = j / (num_edge_points + 1)
                points.append((p1 * (1 - t) + p2 * t).tolist())
        
        # 3. 质心
        centroid = polygon.mean(axis=0)
        points.append(centroid.tolist())
        
        # 4. 质心到顶点的中点
        for p in polygon:
            mid = (p + centroid) / 2
            points.append(mid.tolist())
        
        return np.array(points, dtype=np.float32).reshape(-1, 1, 2)
    
    def track(self, frame: np.ndarray) -> Optional[TrackingResult]:
        """
        追踪下一帧
        """
        if self.prev_gray is None or self.prev_points is None:
            return None

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # 光流追踪
        next_points, status, error = cv2.calcOpticalFlowPyrLK(
            self.prev_gray, gray,
            self.prev_points, None,
            **self.lk_params
        )

        # 检查追踪质量
        good_mask = status.flatten() == 1
        success_rate = good_mask.sum() / len(good_mask)

        if success_rate < self.quality_threshold:
            # 追踪失败，但仍然更新灰度图，以便下一帧可以继续尝试
            # 使用当前累积变换的位置重新采样追踪点
            self._recover_tracking(gray)
            return None

        good_old = self.prev_points[good_mask]
        good_new = next_points[good_mask]

        # 检查异常位移
        displacements = np.linalg.norm(
            good_new.reshape(-1, 2) - good_old.reshape(-1, 2),
            axis=1
        )
        valid_mask = displacements < self.max_displacement

        if valid_mask.sum() < len(good_new) * 0.5:
            self._recover_tracking(gray)
            return None

        # 筛选有效点
        good_old = good_old[valid_mask]
        good_new = good_new[valid_mask]

        if len(good_new) < 4:
            self._recover_tracking(gray)
            return None

        # 估计仿射变换（使用 RANSAC 提高鲁棒性）
        M, inliers = cv2.estimateAffinePartial2D(
            good_old.reshape(-1, 2),
            good_new.reshape(-1, 2),
            method=cv2.RANSAC,
            ransacReprojThreshold=3.0
        )

        if M is None:
            self._recover_tracking(gray)
            return None

        # 累积变换（相对于初始帧）
        # 新的累积变换 = 当前变换 * 之前的累积变换
        self.cumulative_transform = self._compose_transforms(
            M, self.cumulative_transform
        )

        # 变换初始多边形到当前位置
        transformed_polygon = cv2.transform(
            self.initial_polygon.reshape(1, -1, 2),
            self.cumulative_transform
        ).reshape(-1, 2)

        # 更新状态
        self.prev_gray = gray
        self.prev_points = next_points

        return self._polygon_to_result(transformed_polygon, success_rate)

    def _recover_tracking(self, gray: np.ndarray):
        """追踪失败时的恢复：更新灰度图并在当前估计位置重新采样追踪点"""
        self.prev_gray = gray
        # 使用当前累积变换计算当前多边形位置
        current_polygon = cv2.transform(
            self.initial_polygon.reshape(1, -1, 2),
            self.cumulative_transform
        ).reshape(-1, 2)
        # 在当前位置重新采样追踪点
        self.prev_points = self._sample_tracking_points(current_polygon)
    
    def _compose_transforms(self, M1: np.ndarray, M2: np.ndarray) -> np.ndarray:
        """组合两个仿射变换"""
        # 转换为 3x3 矩阵
        T1 = np.vstack([M1, [0, 0, 1]])
        T2 = np.vstack([M2, [0, 0, 1]])
        # 矩阵乘法
        T = T1 @ T2
        # 返回 2x3
        return T[:2, :]
    
    def _polygon_to_result(self, polygon: np.ndarray,
                           confidence: float,
                           source: str = "optical_flow") -> TrackingResult:
        """多边形转换为追踪结果"""
        polygon = polygon.astype(np.float32)

        if len(polygon) >= 5:
            try:
                ellipse = cv2.fitEllipse(polygon)
                center, axes, angle = ellipse
                # cv2.fitEllipse 返回:
                #   axes = (短轴直径, 长轴直径)
                #   angle = 短轴相对于水平方向的角度
                #
                # 我们需要转换为 size=(宽度, 高度)，其中宽度是水平方向的尺寸
                # angle=90° 表示短轴垂直 → 长轴水平 → 水平椭圆
                # angle=0°  表示短轴水平 → 长轴垂直 → 垂直椭圆
                short_diam, long_diam = axes

                # 规范化角度到 [0, 180)
                angle_normalized = angle % 180

                # 当 angle 接近 90°时，短轴垂直，长轴水平
                # 当 angle 接近 0° 或 180°时，短轴水平，长轴垂直
                if 45 <= angle_normalized <= 135:
                    # 短轴接近垂直 → 长轴接近水平
                    # width = 长轴, height = 短轴
                    width, height = long_diam, short_diam
                    # 调整角度为椭圆相对水平的偏移（90°时为0°）
                    final_angle = angle_normalized - 90
                else:
                    # 短轴接近水平 → 长轴接近垂直
                    # width = 短轴, height = 长轴
                    width, height = short_diam, long_diam
                    # 调整角度
                    final_angle = angle_normalized if angle_normalized < 45 else angle_normalized - 180

                axes = (width, height)
                angle = final_angle
            except cv2.error:
                # fitEllipse 失败时使用边界框
                rect = cv2.boundingRect(polygon.astype(np.int32))
                center = (rect[0] + rect[2]/2, rect[1] + rect[3]/2)
                axes = (rect[2], rect[3])
                angle = 0
        else:
            rect = cv2.boundingRect(polygon.astype(np.int32))
            center = (rect[0] + rect[2]/2, rect[1] + rect[3]/2)
            axes = (rect[2], rect[3])
            angle = 0

        return TrackingResult(
            center=center,
            size=axes,
            angle=angle,
            confidence=confidence,
            polygon=polygon,
            source=source
        )
    
    def reset(self, frame: np.ndarray):
        """重置追踪（使用初始多边形）"""
        if self.initial_polygon is not None:
            self.prev_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            self.prev_points = self._sample_tracking_points(self.initial_polygon)
            self.cumulative_transform = np.eye(2, 3, dtype=np.float32)


def smooth_results(results: List[dict], window: int = None) -> List[dict]:
    """
    平滑处理追踪结果
    """
    if window is None:
        window = config.SMOOTHING_WINDOW
    
    if len(results) < window:
        return results
    
    smoothed = []
    
    for i in range(len(results)):
        start = max(0, i - window // 2)
        end = min(len(results), i + window // 2 + 1)
        window_data = results[start:end]
        
        # 只平滑高置信度的帧
        valid = [r for r in window_data if r.get('confidence', 0) > 0.6]
        
        if valid:
            avg_center = np.mean([r['center'] for r in valid], axis=0)
            avg_size = np.mean([r['size'] for r in valid], axis=0)
            avg_angle = np.mean([r['angle'] for r in valid])
            
            smoothed_r = results[i].copy()
            smoothed_r['center'] = avg_center.tolist()
            smoothed_r['size'] = avg_size.tolist()
            smoothed_r['angle'] = float(avg_angle)
            smoothed.append(smoothed_r)
        else:
            smoothed.append(results[i])
    
    return smoothed


def fix_loop_discontinuity(results: List[dict], 
                           threshold: float = 5.0,
                           transition_frames: int = 5) -> List[dict]:
    """
    修复循环视频首尾不连续的问题
    """
    if len(results) < transition_frames * 2:
        return results
    
    first = results[0]
    last = results[-1]
    
    # 计算首尾差异
    center_diff = np.linalg.norm(
        np.array(first['center']) - np.array(last['center'])
    )
    
    if center_diff > threshold:
        # 对最后几帧做插值过渡
        for i in range(transition_frames):
            idx = -(transition_frames - i)
            t = (i + 1) / transition_frames
            
            results[idx]['center'] = [
                results[idx]['center'][0] * (1-t) + first['center'][0] * t,
                results[idx]['center'][1] * (1-t) + first['center'][1] * t
            ]
            results[idx]['size'] = [
                results[idx]['size'][0] * (1-t) + first['size'][0] * t,
                results[idx]['size'][1] * (1-t) + first['size'][1] * t
            ]
            results[idx]['angle'] = (
                results[idx]['angle'] * (1-t) + first['angle'] * t
            )
    
    return results
