// app.js - MotionPNGTuber 前端逻辑

// ============ 全局状态 ============
const state = {
    taskId: null,
    ws: null,
    currentStep: 1,
    mouthRegions: null,
    mouthSprites: {},
    currentExpression: 'neutral',
    currentMouthShape: 'closed',
    videoElement: null,
    canvas: null,
    ctx: null,
    // 嘴部区域调整相关
    adjustmentCanvas: null,
    adjustmentCtx: null,
    firstFrameImage: null,
    originalRegion: null,
    adjustedRegion: {
        center: [0, 0],
        size: [100, 60],
        angle: 0
    },
    isDragging: false,
    imageScale: 1
};

// ============ 初始化 ============
document.addEventListener('DOMContentLoaded', () => {
    initDragAndDrop();
    initFileInput();
    connectWebSocket();
});

function initDragAndDrop() {
    const dropZone = document.getElementById('drop-zone');
    
    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, preventDefaults);
    });
    
    ['dragenter', 'dragover'].forEach(eventName => {
        dropZone.addEventListener(eventName, () => dropZone.classList.add('dragover'));
    });
    
    ['dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, () => dropZone.classList.remove('dragover'));
    });
    
    dropZone.addEventListener('drop', handleDrop);
}

function preventDefaults(e) {
    e.preventDefault();
    e.stopPropagation();
}

function handleDrop(e) {
    const files = e.dataTransfer.files;
    if (files.length > 0) {
        handleVideoFile(files[0]);
    }
}

function initFileInput() {
    document.getElementById('video-input').addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleVideoFile(e.target.files[0]);
        }
    });
}

// ============ WebSocket ============
function connectWebSocket() {
    const wsUrl = `ws://${window.location.host}/ws`;
    state.ws = new WebSocket(wsUrl);
    
    state.ws.onopen = () => {
        document.getElementById('connection-status').textContent = '🟢 已连接';
    };
    
    state.ws.onclose = () => {
        document.getElementById('connection-status').textContent = '🔴 未连接';
        // 自动重连
        setTimeout(connectWebSocket, 3000);
    };
    
    state.ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        updateAvatarState(data);
    };
}

function updateAvatarState(data) {
    state.currentExpression = data.expression;
    state.currentMouthShape = data.mouth_shape;
    
    // 更新 UI
    document.getElementById('current-expression').textContent = data.expression;
    document.getElementById('current-mouth').textContent = data.mouth_shape;
    
    // 更新表情按钮状态
    document.querySelectorAll('.expr-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.expr === data.expression);
    });
    
    // 重绘口型
    renderMouth();
}

// ============ 视频上传 ============
async function useSampleVideo() {
    // 使用示例视频
    showProcessingPanel();
    updateProgress(0, '加载示例视频...');

    try {
        const resp = await fetch('/api/use-sample-video', { method: 'POST' });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '加载示例视频失败');
        }

        const uploadData = await resp.json();
        state.taskId = uploadData.task_id;

        updateProgress(10, `示例视频已加载 (${uploadData.size_mb}MB)，开始处理...`);
        setStep(2);

        await startProcessing();

    } catch (error) {
        updateProgress(0, `错误: ${error.message}`);
        document.getElementById('status-badge').textContent = '失败';
        document.getElementById('status-badge').className = 'status-badge failed';
    }
}

async function handleVideoFile(file) {
    // 验证文件类型
    const validTypes = ['.mp4', '.webm', '.mov', '.avi'];
    const ext = '.' + file.name.split('.').pop().toLowerCase();
    
    if (!validTypes.includes(ext)) {
        alert(`不支持的文件格式。支持: ${validTypes.join(', ')}`);
        return;
    }
    
    // 显示处理面板
    showProcessingPanel();
    updateProgress(0, '正在上传视频...');
    
    try {
        // 上传视频
        const formData = new FormData();
        formData.append('video', file);
        
        const uploadResp = await fetch('/api/upload-video', {
            method: 'POST',
            body: formData
        });
        
        if (!uploadResp.ok) {
            const err = await uploadResp.json();
            throw new Error(err.detail || '上传失败');
        }
        
        const uploadData = await uploadResp.json();
        state.taskId = uploadData.task_id;
        
        updateProgress(10, `视频已上传 (${uploadData.size_mb}MB)，开始处理...`);
        setStep(2);
        
        // 开始处理
        await startProcessing();
        
    } catch (error) {
        updateProgress(0, `错误: ${error.message}`);
        document.getElementById('status-badge').textContent = '失败';
        document.getElementById('status-badge').className = 'status-badge failed';
    }
}

async function startProcessing() {
    const resp = await fetch(`/api/process/${state.taskId}`, { method: 'POST' });
    
    if (!resp.ok) {
        const err = await resp.json();
        throw new Error(err.detail || '处理请求失败');
    }
    
    // 轮询进度
    pollProgress();
}

async function pollProgress() {
    try {
        const resp = await fetch(`/api/task/${state.taskId}`);
        const data = await resp.json();
        
        updateProgress(data.progress, data.message);
        
        const badge = document.getElementById('status-badge');
        
        if (data.status === 'processing') {
            badge.textContent = '处理中';
            badge.className = 'status-badge processing';
            document.getElementById('processing-icon').innerHTML = '<div class="spinner"></div>';
            setTimeout(pollProgress, 1000);
        } else if (data.status === 'completed') {
            badge.textContent = '完成';
            badge.className = 'status-badge completed';
            document.getElementById('processing-icon').textContent = '✅';
            onProcessingComplete(data.result);

            // 恢复调整按钮
            const adjBtn = document.querySelector('#adjustment-section button');
            if (adjBtn) {
                adjBtn.disabled = false;
                adjBtn.textContent = '✅ 应用调整并重新处理';
            }
        } else if (data.status === 'failed') {
            badge.textContent = '失败';
            badge.className = 'status-badge failed';
            document.getElementById('processing-icon').textContent = '❌';

            // 恢复调整按钮
            const adjBtn = document.querySelector('#adjustment-section button');
            if (adjBtn) {
                adjBtn.disabled = false;
                adjBtn.textContent = '✅ 应用调整并重新处理';
            }
        } else {
            setTimeout(pollProgress, 1000);
        }
    } catch (error) {
        console.error('Poll error:', error);
        setTimeout(pollProgress, 2000);
    }
}

function onProcessingComplete(result) {
    // 显示预览
    document.getElementById('preview-section').style.display = 'grid';
    document.getElementById('preview-image').src = `/api/task/${state.taskId}/preview?t=${Date.now()}`;

    // 显示统计
    document.getElementById('stat-frames').textContent = result.total_frames;
    document.getElementById('stat-success').textContent = `${(result.success_rate * 100).toFixed(1)}%`;
    document.getElementById('stat-fps').textContent = result.output_files ? 'OK' : '-';
    document.getElementById('stat-duration').textContent = `${result.total_frames}帧`;

    // 显示追踪预览视频
    document.getElementById('tracking-preview-section').style.display = 'block';
    document.getElementById('tracking-preview-video').src = `/api/task/${state.taskId}/video/tracking-preview?t=${Date.now()}`;

    // 加载口部位置数据
    loadMouthRegions();

    // 显示嘴部区域调整面板
    document.getElementById('adjustment-section').style.display = 'block';
    initAdjustmentCanvas();

    // 显示下一步
    setStep(3);
    document.getElementById('sprites-section').style.display = 'block';
}

async function loadMouthRegions() {
    try {
        const resp = await fetch(`/api/task/${state.taskId}/regions`);
        const data = await resp.json();
        state.mouthRegions = data.regions;
        
        // 更新统计显示
        const info = data.video_info;
        document.getElementById('stat-fps').textContent = info.fps.toFixed(1);
        document.getElementById('stat-duration').textContent = `${info.duration_seconds.toFixed(1)}s`;
    } catch (error) {
        console.error('Failed to load mouth regions:', error);
    }
}

// ============ 口型精灵上传 ============
function selectSprite(shape) {
    document.getElementById(`input-${shape}`).click();
}

function previewSprite(shape, input) {
    if (input.files && input.files[0]) {
        const reader = new FileReader();
        reader.onload = (e) => {
            const container = document.getElementById(`sprite-${shape}`);
            container.innerHTML = `<img src="${e.target.result}" alt="${shape}">`;
            container.parentElement.classList.add('filled');
            
            // 保存到状态
            const img = new Image();
            img.src = e.target.result;
            img.onload = () => {
                state.mouthSprites[shape] = img;
            };
        };
        reader.readAsDataURL(input.files[0]);
    }
}

async function uploadSprites() {
    const shapes = ['closed', 'half', 'open', 'e', 'u'];
    const formData = new FormData();
    formData.append('expression', 'neutral');
    
    let allFilled = true;
    shapes.forEach(shape => {
        const input = document.getElementById(`input-${shape}`);
        if (input.files && input.files[0]) {
            formData.append(shape === 'open' ? 'open_mouth' : (shape === 'e' ? 'e_mouth' : (shape === 'u' ? 'u_mouth' : shape)), input.files[0]);
        } else {
            allFilled = false;
        }
    });
    
    if (!allFilled) {
        alert('请上传所有 5 种口型图片');
        return;
    }
    
    try {
        const resp = await fetch(`/api/task/${state.taskId}/mouth-sprites`, {
            method: 'POST',
            body: formData
        });
        
        if (resp.ok) {
            alert('口型图片上传成功！');
            setStep(4);
            showPlayer();
        } else {
            const err = await resp.json();
            alert(`上传失败: ${err.detail}`);
        }
    } catch (error) {
        alert(`上传失败: ${error.message}`);
    }
}

// ============ 播放器 ============
function showPlayer() {
    document.getElementById('player-section').style.display = 'block';
    
    // 初始化视频
    state.videoElement = document.getElementById('base-video');
    state.videoElement.src = `/api/task/${state.taskId}/video/mouthless`;
    
    // 初始化 Canvas
    state.canvas = document.getElementById('mouth-canvas');
    state.ctx = state.canvas.getContext('2d');
    
    // 设置 Canvas 尺寸
    state.videoElement.addEventListener('loadedmetadata', () => {
        state.canvas.width = state.videoElement.videoWidth;
        state.canvas.height = state.videoElement.videoHeight;
        startRenderLoop();
    });
}

function startRenderLoop() {
    function render() {
        renderMouth();
        requestAnimationFrame(render);
    }
    render();
}

function renderMouth() {
    if (!state.ctx || !state.mouthRegions || !state.videoElement) return;
    
    const ctx = state.ctx;
    ctx.clearRect(0, 0, state.canvas.width, state.canvas.height);
    
    // 获取当前视频帧对应的口部位置
    const fps = 30; // 假设 30fps
    const frameIndex = Math.floor(state.videoElement.currentTime * fps) % state.mouthRegions.length;
    const region = state.mouthRegions[frameIndex];
    
    if (!region) return;
    
    // 获取当前口型精灵
    const sprite = state.mouthSprites[state.currentMouthShape];
    if (!sprite) return;
    
    // 绘制口型
    ctx.save();
    
    // 移动到口部中心
    ctx.translate(region.center[0], region.center[1]);
    
    // 旋转
    ctx.rotate(region.angle * Math.PI / 180);
    
    // 绘制精灵
    const drawWidth = region.size[0];
    const drawHeight = region.size[1];
    ctx.drawImage(
        sprite,
        -drawWidth / 2,
        -drawHeight / 2,
        drawWidth,
        drawHeight
    );
    
    ctx.restore();
}

// ============ 表情和 TTS ============
async function setExpression(expression) {
    try {
        await fetch(`/api/expression/${expression}`, { method: 'POST' });
    } catch (error) {
        console.error('Failed to set expression:', error);
    }
}

async function speak() {
    const text = document.getElementById('tts-text').value.trim();
    if (!text) {
        alert('请输入要说的话');
        return;
    }
    
    const btn = document.getElementById('speak-btn');
    btn.disabled = true;
    btn.textContent = '⏳ 生成中...';
    
    try {
        const resp = await fetch('/api/speak', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ text })
        });
        
        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || 'TTS 生成失败');
        }
        
        const data = await resp.json();
        
        // 播放音频
        const audio = new Audio(`data:audio/mp3;base64,${data.audio_base64}`);
        audio.play();
        
        btn.textContent = '🎤 说话中...';
        
        audio.onended = () => {
            btn.disabled = false;
            btn.textContent = '🎤 说话';
        };
        
    } catch (error) {
        alert(`错误: ${error.message}`);
        btn.disabled = false;
        btn.textContent = '🎤 说话';
    }
}

// ============ UI 辅助函数 ============
function showProcessingPanel() {
    document.getElementById('upload-section').style.display = 'none';
    document.getElementById('processing-panel').classList.add('visible');
}

function updateProgress(percent, message) {
    document.getElementById('progress-fill').style.width = `${percent}%`;
    document.getElementById('progress-text').textContent = message;
}

function setStep(step) {
    state.currentStep = step;
    
    for (let i = 1; i <= 4; i++) {
        const el = document.getElementById(`step-${i}`);
        el.classList.remove('active', 'completed');
        
        if (i < step) {
            el.classList.add('completed');
        } else if (i === step) {
            el.classList.add('active');
        }
    }
}

// 回车键发送 TTS
document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && document.activeElement.id === 'tts-text') {
        speak();
    }
});

// ============ 嘴部区域调整 ============
async function initAdjustmentCanvas() {
    state.adjustmentCanvas = document.getElementById('adjustment-canvas');
    state.adjustmentCtx = state.adjustmentCanvas.getContext('2d');

    // 加载第一帧图片
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = `/api/task/${state.taskId}/first-frame?t=${Date.now()}`;

    img.onload = () => {
        state.firstFrameImage = img;

        // 设置 canvas 尺寸（保持比例，最大宽度 600）
        const maxWidth = 600;
        state.imageScale = Math.min(1, maxWidth / img.width);
        state.adjustmentCanvas.width = img.width * state.imageScale;
        state.adjustmentCanvas.height = img.height * state.imageScale;

        // 从 mouthRegions 获取初始区域
        if (state.mouthRegions && state.mouthRegions.length > 0) {
            const firstRegion = state.mouthRegions[0];
            state.originalRegion = {
                center: [...firstRegion.center],
                size: [...firstRegion.size],
                angle: firstRegion.angle
            };
            state.adjustedRegion = {
                center: [...firstRegion.center],
                size: [...firstRegion.size],
                angle: firstRegion.angle
            };

            // 更新滑块
            updateAdjustmentSliders();
        }

        drawAdjustmentCanvas();
        setupAdjustmentEvents();
    };
}

function updateAdjustmentSliders() {
    const region = state.adjustedRegion;

    document.getElementById('adjust-x').max = state.firstFrameImage.width;
    document.getElementById('adjust-y').max = state.firstFrameImage.height;
    document.getElementById('adjust-width').max = Math.min(500, state.firstFrameImage.width / 2);
    document.getElementById('adjust-height').max = Math.min(500, state.firstFrameImage.height / 2);

    document.getElementById('adjust-x').value = region.center[0];
    document.getElementById('adjust-y').value = region.center[1];
    document.getElementById('adjust-width').value = region.size[0];
    document.getElementById('adjust-height').value = region.size[1];

    document.getElementById('adjust-x-value').textContent = Math.round(region.center[0]);
    document.getElementById('adjust-y-value').textContent = Math.round(region.center[1]);
    document.getElementById('adjust-width-value').textContent = Math.round(region.size[0]);
    document.getElementById('adjust-height-value').textContent = Math.round(region.size[1]);
}

function setupAdjustmentEvents() {
    const canvas = state.adjustmentCanvas;

    // 滑块事件
    ['x', 'y', 'width', 'height'].forEach(prop => {
        const slider = document.getElementById(`adjust-${prop}`);
        slider.addEventListener('input', (e) => {
            const value = parseFloat(e.target.value);
            document.getElementById(`adjust-${prop}-value`).textContent = Math.round(value);

            if (prop === 'x') state.adjustedRegion.center[0] = value;
            else if (prop === 'y') state.adjustedRegion.center[1] = value;
            else if (prop === 'width') state.adjustedRegion.size[0] = value;
            else if (prop === 'height') state.adjustedRegion.size[1] = value;

            drawAdjustmentCanvas();
        });
    });

    // 鼠标拖动
    canvas.addEventListener('mousedown', (e) => {
        const rect = canvas.getBoundingClientRect();
        const x = (e.clientX - rect.left) / state.imageScale;
        const y = (e.clientY - rect.top) / state.imageScale;

        // 检查是否点击在椭圆内
        const cx = state.adjustedRegion.center[0];
        const cy = state.adjustedRegion.center[1];
        const rx = state.adjustedRegion.size[0] / 2;
        const ry = state.adjustedRegion.size[1] / 2;

        const dist = Math.pow((x - cx) / rx, 2) + Math.pow((y - cy) / ry, 2);
        if (dist <= 1.5) {
            state.isDragging = true;
        }
    });

    canvas.addEventListener('mousemove', (e) => {
        if (!state.isDragging) return;

        const rect = canvas.getBoundingClientRect();
        const x = (e.clientX - rect.left) / state.imageScale;
        const y = (e.clientY - rect.top) / state.imageScale;

        state.adjustedRegion.center[0] = Math.max(0, Math.min(state.firstFrameImage.width, x));
        state.adjustedRegion.center[1] = Math.max(0, Math.min(state.firstFrameImage.height, y));

        updateAdjustmentSliders();
        drawAdjustmentCanvas();
    });

    canvas.addEventListener('mouseup', () => {
        state.isDragging = false;
    });

    canvas.addEventListener('mouseleave', () => {
        state.isDragging = false;
    });

    // 滚轮调整大小
    canvas.addEventListener('wheel', (e) => {
        e.preventDefault();
        const delta = e.deltaY > 0 ? -5 : 5;

        if (e.shiftKey) {
            // Shift + 滚轮调整高度
            state.adjustedRegion.size[1] = Math.max(10, state.adjustedRegion.size[1] + delta);
        } else {
            // 滚轮调整宽度
            state.adjustedRegion.size[0] = Math.max(10, state.adjustedRegion.size[0] + delta);
        }

        updateAdjustmentSliders();
        drawAdjustmentCanvas();
    });
}

function drawAdjustmentCanvas() {
    const ctx = state.adjustmentCtx;
    const canvas = state.adjustmentCanvas;

    if (!state.firstFrameImage) return;

    // 清空画布
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // 绘制背景图片
    ctx.drawImage(state.firstFrameImage, 0, 0, canvas.width, canvas.height);

    // 绘制原始区域（虚线，蓝色）
    if (state.originalRegion) {
        ctx.save();
        ctx.scale(state.imageScale, state.imageScale);
        ctx.setLineDash([5, 5]);
        ctx.strokeStyle = 'rgba(59, 130, 246, 0.8)';
        ctx.lineWidth = 2 / state.imageScale;

        const orig = state.originalRegion;
        ctx.beginPath();
        ctx.ellipse(
            orig.center[0], orig.center[1],
            orig.size[0] / 2, orig.size[1] / 2,
            0, 0, Math.PI * 2
        );
        ctx.stroke();
        ctx.restore();
    }

    // 绘制调整后的区域（实线，绿色）
    ctx.save();
    ctx.scale(state.imageScale, state.imageScale);
    ctx.setLineDash([]);
    ctx.strokeStyle = '#10b981';
    ctx.lineWidth = 3 / state.imageScale;

    const adj = state.adjustedRegion;
    ctx.beginPath();
    ctx.ellipse(
        adj.center[0], adj.center[1],
        adj.size[0] / 2, adj.size[1] / 2,
        0, 0, Math.PI * 2
    );
    ctx.stroke();

    // 绘制中心点
    ctx.fillStyle = '#ef4444';
    ctx.beginPath();
    ctx.arc(adj.center[0], adj.center[1], 5 / state.imageScale, 0, Math.PI * 2);
    ctx.fill();

    ctx.restore();

    // 绘制图例
    ctx.font = '12px sans-serif';
    ctx.fillStyle = 'rgba(59, 130, 246, 0.9)';
    ctx.fillText('蓝色虚线: AI 检测', 10, 20);
    ctx.fillStyle = '#10b981';
    ctx.fillText('绿色实线: 当前调整', 10, 36);
}

async function applyAdjustment() {
    if (!state.taskId) return;

    const btn = document.querySelector('#adjustment-section button');
    btn.disabled = true;
    btn.textContent = '⏳ 重新处理中...';

    try {
        const resp = await fetch(`/api/task/${state.taskId}/adjust-region`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                center: state.adjustedRegion.center,
                size: state.adjustedRegion.size,
                angle: state.adjustedRegion.angle
            })
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '调整失败');
        }

        // 轮询进度
        pollProgress();

    } catch (error) {
        alert(`错误: ${error.message}`);
        btn.disabled = false;
        btn.textContent = '✅ 应用调整并重新处理';
    }
}

function resetAdjustment() {
    if (state.originalRegion) {
        state.adjustedRegion = {
            center: [...state.originalRegion.center],
            size: [...state.originalRegion.size],
            angle: state.originalRegion.angle
        };
        updateAdjustmentSliders();
        drawAdjustmentCanvas();
    }
}

// ============ 自动提取口型 ============
async function extractSprites() {
    if (!state.taskId) return;

    const btn = document.getElementById('extract-btn');
    btn.disabled = true;
    btn.textContent = '⏳ 提取中...';

    try {
        const resp = await fetch(`/api/task/${state.taskId}/extract-sprites`, {
            method: 'POST'
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '提取失败');
        }

        const result = await resp.json();
        console.log('Extraction result:', result);

        // 显示提取结果
        showExtractedSprites(result.sprites);

        btn.textContent = '🔍 重新提取';

    } catch (error) {
        alert(`错误: ${error.message}`);
        btn.textContent = '🔍 自动提取口型';
    } finally {
        btn.disabled = false;
    }
}

function showExtractedSprites(sprites) {
    const container = document.getElementById('extracted-sprites-grid');
    const preview = document.getElementById('extracted-preview');

    const shapeLabels = {
        'closed': '闭合',
        'half': '半张',
        'open': '张开',
        'e': 'え音',
        'u': 'う音'
    };

    container.innerHTML = '';

    for (const [shape, info] of Object.entries(sprites)) {
        const div = document.createElement('div');
        div.className = 'extracted-sprite-item';
        div.style.cssText = 'text-align: center; background: var(--surface); padding: 10px; border-radius: 8px; min-width: 80px;';

        div.innerHTML = `
            <img src="/api/task/${state.taskId}/extracted-sprite/${shape}?t=${Date.now()}"
                 style="max-width: 80px; max-height: 60px; border-radius: 4px; background: repeating-conic-gradient(#808080 0% 25%, transparent 0% 50%) 50% / 10px 10px;"
                 alt="${shape}">
            <p style="margin: 5px 0 0 0; font-size: 12px; color: var(--text-secondary);">
                ${shapeLabels[shape] || shape}
            </p>
            <p style="margin: 2px 0 0 0; font-size: 10px; color: var(--text-muted);">
                帧 #${info.frame_idx}
            </p>
        `;

        container.appendChild(div);
    }

    preview.style.display = 'block';
}

async function useExtractedSprites() {
    if (!state.taskId) return;

    try {
        const resp = await fetch(`/api/task/${state.taskId}/use-extracted-sprites`, {
            method: 'POST'
        });

        if (!resp.ok) {
            const err = await resp.json();
            throw new Error(err.detail || '使用失败');
        }

        alert('口型精灵图已应用！');
        setStep(4);
        showPlayer();

    } catch (error) {
        alert(`错误: ${error.message}`);
    }
}
