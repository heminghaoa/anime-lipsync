# audio_analyzer.py
"""
音频分析模块：分析音频特征，选择对应口型
"""

import numpy as np
from scipy import signal
from enum import Enum
from typing import List, Dict, Tuple
from dataclasses import dataclass
import config


class MouthShape(Enum):
    """口型枚举"""
    CLOSED = "closed"   # 闭合
    HALF = "half"       # 半张
    OPEN = "open"       # 张开
    E = "e"             # 发「え」音（高频）
    U = "u"             # 发「う」音（低频）


@dataclass
class AudioFrame:
    """音频帧分析结果"""
    mouth_shape: MouthShape
    volume: float
    high_freq_ratio: float
    timestamp_ms: float


class AudioAnalyzer:
    """
    音频分析器
    基于音量和频率特征选择口型
    """
    
    def __init__(
        self,
        sample_rate: int = 44100,
        frame_duration_ms: int = None,
        volume_threshold_low: float = None,
        volume_threshold_mid: float = None,
        volume_threshold_high: float = None,
        freq_cutoff: int = None
    ):
        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms or config.AUDIO_FRAME_DURATION_MS
        self.volume_threshold_low = volume_threshold_low or config.VOLUME_THRESHOLD_LOW
        self.volume_threshold_mid = volume_threshold_mid or config.VOLUME_THRESHOLD_MID
        self.volume_threshold_high = volume_threshold_high or config.VOLUME_THRESHOLD_HIGH
        self.freq_cutoff = freq_cutoff or config.FREQ_CUTOFF_HZ
        
        self.frame_size = int(sample_rate * self.frame_duration_ms / 1000)
    
    def analyze_frame(self, audio_chunk: np.ndarray) -> Tuple[float, float]:
        """
        分析单个音频帧
        返回: (音量, 高频比例)
        """
        if len(audio_chunk) == 0:
            return 0.0, 0.5
        
        # 转换为浮点数
        chunk = audio_chunk.astype(np.float32)
        
        # 计算 RMS 音量
        rms = np.sqrt(np.mean(chunk ** 2))
        
        # 归一化（假设 16-bit 音频）
        max_val = 32768.0 if chunk.max() > 1.0 else 1.0
        volume = rms / max_val
        
        # 频率分析
        if volume > self.volume_threshold_low and len(chunk) > 10:
            # FFT
            fft = np.fft.rfft(chunk)
            freqs = np.fft.rfftfreq(len(chunk), 1/self.sample_rate)
            magnitudes = np.abs(fft)
            
            # 计算高低频能量
            low_mask = freqs < self.freq_cutoff
            high_mask = freqs >= self.freq_cutoff
            
            low_energy = np.sum(magnitudes[low_mask] ** 2)
            high_energy = np.sum(magnitudes[high_mask] ** 2)
            total_energy = low_energy + high_energy
            
            high_freq_ratio = high_energy / total_energy if total_energy > 0 else 0.5
        else:
            high_freq_ratio = 0.5
        
        return volume, high_freq_ratio
    
    def select_mouth_shape(self, volume: float, high_freq_ratio: float) -> MouthShape:
        """
        根据音量和频率特征选择口型
        这是 MotionPNGTuber 的核心算法
        """
        if volume < self.volume_threshold_low:
            return MouthShape.CLOSED
        
        elif volume < self.volume_threshold_mid:
            return MouthShape.HALF
        
        else:
            # 大音量时根据频率选择元音口型
            if high_freq_ratio > 0.6:
                return MouthShape.E      # 高频多 → え
            elif high_freq_ratio < 0.35:
                return MouthShape.U      # 低频多 → う
            else:
                return MouthShape.OPEN   # 中等 → 张开
    
    def analyze_audio(self, audio_data: np.ndarray) -> List[AudioFrame]:
        """
        分析完整音频，返回每帧的口型
        """
        results = []
        
        for i in range(0, len(audio_data), self.frame_size):
            chunk = audio_data[i:i + self.frame_size]
            if len(chunk) < self.frame_size // 2:
                continue
            
            volume, high_freq_ratio = self.analyze_frame(chunk)
            shape = self.select_mouth_shape(volume, high_freq_ratio)
            
            results.append(AudioFrame(
                mouth_shape=shape,
                volume=volume,
                high_freq_ratio=high_freq_ratio,
                timestamp_ms=i / self.sample_rate * 1000
            ))
        
        return results
    
    def analyze_audio_to_dict(self, audio_data: np.ndarray) -> List[Dict]:
        """
        分析音频并返回字典列表（方便 JSON 序列化）
        """
        frames = self.analyze_audio(audio_data)
        return [
            {
                'mouth_shape': f.mouth_shape.value,
                'volume': float(f.volume),
                'high_freq_ratio': float(f.high_freq_ratio),
                'timestamp_ms': float(f.timestamp_ms)
            }
            for f in frames
        ]


def smooth_mouth_shapes(
    shapes: List[Dict],
    min_duration_frames: int = 2
) -> List[Dict]:
    """
    平滑口型序列，避免过于频繁的切换
    """
    if len(shapes) < min_duration_frames:
        return shapes
    
    smoothed = shapes.copy()
    
    # 消除过短的口型状态
    i = 0
    while i < len(smoothed):
        # 找到当前状态的持续长度
        current_shape = smoothed[i]['mouth_shape']
        j = i + 1
        while j < len(smoothed) and smoothed[j]['mouth_shape'] == current_shape:
            j += 1
        
        duration = j - i
        
        # 如果持续时间太短，用前一个状态替换
        if duration < min_duration_frames and i > 0:
            prev_shape = smoothed[i - 1]['mouth_shape']
            for k in range(i, j):
                smoothed[k]['mouth_shape'] = prev_shape
        
        i = j
    
    return smoothed
