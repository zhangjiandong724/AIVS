"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import * as THREE from "three";
import {
  ArrowRight,
  Box,
  Camera,
  Download,
  Film,
  Grid3x3,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Sparkles,
  Sun,
  User,
  Video,
} from "lucide-react";

interface Director3DViewProps {
  onSendToVideoStudio: (directorPrompt: string) => void;
  onNotify: (msg: string, tone?: "info" | "ok" | "error") => void;
}

type PresetSceneId = "product_ad" | "rain_street" | "interview_ab";

interface SceneItemMeta {
  id: string;
  name: string;
  kind: "actor" | "prop" | "camera";
  x: number;
  y: number;
  z: number;
  rotY: number;
}

interface ShotSegment {
  id: string;
  label: string;
  cameraName: string;
  startS: number;
  endS: number;
  orbitStart: { theta: number; phi: number; radius: number; targetY: number };
  orbitEnd: { theta: number; phi: number; radius: number; targetY: number };
}

const PRESET_SCENES: Record<
  PresetSceneId,
  {
    title: string;
    subtitle: string;
    defaultTimeHour: number;
    shots: ShotSegment[];
    items: SceneItemMeta[];
  }
> = {
  product_ad: {
    title: "商业产品广告 · 极光咖啡机 360° 棚拍",
    subtitle: "白模展台 + 浓缩萃取主体 + 三机位环绕微距，零算力锁定商业片机位",
    defaultTimeHour: 18.5,
    shots: [
      {
        id: "shot-a",
        label: "镜 01 · 全景建立 (Cam A)",
        cameraName: "Camera A",
        startS: 0,
        endS: 4,
        orbitStart: { theta: 0.75, phi: 1.15, radius: 7.2, targetY: 1.2 },
        orbitEnd: { theta: 0.25, phi: 1.1, radius: 5.8, targetY: 1.2 },
      },
      {
        id: "shot-b",
        label: "镜 02 · 90° 弧线环绕 (Cam B)",
        cameraName: "Camera B",
        startS: 4,
        endS: 8,
        orbitStart: { theta: -0.35, phi: 1.22, radius: 4.5, targetY: 1.35 },
        orbitEnd: { theta: -1.45, phi: 1.18, radius: 4.3, targetY: 1.35 },
      },
      {
        id: "shot-c",
        label: "镜 03 · 贴地仰拍英雄镜 (Cam C)",
        cameraName: "Camera C",
        startS: 8,
        endS: 12,
        orbitStart: { theta: 0.1, phi: 1.42, radius: 3.6, targetY: 1.4 },
        orbitEnd: { theta: 0.5, phi: 1.35, radius: 3.1, targetY: 1.5 },
      },
    ],
    items: [
      { id: "p-pedestal", name: "圆形展台基座", kind: "prop", x: 0, y: 0.35, z: 0, rotY: 0 },
      { id: "p-hero", name: "AURORA X1 主体白模", kind: "prop", x: 0, y: 1.35, z: 0, rotY: 0.25 },
      { id: "p-cup", name: "浓缩玻璃杯", kind: "prop", x: 0.65, y: 0.85, z: 0.55, rotY: 0 },
      { id: "c-a", name: "Camera A (主全景)", kind: "camera", x: 3.2, y: 2.1, z: 3.4, rotY: -0.7 },
      { id: "c-b", name: "Camera B (侧环绕)", kind: "camera", x: -3.0, y: 1.6, z: 2.2, rotY: 0.9 },
    ],
  },
  rain_street: {
    title: "雨夜便利店 · 人物走位多机位",
    subtitle: "建筑体块 + 素体主角走位 + 三机位正反打，适合短剧与剧情 TCV",
    defaultTimeHour: 21.5,
    shots: [
      {
        id: "shot-a",
        label: "镜 01 · 街口全景建立",
        cameraName: "Camera A",
        startS: 0,
        endS: 4,
        orbitStart: { theta: 0.95, phi: 1.12, radius: 9.5, targetY: 1.3 },
        orbitEnd: { theta: 0.65, phi: 1.18, radius: 7.4, targetY: 1.3 },
      },
      {
        id: "shot-b",
        label: "镜 02 · 跟拍主角入画",
        cameraName: "Camera B",
        startS: 4,
        endS: 8,
        orbitStart: { theta: -0.25, phi: 1.25, radius: 5.0, targetY: 1.45 },
        orbitEnd: { theta: -0.85, phi: 1.22, radius: 4.4, targetY: 1.45 },
      },
      {
        id: "shot-c",
        label: "镜 03 · 过肩门头特写",
        cameraName: "Camera C",
        startS: 8,
        endS: 12,
        orbitStart: { theta: -1.5, phi: 1.28, radius: 4.2, targetY: 1.55 },
        orbitEnd: { theta: -1.1, phi: 1.22, radius: 3.6, targetY: 1.55 },
      },
    ],
    items: [
      { id: "a-lead", name: "主角素体 (1.75m)", kind: "actor", x: 0, y: 0, z: 0.8, rotY: 0.3 },
      { id: "p-store", name: "便利店门头体块", kind: "prop", x: -2.4, y: 1.5, z: -2.2, rotY: 0 },
      { id: "p-car", name: "街边车辆白模", kind: "prop", x: 2.8, y: 0.65, z: -0.5, rotY: 0.15 },
      { id: "c-a", name: "Camera A (街景)", kind: "camera", x: 4.2, y: 2.2, z: 4.0, rotY: -0.8 },
    ],
  },
  interview_ab: {
    title: "商业口播 / 访谈 · AB 双机位",
    subtitle: "主持人素体 + 演播桌 + A 主机位/B 侧特写，锁定口播与企业宣传片构图",
    defaultTimeHour: 11.0,
    shots: [
      {
        id: "shot-a",
        label: "镜 01 · A 主机位中景",
        cameraName: "Camera A",
        startS: 0,
        endS: 6,
        orbitStart: { theta: 0.05, phi: 1.26, radius: 5.2, targetY: 1.35 },
        orbitEnd: { theta: 0.05, phi: 1.26, radius: 4.5, targetY: 1.35 },
      },
      {
        id: "shot-b",
        label: "镜 02 · B 侧 35° 近景",
        cameraName: "Camera B",
        startS: 6,
        endS: 12,
        orbitStart: { theta: 0.68, phi: 1.24, radius: 4.0, targetY: 1.4 },
        orbitEnd: { theta: 0.55, phi: 1.22, radius: 3.5, targetY: 1.42 },
      },
    ],
    items: [
      { id: "a-host", name: "主讲人素体", kind: "actor", x: -0.7, y: 0, z: 0, rotY: 0.18 },
      { id: "a-guest", name: "品牌嘉宾素体", kind: "actor", x: 0.9, y: 0, z: 0.15, rotY: -0.35 },
      { id: "p-desk", name: "影棚演播长桌", kind: "prop", x: 0.1, y: 0.45, z: 1.1, rotY: 0 },
      { id: "c-a", name: "Camera A (正面)", kind: "camera", x: 0, y: 1.6, z: 4.4, rotY: 0 },
      { id: "c-b", name: "Camera B (侧近)", kind: "camera", x: 2.8, y: 1.5, z: 3.1, rotY: -0.7 },
    ],
  },
};

function createClayMesh(item: SceneItemMeta, isSelected: boolean): THREE.Group {
  const group = new THREE.Group();
  group.name = item.id;
  group.position.set(item.x, item.y, item.z);
  group.rotation.y = item.rotY;

  const baseColor = isSelected ? 0xf2c94c : item.kind === "camera" ? 0x60a5fa : 0xd4d7e0;
  const mat = new THREE.MeshStandardMaterial({
    color: baseColor,
    roughness: 0.62,
    metalness: item.kind === "prop" ? 0.18 : 0.08,
  });

  if (item.kind === "actor") {
    // 素体角色：双腿 + 躯干 + 头部 + 朝向指示锥
    const body = new THREE.Mesh(new THREE.CapsuleGeometry(0.24, 0.72, 6, 14), mat);
    body.position.y = 1.02;
    body.castShadow = true;
    const head = new THREE.Mesh(new THREE.SphereGeometry(0.18, 16, 16), mat);
    head.position.y = 1.72;
    head.castShadow = true;
    const legs = new THREE.Mesh(new THREE.CylinderGeometry(0.18, 0.22, 0.62, 12), mat);
    legs.position.y = 0.31;
    legs.castShadow = true;
    const nose = new THREE.Mesh(
      new THREE.ConeGeometry(0.06, 0.18, 8),
      new THREE.MeshStandardMaterial({ color: 0xf2c94c, roughness: 0.4 })
    );
    nose.rotation.x = Math.PI / 2;
    nose.position.set(0, 1.72, 0.24);
    group.add(legs, body, head, nose);
  } else if (item.kind === "camera") {
    const camBody = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.32, 0.52), mat);
    const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.16, 0.28, 14), mat);
    lens.rotation.x = Math.PI / 2;
    lens.position.z = -0.35;
    const frustum = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.ConeGeometry(0.55, 1.2, 4)),
      new THREE.LineBasicMaterial({ color: isSelected ? 0xf2c94c : 0x60a5fa, transparent: true, opacity: 0.65 })
    );
    frustum.rotation.x = -Math.PI / 2;
    frustum.position.z = -1.0;
    group.add(camBody, lens, frustum);
  } else if (item.id === "p-pedestal") {
    const cyl = new THREE.Mesh(
      new THREE.CylinderGeometry(1.45, 1.55, 0.7, 32),
      new THREE.MeshStandardMaterial({ color: isSelected ? 0xf2c94c : 0x2a2e38, roughness: 0.45, metalness: 0.35 })
    );
    cyl.receiveShadow = true;
    cyl.castShadow = true;
    group.add(cyl);
  } else if (item.id === "p-hero") {
    const main = new THREE.Mesh(new THREE.BoxGeometry(0.95, 1.25, 0.85), mat);
    main.castShadow = true;
    const topCap = new THREE.Mesh(
      new THREE.BoxGeometry(1.02, 0.16, 0.92),
      new THREE.MeshStandardMaterial({ color: 0xf2c94c, roughness: 0.3, metalness: 0.55 })
    );
    topCap.position.y = 0.68;
    const spout = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.11, 0.32, 14), mat);
    spout.position.set(0, 0.22, 0.52);
    group.add(main, topCap, spout);
  } else if (item.id === "p-store") {
    const bldg = new THREE.Mesh(new THREE.BoxGeometry(3.4, 3.0, 2.2), mat);
    bldg.castShadow = true;
    const sign = new THREE.Mesh(
      new THREE.BoxGeometry(2.6, 0.42, 0.12),
      new THREE.MeshStandardMaterial({ color: 0xf2c94c, emissive: 0x6b5210, roughness: 0.3 })
    );
    sign.position.set(0, 1.05, 1.15);
    group.add(bldg, sign);
  } else if (item.id === "p-desk") {
    const top = new THREE.Mesh(new THREE.BoxGeometry(2.8, 0.14, 0.95), mat);
    top.position.y = 0.4;
    const base = new THREE.Mesh(new THREE.BoxGeometry(2.4, 0.78, 0.72), mat);
    base.position.y = 0;
    group.add(top, base);
  } else {
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.75, 0.75), mat);
    box.castShadow = true;
    group.add(box);
  }

  return group;
}

export function Director3DView({ onSendToVideoStudio, onNotify }: Director3DViewProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const sunLightRef = useRef<THREE.DirectionalLight | null>(null);
  const hemiLightRef = useRef<THREE.HemisphereLight | null>(null);
  const dynamicGroupRef = useRef<THREE.Group | null>(null);

  const [presetId, setPresetId] = useState<PresetSceneId>("product_ad");
  const [viewMode, setViewMode] = useState<"staging" | "preview">("staging");
  const [aspectFrame, setAspectFrame] = useState<"16:9" | "9:16">("16:9");
  const [showThirds, setShowThirds] = useState(true);
  const [worldHour, setWorldHour] = useState<number>(PRESET_SCENES.product_ad.defaultTimeHour);
  const [items, setItems] = useState<SceneItemMeta[]>(PRESET_SCENES.product_ad.items);
  const [selectedId, setSelectedId] = useState<string>(PRESET_SCENES.product_ad.items[1].id);
  const [assistantOpen, setAssistantOpen] = useState(true);

  // 时间轴播放状态（0-12s）
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [recording, setRecording] = useState(false);
  const [webglReady, setWebglReady] = useState(true);

  // 轨道相机状态（Ref 避免每帧触发 React 重渲染）
  const orbitRef = useRef({ theta: 0.65, phi: 1.15, radius: 6.8, targetY: 1.25 });
  const dragRef = useRef<{ active: boolean; x: number; y: number }>({ active: false, x: 0, y: 0 });
  const playingRef = useRef(false);
  const timeRef = useRef(0);
  const presetRef = useRef<PresetSceneId>("product_ad");

  useEffect(() => {
    playingRef.current = playing;
  }, [playing]);

  useEffect(() => {
    presetRef.current = presetId;
  }, [presetId]);

  const applyOrbitToCamera = useCallback(() => {
    const cam = cameraRef.current;
    if (!cam) return;
    const { theta, phi, radius, targetY } = orbitRef.current;
    const safePhi = Math.max(0.25, Math.min(Math.PI / 2 - 0.04, phi));
    cam.position.set(
      radius * Math.sin(safePhi) * Math.sin(theta),
      targetY + radius * Math.cos(safePhi),
      radius * Math.sin(safePhi) * Math.cos(theta)
    );
    cam.lookAt(0, targetY, 0);
  }, []);

  // 初始化 Three.js WebGL 场景
  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        preserveDrawingBuffer: true,
      });
    } catch {
      setWebglReady(false);
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(container.clientWidth || 960, container.clientHeight || 560);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    container.innerHTML = "";
    container.appendChild(renderer.domElement);
    rendererRef.current = renderer;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0b0c10);
    scene.fog = new THREE.Fog(0x0b0c10, 12, 32);
    sceneRef.current = scene;

    const camera = new THREE.PerspectiveCamera(
      42,
      (container.clientWidth || 960) / (container.clientHeight || 560),
      0.1,
      100
    );
    cameraRef.current = camera;
    applyOrbitToCamera();

    // 影棚地面 + 透视网格
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(40, 40),
      new THREE.MeshStandardMaterial({ color: 0x11131a, roughness: 0.85, metalness: 0.1 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.receiveShadow = true;
    scene.add(ground);

    const grid = new THREE.GridHelper(24, 24, 0x3a3422, 0x1e212b);
    grid.position.y = 0.005;
    scene.add(grid);

    // 24h 可调主光 + 半球环境光 + 暖金轮廓辅光
    const hemi = new THREE.HemisphereLight(0xdbe4ff, 0x181922, 0.85);
    scene.add(hemi);
    hemiLightRef.current = hemi;

    const sun = new THREE.DirectionalLight(0xfff1d6, 2.1);
    sun.position.set(5, 8, 5);
    sun.castShadow = true;
    sun.shadow.mapSize.width = 1024;
    sun.shadow.mapSize.height = 1024;
    scene.add(sun);
    sunLightRef.current = sun;

    const rim = new THREE.DirectionalLight(0xf2c94c, 0.9);
    rim.position.set(-6, 3.5, -5);
    scene.add(rim);

    const dynGroup = new THREE.Group();
    scene.add(dynGroup);
    dynamicGroupRef.current = dynGroup;

    // 响应容器尺寸
    const onResize = () => {
      if (!container || !rendererRef.current || !cameraRef.current) return;
      const w = container.clientWidth || 960;
      const h = container.clientHeight || 560;
      cameraRef.current.aspect = w / h;
      cameraRef.current.updateProjectionMatrix();
      rendererRef.current.setSize(w, h);
    };
    const ro = new ResizeObserver(onResize);
    ro.observe(container);

    // 60fps 渲染与时间轴镜头插值
    let rafId = 0;
    let lastTs = performance.now();
    const tick = (now: number) => {
      rafId = requestAnimationFrame(tick);
      const dt = Math.min(0.1, (now - lastTs) / 1000);
      lastTs = now;

      if (playingRef.current) {
        const nextT = (timeRef.current + dt) % 12;
        timeRef.current = nextT;
        setCurrentTime(Number(nextT.toFixed(1)));
        const shots = PRESET_SCENES[presetRef.current].shots;
        const seg = shots.find((s) => nextT >= s.startS && nextT < s.endS) || shots[0];
        const ratio = Math.max(0, Math.min(1, (nextT - seg.startS) / Math.max(0.1, seg.endS - seg.startS)));
        orbitRef.current = {
          theta: seg.orbitStart.theta + (seg.orbitEnd.theta - seg.orbitStart.theta) * ratio,
          phi: seg.orbitStart.phi + (seg.orbitEnd.phi - seg.orbitStart.phi) * ratio,
          radius: seg.orbitStart.radius + (seg.orbitEnd.radius - seg.orbitStart.radius) * ratio,
          targetY: seg.orbitStart.targetY + (seg.orbitEnd.targetY - seg.orbitStart.targetY) * ratio,
        };
        applyOrbitToCamera();
      }

      renderer.render(scene, camera);
    };
    rafId = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
      renderer.dispose();
    };
  }, [applyOrbitToCamera]);

  // 同步场景物体到 Three.js
  useEffect(() => {
    const grp = dynamicGroupRef.current;
    if (!grp) return;
    while (grp.children.length > 0) {
      grp.remove(grp.children[0]);
    }
    for (const item of items) {
      grp.add(createClayMesh(item, item.id === selectedId));
    }
  }, [items, selectedId]);

  // 同步 0–24h 世界光照太阳角度与色温
  useEffect(() => {
    const sun = sunLightRef.current;
    const hemi = hemiLightRef.current;
    const scene = sceneRef.current;
    if (!sun || !hemi || !scene) return;

    const angle = ((worldHour - 6) / 12) * Math.PI;
    const elev = Math.max(0.15, Math.sin(angle));
    const isNight = worldHour < 5.5 || worldHour > 19.5;
    sun.position.set(Math.cos(angle) * 9, isNight ? 5 : elev * 10 + 1.5, 5.5);

    if (isNight) {
      sun.color.setHex(0x88b4ff);
      sun.intensity = 1.15;
      hemi.intensity = 0.45;
      scene.background = new THREE.Color(0x07080d);
    } else if (worldHour < 8.5 || worldHour > 16.5) {
      // 清晨 / 黄昏暖金商业光
      sun.color.setHex(0xf7c56a);
      sun.intensity = 2.3;
      hemi.intensity = 0.72;
      scene.background = new THREE.Color(0x0d0c10);
    } else {
      // 正午棚拍冷白光
      sun.color.setHex(0xfffaf0);
      sun.intensity = 2.5;
      hemi.intensity = 0.95;
      scene.background = new THREE.Color(0x111319);
    }
  }, [worldHour]);

  const switchPreset = (id: PresetSceneId) => {
    const preset = PRESET_SCENES[id];
    setPresetId(id);
    setPlaying(false);
    timeRef.current = 0;
    setCurrentTime(0);
    setWorldHour(preset.defaultTimeHour);
    setItems(preset.items);
    setSelectedId(preset.items[0].id);
    orbitRef.current = { ...preset.shots[0].orbitStart };
    applyOrbitToCamera();
    onNotify(`已载入 3D 预演样板：${preset.title}`, "ok");
  };

  const addSceneObject = (kind: "actor" | "prop" | "camera") => {
    const idx = items.length + 1;
    const offset = ((idx % 4) - 1.5) * 1.1;
    const newItem: SceneItemMeta = {
      id: `${kind}-${Date.now().toString(36)}`,
      name: kind === "actor" ? `新增素体 ${idx}` : kind === "camera" ? `Camera ${idx}` : `几何道具 ${idx}`,
      kind,
      x: Number(offset.toFixed(1)),
      y: kind === "actor" ? 0 : kind === "camera" ? 1.8 : 0.45,
      z: Number((kind === "camera" ? 3.5 : 0.6).toFixed(1)),
      rotY: 0,
    };
    setItems((prev) => [...prev, newItem]);
    setSelectedId(newItem.id);
    onNotify(`已在 3D 白模棚中添加：${newItem.name}`, "info");
  };

  const updateSelectedTransform = (field: "x" | "y" | "z" | "rotY", delta: number) => {
    setItems((prev) =>
      prev.map((it) =>
        it.id === selectedId ? { ...it, [field]: Number((it[field] + delta).toFixed(2)) } : it
      )
    );
  };

  const handleCapturePng = () => {
    const canvas = rendererRef.current?.domElement;
    if (!canvas) return;
    const url = canvas.toDataURL("image/png");
    const a = document.createElement("a");
    a.href = url;
    a.download = `aivs-3d-director-${presetId}.png`;
    a.click();
    onNotify("已零算力导出当前 3D 白模机位截图（PNG）", "ok");
  };

  const handleExportJson = () => {
    const payload = {
      engine: "AIVS 2.0 3D Director",
      presetId,
      worldHour,
      aspectFrame,
      items,
      shots: PRESET_SCENES[presetId].shots,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `aivs-director-${presetId}.json`;
    a.click();
    URL.revokeObjectURL(url);
    onNotify("已导出 3D 白模场景工程文件（JSON）", "ok");
  };

  const handleRecordPrevisVideo = () => {
    const canvas = rendererRef.current?.domElement;
    if (!canvas || typeof MediaRecorder === "undefined" || !canvas.captureStream) {
      onNotify("当前浏览器环境不支持 Canvas 录屏流，已改为导出当前机位截图", "info");
      handleCapturePng();
      return;
    }
    setRecording(true);
    setViewMode("preview");
    timeRef.current = 0;
    setCurrentTime(0);
    setPlaying(true);

    try {
      const stream = canvas.captureStream(30);
      const chunks: BlobPart[] = [];
      const recorder = new MediaRecorder(stream, { mimeType: "video/webm" });
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunks.push(ev.data);
      };
      recorder.onstop = () => {
        setRecording(false);
        setPlaying(false);
        const blob = new Blob(chunks, { type: "video/webm" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `aivs-3d-previs-${presetId}-zero-cost.webm`;
        a.click();
        URL.revokeObjectURL(url);
        onNotify("浏览器本地零算力 3D 白模预演视频导出完成（¥0.00）！", "ok");
      };
      recorder.start();
      setTimeout(() => {
        if (recorder.state !== "inactive") recorder.stop();
      }, 4200);
    } catch {
      setRecording(false);
      setPlaying(false);
      onNotify("录制初始化受限，已自动回退为高清截图导出", "info");
      handleCapturePng();
    }
  };

  const selectedItem = items.find((i) => i.id === selectedId) || null;
  const activeShots = PRESET_SCENES[presetId].shots;

  return (
    <div className="relative flex h-[calc(100vh-80px)] min-h-[620px] w-full flex-col overflow-hidden bg-[#07080b]">
      {/* 全屏 WebGL 3D 视口 */}
      <div
        ref={mountRef}
        onPointerDown={(e) => {
          setPlaying(false);
          dragRef.current = { active: true, x: e.clientX, y: e.clientY };
        }}
        onPointerMove={(e) => {
          if (!dragRef.current.active) return;
          const dx = e.clientX - dragRef.current.x;
          const dy = e.clientY - dragRef.current.y;
          dragRef.current = { active: true, x: e.clientX, y: e.clientY };
          orbitRef.current.theta -= dx * 0.008;
          orbitRef.current.phi = Math.max(0.25, Math.min(1.5, orbitRef.current.phi - dy * 0.006));
          applyOrbitToCamera();
        }}
        onPointerUp={() => {
          dragRef.current.active = false;
        }}
        onPointerLeave={() => {
          dragRef.current.active = false;
        }}
        onWheel={(e) => {
          orbitRef.current.radius = Math.max(2.4, Math.min(16, orbitRef.current.radius + e.deltaY * 0.004));
          applyOrbitToCamera();
        }}
        className="relative flex-1 cursor-grab active:cursor-grabbing"
      >
        {!webglReady && (
          <div className="grid h-full place-items-center text-[14px] text-[var(--text-muted)]">
            当前视口未启用 WebGL 渲染上下文
          </div>
        )}
      </div>

      {/* 成片预演安全框与九宫格三分线覆盖层 */}
      {viewMode === "preview" && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
          <div
            className={`relative border-2 border-[var(--accent)]/80 shadow-[0_0_0_9999px_rgba(0,0,0,0.48)] ${
              aspectFrame === "16:9" ? "aspect-[16/9] w-[72%] max-w-[820px]" : "aspect-[9/16] h-[68%]"
            }`}
          >
            {showThirds && (
              <>
                <div className="absolute inset-y-0 left-1/3 w-px bg-white/20" />
                <div className="absolute inset-y-0 left-2/3 w-px bg-white/20" />
                <div className="absolute inset-x-0 top-1/3 h-px bg-white/20" />
                <div className="absolute inset-x-0 top-2/3 h-px bg-white/20" />
              </>
            )}
            <span className="absolute left-3 top-2.5 rounded bg-black/75 px-2 py-0.5 font-mono text-[11px] text-[var(--accent-bright)]">
              SAFE FRAME · {aspectFrame} · ZERO-COST PRE-VIS
            </span>
          </div>
        </div>
      )}

      {/* 顶部悬浮控制浮窗 */}
      <div className="pointer-events-none absolute inset-x-4 top-3 z-20 flex flex-wrap items-center justify-between gap-2">
        {/* 左：场景模板选择 */}
        <div className="floating-dock pointer-events-auto flex items-center gap-2 rounded-xl px-3 py-1.5">
          <Box className="h-4 w-4 text-[var(--accent)]" />
          <select
            aria-label="选择 3D 白模预演模板"
            value={presetId}
            onChange={(e) => switchPreset(e.target.value as PresetSceneId)}
            className="border-none bg-transparent py-0.5 text-[12.5px] font-semibold focus:border-none"
          >
            {Object.entries(PRESET_SCENES).map(([id, p]) => (
              <option key={id} value={id} className="bg-[#121318]">
                {p.title}
              </option>
            ))}
          </select>
        </div>

        {/* 中：场景调度 / 成片预演切换 */}
        <div className="floating-dock pointer-events-auto inline-flex items-center gap-1 rounded-full p-1">
          <button
            type="button"
            onClick={() => setViewMode("staging")}
            className={`rounded-full px-3.5 py-1 text-[12px] font-semibold transition-colors ${
              viewMode === "staging"
                ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            }`}
          >
            场景调度
          </button>
          <button
            type="button"
            onClick={() => setViewMode("preview")}
            className={`rounded-full px-3.5 py-1 text-[12px] font-semibold transition-colors ${
              viewMode === "preview"
                ? "bg-[var(--accent)] text-[var(--accent-ink)]"
                : "text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            }`}
          >
            成片预演
          </button>
          {viewMode === "preview" && (
            <>
              <button
                type="button"
                onClick={() => setAspectFrame((a) => (a === "16:9" ? "9:16" : "16:9"))}
                className="rounded-full border border-white/15 px-2.5 py-1 font-mono text-[11px] text-[var(--text-primary)]"
              >
                {aspectFrame}
              </button>
              <button
                type="button"
                onClick={() => setShowThirds((v) => !v)}
                title="九宫格三分线"
                className={`rounded-full p-1.5 ${showThirds ? "text-[var(--accent)]" : "text-[var(--text-muted)]"}`}
              >
                <Grid3x3 className="h-3.5 w-3.5" />
              </button>
            </>
          )}
        </div>

        {/* 右：零算力导出与直发视频工坊 */}
        <div className="floating-dock pointer-events-auto flex items-center gap-1.5 rounded-xl p-1">
          <button
            type="button"
            disabled={recording}
            onClick={handleRecordPrevisVideo}
            className="inline-flex items-center gap-1 rounded-lg bg-[var(--accent)] px-3 py-1.5 text-[12px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
          >
            <Video className="h-3.5 w-3.5" />
            {recording ? "录制白模中..." : "导出预演片 (¥0)"}
          </button>
          <button
            type="button"
            onClick={handleCapturePng}
            title="当前帧 PNG 截图"
            className="rounded-lg border border-white/10 px-2.5 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            截图
          </button>
          <button
            type="button"
            onClick={handleExportJson}
            title="导出 JSON 工程文件"
            className="inline-flex items-center gap-1 rounded-lg border border-white/10 px-2.5 py-1.5 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
          >
            <Download className="h-3.5 w-3.5" />
            JSON
          </button>
          <button
            type="button"
            onClick={() => setAssistantOpen((v) => !v)}
            className={`rounded-lg border px-2.5 py-1.5 text-[12px] ${
              assistantOpen
                ? "border-[var(--accent-border)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                : "border-white/10 text-[var(--text-secondary)]"
            }`}
          >
            导演助手
          </button>
        </div>
      </div>

      {/* 左侧悬浮面板：对象增删 + 24h 世界光照 */}
      <div className="floating-dock absolute left-4 top-[68px] z-20 hidden w-[256px] space-y-4 rounded-2xl p-3.5 lg:block">
        <div>
          <div className="mb-2 flex items-center justify-between text-[11.5px] font-semibold text-[var(--text-secondary)]">
            <span>添加白模元素</span>
            <span className="font-mono text-[10px] text-[var(--text-muted)]">拖拽视口可旋转</span>
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            <button
              type="button"
              onClick={() => addSceneObject("actor")}
              className="flex flex-col items-center gap-1 rounded-xl border border-white/10 bg-black/30 py-2 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
            >
              <User className="h-3.5 w-3.5" />
              素体人物
            </button>
            <button
              type="button"
              onClick={() => addSceneObject("prop")}
              className="flex flex-col items-center gap-1 rounded-xl border border-white/10 bg-black/30 py-2 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
            >
              <Plus className="h-3.5 w-3.5" />
              道具展台
            </button>
            <button
              type="button"
              onClick={() => addSceneObject("camera")}
              className="flex flex-col items-center gap-1 rounded-xl border border-white/10 bg-black/30 py-2 text-[11px] text-[var(--text-secondary)] hover:border-[var(--accent-border)] hover:text-[var(--accent-bright)]"
            >
              <Camera className="h-3.5 w-3.5" />
              虚拟机位
            </button>
          </div>
        </div>

        {/* 场景对象列表 */}
        <div>
          <div className="mb-1.5 text-[11.5px] font-semibold text-[var(--text-secondary)]">
            场景对象（{items.length}）
          </div>
          <div className="max-h-[140px] space-y-1 overflow-y-auto pr-1">
            {items.map((it) => (
              <button
                key={it.id}
                type="button"
                onClick={() => setSelectedId(it.id)}
                className={`flex w-full items-center justify-between rounded-lg px-2.5 py-1.5 text-left text-[12px] transition-colors ${
                  it.id === selectedId
                    ? "bg-[var(--accent-surface)] font-medium text-[var(--accent-bright)]"
                    : "text-[var(--text-secondary)] hover:bg-white/[0.05]"
                }`}
              >
                <span className="truncate">{it.name}</span>
                <span className="font-mono text-[10px] opacity-70">{it.kind}</span>
              </button>
            ))}
          </div>

          {selectedItem && (
            <div className="mt-2 grid grid-cols-4 gap-1 rounded-xl border border-white/10 bg-black/35 p-2 text-[11px]">
              <button
                type="button"
                onClick={() => updateSelectedTransform("x", -0.4)}
                className="rounded bg-white/[0.06] py-1 hover:bg-white/15"
              >
                X-
              </button>
              <button
                type="button"
                onClick={() => updateSelectedTransform("x", 0.4)}
                className="rounded bg-white/[0.06] py-1 hover:bg-white/15"
              >
                X+
              </button>
              <button
                type="button"
                onClick={() => updateSelectedTransform("z", -0.4)}
                className="rounded bg-white/[0.06] py-1 hover:bg-white/15"
              >
                Z-
              </button>
              <button
                type="button"
                onClick={() => updateSelectedTransform("rotY", 0.4)}
                className="rounded bg-[var(--accent-surface)] py-1 text-[var(--accent-bright)]"
              >
                旋转
              </button>
            </div>
          )}
        </div>

        {/* 0–24h 世界光照滑块 */}
        <div className="border-t border-white/10 pt-3">
          <div className="flex items-center justify-between text-[11.5px]">
            <span className="inline-flex items-center gap-1 font-semibold text-[var(--text-secondary)]">
              <Sun className="h-3.5 w-3.5 text-[var(--accent)]" />
              世界时间光照
            </span>
            <span className="tabular font-mono text-[var(--accent-bright)]">
              {String(Math.floor(worldHour)).padStart(2, "0")}:
              {worldHour % 1 >= 0.5 ? "30" : "00"}
            </span>
          </div>
          <input
            type="range"
            min={0}
            max={23.5}
            step={0.5}
            value={worldHour}
            onChange={(e) => setWorldHour(Number(e.target.value))}
            className="mt-2 w-full accent-[#f2c94c]"
          />
          <div className="mt-1.5 grid grid-cols-4 gap-1 text-[10.5px]">
            {[
              { label: "清晨", h: 6.5 },
              { label: "正午", h: 12 },
              { label: "黄昏", h: 18 },
              { label: "夜晚", h: 21.5 },
            ].map((t) => (
              <button
                key={t.label}
                type="button"
                onClick={() => setWorldHour(t.h)}
                className="rounded bg-white/[0.06] py-1 text-[var(--text-secondary)] hover:bg-[var(--accent-surface)] hover:text-[var(--accent-bright)]"
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 右侧可折叠导演助手浮窗 */}
      {assistantOpen && (
        <div className="floating-dock absolute right-4 top-[68px] z-20 hidden w-[290px] space-y-3 rounded-2xl p-4 xl:block">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-[var(--accent)]" />
            <div>
              <div className="text-[13.5px] font-semibold text-[var(--text-primary)]">
                3D 导演助手（零算力调度）
              </div>
              <div className="text-[11px] text-[var(--text-muted)]">
                提案不越权 · 先锁机位再送付费视频生成
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <button
              type="button"
              onClick={() => {
                setWorldHour(18);
                setViewMode("preview");
                setAspectFrame("16:9");
                orbitRef.current = { theta: 0.45, phi: 1.24, radius: 4.2, targetY: 1.35 };
                applyOrbitToCamera();
                onNotify("已应用：黄昏 18:00 暖金轮廓光 + 16:9 英雄仰拍构图", "ok");
              }}
              className="w-full rounded-xl border border-white/10 bg-black/35 p-2.5 text-left transition-colors hover:border-[var(--accent-border)]"
            >
              <div className="text-[12.5px] font-medium text-[var(--text-primary)]">
                一键商业暖金逆光 + 英雄仰拍
              </div>
              <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                切黄昏 18:00 主光、拉近机位并开启 16:9 三分线安全框
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                setViewMode("preview");
                setAspectFrame("9:16");
                orbitRef.current = { theta: -0.3, phi: 1.18, radius: 4.6, targetY: 1.3 };
                applyOrbitToCamera();
                onNotify("已切换抖音/小红书 9:16 竖屏预演安全框", "ok");
              }}
              className="w-full rounded-xl border border-white/10 bg-black/35 p-2.5 text-left transition-colors hover:border-[var(--accent-border)]"
            >
              <div className="text-[12.5px] font-medium text-[var(--text-primary)]">
                切抖音 9:16 竖屏带货安全构图
              </div>
              <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                避开底部字幕与右侧点赞区，锁死产品黄金中轴线
              </div>
            </button>

            <button
              type="button"
              onClick={() => {
                timeRef.current = 0;
                setCurrentTime(0);
                setViewMode("preview");
                setPlaying(true);
              }}
              className="w-full rounded-xl border border-white/10 bg-black/35 p-2.5 text-left transition-colors hover:border-[var(--accent-border)]"
            >
              <div className="text-[12.5px] font-medium text-[var(--text-primary)]">
                全片 12s 三机位自动切镜预演
              </div>
              <div className="mt-0.5 text-[11px] text-[var(--text-muted)]">
                按下方镜头时间轴依次串联 Camera A → B → C
              </div>
            </button>
          </div>

          <button
            type="button"
            onClick={() =>
              onSendToVideoStudio(
                `严格参考 3D 导演台白模预演（${PRESET_SCENES[presetId].title} · ${aspectFrame} · 光照 ${worldHour}:00 · ${activeShots.length} 机位镜头序列），仅保留机位构图、焦段变化与主体站位，渲染为商业级实景成片。`
              )
            }
            className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-[var(--accent)] py-2 text-[12.5px] font-semibold text-[var(--accent-ink)] hover:bg-[var(--accent-bright)]"
          >
            <Film className="h-3.5 w-3.5" />
            带白模锁镜指令发往视频工坊
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* 底部多机位镜头时间轴 */}
      <div className="z-20 border-t border-[var(--border-subtle)] bg-[#0b0c10]/95 px-4 py-2.5 backdrop-blur-md">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPlaying((p) => !p)}
              className="grid h-7 w-7 place-items-center rounded-full bg-[var(--accent)] text-[var(--accent-ink)]"
            >
              {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5 fill-current" />}
            </button>
            <button
              type="button"
              onClick={() => {
                setPlaying(false);
                timeRef.current = 0;
                setCurrentTime(0);
                orbitRef.current = { ...activeShots[0].orbitStart };
                applyOrbitToCamera();
              }}
              title="归位 00:00"
              className="grid h-7 w-7 place-items-center rounded-full border border-white/10 text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              <RotateCcw className="h-3.5 w-3.5" />
            </button>
            <span className="tabular font-mono text-[12px] text-[var(--text-primary)]">
              {currentTime.toFixed(1)}s / 12.0s
            </span>
          </div>
          <span className="text-[11.5px] text-[var(--text-muted)]">
            点击任一镜头段即刻跳转机位 · 鼠标左键环绕 / 滚轮推拉
          </span>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {activeShots.map((sh) => {
            const active = currentTime >= sh.startS && currentTime < sh.endS;
            return (
              <button
                key={sh.id}
                type="button"
                onClick={() => {
                  setPlaying(false);
                  timeRef.current = sh.startS;
                  setCurrentTime(sh.startS);
                  orbitRef.current = { ...sh.orbitStart };
                  applyOrbitToCamera();
                }}
                className={`flex items-center justify-between rounded-lg border px-3 py-1.5 text-[12px] transition-colors ${
                  active
                    ? "border-[var(--accent)] bg-[var(--accent-surface)] text-[var(--accent-bright)]"
                    : "border-white/10 bg-[#12141b] text-[var(--text-secondary)] hover:border-white/25"
                }`}
              >
                <span className="truncate font-medium">{sh.label}</span>
                <span className="tabular font-mono text-[11px] opacity-75">
                  {sh.startS}s–{sh.endS}s
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
