from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx

from app.core.config import Settings
from app.core.vram_arbiter import VRAMLeaseManager

ComfyVideoMode = Literal["comfyui_i2v", "comfyui_t2v", "director3d_ref"]


def unload_local_ollama_vram(ollama_base_url: str = "http://127.0.0.1:11434") -> list[str]:
    """
    RTX 4080 16GB 单卡显存互斥辅助：调用本机 ComfyUI 生图/生视频前，
    自动向本机 Ollama 发送 keep_alive=0 卸载常驻模型，瞬间腾出 12~14GB 显存防止 OOM 或掉速。
    """
    unloaded: list[str] = []
    base = ollama_base_url.rstrip("/")
    try:
        with httpx.Client(timeout=4.0) as client:
            r = client.get(f"{base}/api/ps")
            if r.status_code != 200:
                return unloaded
            models = r.json().get("models") or []
            for m in models:
                name = str(m.get("name") or "").strip()
                if not name:
                    continue
                try:
                    client.post(f"{base}/api/generate", json={"model": name, "keep_alive": 0}, timeout=8.0)
                    unloaded.append(name)
                except Exception:
                    continue
    except Exception:
        pass
    if unloaded:
        time.sleep(1.0)
    return unloaded


def snap_h3_frame_count(raw_frames: int) -> int:
    """MiniMax H3 帧数必须对齐 17k + 5 网格（如 56 / 73 / 90 / 107 / 124），否则模型内部报错或截断。"""
    n = max(39, min(141, int(raw_frames)))
    rem = (n - 5) % 17
    if rem == 0:
        return n
    return n + (17 - rem)


def compile_qwen_image_21_workflow_graph(
    *,
    prompt: str,
    negative_prompt: str = (
        "bright yellow Qing dynasty robe, Manchu braid, anime, 3d cartoon, plastic armor, "
        "modern clothing, watermark, text, distorted fingers, extra limbs, blurry, lowres"
    ),
    reference_image_filename: str | None = None,
    width: int = 768,
    height: int = 1344,
    steps: int = 24,
    seed: int = 20260401,
    filename_prefix: str = "aivs4_qwen21",
) -> dict[str, Any]:
    """
    编译本机已验证的 Qwen-Image 2.1（千问 2.1）ComfyUI API 工作流：
    - cfg 严格锁定 1.0（千问 2.1 为低 CFG 模型，过高会出噪点）；
    - 支持无参考图纯文生图（创建角色主定妆图）与带参考图保脸一致性生图（FxAiQwenImage21Edit）。
    """
    w32 = max(512, min(1536, (int(width) // 32) * 32))
    h32 = max(512, min(1536, (int(height) // 32) * 32))

    graph: dict[str, Any] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": "qwen_image_2.1_int8_convrot.safetensors",
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": "qwen3vl_8b_int8_convrot.safetensors",
                "type": "qwen_image",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {
                "vae_name": "qwen_image_2.1_vae_bf16.safetensors",
            },
        },
        "4": {
            "class_type": "FxAiString",
            "inputs": {"value": prompt.strip()},
        },
        "5": {
            "class_type": "FxAiString",
            "inputs": {"value": negative_prompt.strip()},
        },
        "6": {
            "class_type": "FxAiQwenImage21Edit",
            "inputs": {
                "clip": ["2", 0],
                "vae": ["3", 0],
                "正向提示词": ["4", 0],
                "负向提示词": ["5", 0],
                "宽度": w32,
                "高度": h32,
            },
        },
        "7": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["1", 0],
                "positive": ["6", 0],
                "negative": ["6", 1],
                "latent_image": ["6", 2],
                "seed": int(seed),
                "steps": max(16, min(36, int(steps))),
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
            },
        },
        "8": {
            "class_type": "VAEDecode",
            "inputs": {"samples": ["7", 0], "vae": ["3", 0]},
        },
        "9": {
            "class_type": "SaveImage",
            "inputs": {"images": ["8", 0], "filename_prefix": filename_prefix},
        },
    }
    if reference_image_filename:
        graph["10"] = {
            "class_type": "LoadImage",
            "inputs": {"image": reference_image_filename},
        }
        graph["6"]["inputs"]["图片列表"] = ["10", 0]
    return graph


def compile_minimax_h3_video_workflow_graph(
    *,
    mode: ComfyVideoMode,
    prompt: str,
    first_frame_filename: str | None = None,
    last_frame_filename: str | None = None,
    width: int = 480,
    height: int = 832,
    num_frames: int = 73,
    steps: int = 8,
    seed: int = 20260401,
    lora_name: str = "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    filename_prefix: str = "video/aivs4_h3",
) -> dict[str, Any]:
    """
    编译本机已实测验证的 MiniMax H3（海螺 3.0 音画同出电影模型）扁平 API 工作流：
    - 使用 `minimax_h3_fl2va_pruned_int8_convrot.safetensors` + 8 步 Turbo LoRA；
    - 支持 `comfyui_i2v`（首帧驱动图生视频）与 `comfyui_t2v`（纯提示词文生视频）；
    - 同时解码 24fps 视频流与原生电影环境音频流，经 CreateVideo -> SaveVideo 输出标准 MP4。
    """
    w32 = max(256, (int(width) // 32) * 32)
    h32 = max(256, (int(height) // 32) * 32)
    aligned_frames = snap_h3_frame_count(num_frames)

    wf: dict[str, Any] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
                "type": "minimax",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": "minimax_h3_video_vae_int8_convrot.safetensors"},
        },
        "4": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"},
        },
        "5": {
            "class_type": "MiniMaxH3ImageToVideo",
            "inputs": {
                "clip": ["2", 0],
                "vae": ["3", 0],
                "prompt": prompt.strip(),
                "width": w32,
                "height": h32,
                "length": aligned_frames,
            },
        },
        "6": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "8": {
            "class_type": "BasicScheduler",
            "inputs": {
                "model": ["1", 0],
                "scheduler": "simple",
                "steps": max(4, min(25, int(steps))),
                "denoise": 1.0,
            },
        },
        "9": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["5", 0]}},
        "10": {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": ["6", 0],
                "guider": ["9", 0],
                "sampler": ["7", 0],
                "sigmas": ["8", 0],
                "latent_image": ["5", 1],
            },
        },
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "13": {"class_type": "CreateVideo", "inputs": {"images": ["11", 0], "audio": ["12", 0], "fps": 24}},
        "14": {
            "class_type": "SaveVideo",
            "inputs": {"video": ["13", 0], "filename_prefix": filename_prefix, "format": "auto"},
        },
    }

    if lora_name:
        wf["16"] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": ["1", 0],
                "lora_name": lora_name,
                "strength_model": 1.0,
            },
        }
        wf["8"]["inputs"]["model"] = ["16", 0]
        wf["9"]["inputs"]["model"] = ["16", 0]

    if mode != "comfyui_t2v" and first_frame_filename:
        wf["15"] = {"class_type": "LoadImage", "inputs": {"image": first_frame_filename}}
        wf["5"]["inputs"]["first_frame"] = ["15", 0]

    if last_frame_filename:
        wf["17"] = {"class_type": "LoadImage", "inputs": {"image": last_frame_filename}}
        wf["5"]["inputs"]["last_frame"] = ["17", 0]

    return wf


def compile_wan_video_workflow_graph(
    *,
    mode: ComfyVideoMode,
    prompt: str,
    negative_prompt: str = (
        "blurry, distorted face, morphing identity, extra limbs, bright yellow Qing robe, "
        "modern clothing, watermark, garbled text, static slideshow, low quality, flickering"
    ),
    first_frame_filename: str | None = None,
    director3d_ref_filename: str | None = None,
    width: int = 480,
    height: int = 832,
    num_frames: int = 65,
    fps: int = 16,
    steps: int = 24,
    cfg: float = 5.5,
    seed: int = 20260401,
    blocks_to_swap: int = 20,
) -> dict[str, Any]:
    """
    编译对标 GitHub `kijai/ComfyUI-WanVideoWrapper`（Apache-2.0）的标准 ComfyUI API 可执行工作流 JSON：
    - 专为本机 RTX 4080 (16GB VRAM) 优化：FP8 量化权重 + `WanVideoBlockSwap(blocks_to_swap=20)` 显存卸载。
    """
    w16 = max(256, (int(width) // 16) * 16)
    h16 = max(256, (int(height) // 16) * 16)
    safe_frames = max(25, min(121, ((int(num_frames) - 1) // 4) * 4 + 1))

    is_i2v = mode == "comfyui_i2v"
    model_name = (
        "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"
        if is_i2v
        else "Wan2_1-T2V-14B_fp8_e4m3fn.safetensors"
    )

    graph: dict[str, Any] = {
        "1": {
            "class_type": "WanVideoBlockSwap",
            "inputs": {
                "blocks_to_swap": max(8, min(40, int(blocks_to_swap))),
                "offload_img_emb": False,
                "offload_txt_emb": False,
                "use_non_blocking": True,
            },
        },
        "2": {
            "class_type": "WanVideoModelLoader",
            "inputs": {
                "model": model_name,
                "base_precision": "bf16",
                "quantization": "fp8_e4m3fn",
                "load_device": "offload_device",
                "attention_mode": "sdpa",
                "block_swap_args": ["1", 0],
            },
        },
        "3": {
            "class_type": "WanVideoVAELoader",
            "inputs": {
                "model_name": "wan_2.1_vae.safetensors",
                "precision": "bf16",
            },
        },
        "4": {
            "class_type": "LoadWanVideoT5TextEncoder",
            "inputs": {
                "model_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
                "precision": "bf16",
                "load_device": "offload_device",
                "quantization": "disabled",
            },
        },
        "5": {
            "class_type": "WanVideoTextEncode",
            "inputs": {
                "t5": ["4", 0],
                "positive_prompt": prompt.strip(),
                "negative_prompt": negative_prompt.strip(),
                "force_offload": True,
            },
        },
    }

    if is_i2v:
        graph["6"] = {
            "class_type": "LoadImage",
            "inputs": {"image": first_frame_filename or "shot_first_frame.png"},
        }
        graph["7"] = {
            "class_type": "ImageResizeKJv2",
            "inputs": {
                "image": ["6", 0],
                "width": w16,
                "height": h16,
                "upscale_method": "lanczos",
                "keep_proportion": "crop",
                "divisible_by": 16,
            },
        }
        graph["8"] = {
            "class_type": "LoadWanVideoClipTextEncoder",
            "inputs": {
                "model_name": "open-clip-xlm-roberta-large-vit-huge-14_visual_fp16.safetensors",
                "precision": "fp16",
                "load_device": "offload_device",
            },
        }
        graph["9"] = {
            "class_type": "WanVideoClipVisionEncode",
            "inputs": {
                "clip_vision": ["8", 0],
                "image_1": ["7", 0],
                "strength_1": 1.0,
                "strength_2": 1.0,
                "crop": "center",
                "combine_embeds": "average",
                "force_offload": True,
            },
        }
        graph["10"] = {
            "class_type": "WanVideoImageToVideoEncode",
            "inputs": {
                "vae": ["3", 0],
                "start_image": ["7", 0],
                "clip_embeds": ["9", 0],
                "width": w16,
                "height": h16,
                "num_frames": safe_frames,
                "noise_aug_strength": 0.0,
                "start_latent_strength": 1.0,
                "end_latent_strength": 1.0,
                "force_offload": True,
            },
        }
        sampler_inputs: dict[str, Any] = {
            "model": ["2", 0],
            "image_embeds": ["10", 0],
            "text_embeds": ["5", 0],
            "steps": max(8, min(40, int(steps))),
            "cfg": float(cfg),
            "shift": 5.0,
            "seed": int(seed),
            "force_offload": True,
            "scheduler": "unipc",
            "riflex_freq_index": 0,
        }
    else:
        graph["10"] = {
            "class_type": "WanVideoEmptyEmbeds",
            "inputs": {
                "width": w16,
                "height": h16,
                "num_frames": safe_frames,
            },
        }
        if mode == "director3d_ref" and director3d_ref_filename:
            graph["15"] = {
                "class_type": "VHS_LoadVideo",
                "inputs": {
                    "video": director3d_ref_filename,
                    "force_rate": int(fps),
                    "frame_load_cap": safe_frames,
                },
            }
        sampler_inputs = {
            "model": ["2", 0],
            "image_embeds": ["10", 0],
            "text_embeds": ["5", 0],
            "steps": max(8, min(40, int(steps))),
            "cfg": float(cfg),
            "shift": 5.0,
            "seed": int(seed),
            "force_offload": True,
            "scheduler": "unipc",
            "riflex_freq_index": 0,
        }

    graph["11"] = {"class_type": "WanVideoSampler", "inputs": sampler_inputs}
    graph["12"] = {
        "class_type": "WanVideoDecode",
        "inputs": {
            "vae": ["3", 0],
            "samples": ["11", 0],
            "enable_vae_tiling": True,
            "tile_x": 272,
            "tile_y": 272,
            "tile_stride_x": 144,
            "tile_stride_y": 128,
        },
    }
    graph["13"] = {
        "class_type": "VHS_VideoCombine",
        "inputs": {
            "images": ["12", 0],
            "frame_rate": int(fps),
            "loop_count": 0,
            "filename_prefix": f"AIVS4_Drama_{mode}",
            "format": "video/h264-mp4",
            "pix_fmt": "yuv420p",
            "crf": 18,
            "save_metadata": True,
            "pingpong": False,
            "save_output": True,
        },
    }
    return graph


def probe_comfyui_video_readiness(settings: Settings) -> dict[str, Any]:
    """探测本机 ComfyUI 服务及 MiniMax H3 / Wan2.2 / Qwen-Image 2.1 三大核心引擎就绪情况。"""
    base_url = settings.comfyui_base_url.rstrip("/")
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=3.5) as client:
            r = client.get(f"{base_url}/system_stats")
            if r.status_code >= 400:
                return {
                    "online": False,
                    "base_url": base_url,
                    "minimax_h3_ready": False,
                    "wan_nodes_ready": False,
                    "qwen_image_ready": False,
                    "preferred_video_engine": None,
                    "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                    "message": f"ComfyUI 返回 HTTP {r.status_code}",
                }

            h3_obj = client.get(f"{base_url}/object_info/MiniMaxH3ImageToVideo")
            h3_ready = h3_obj.status_code == 200 and "MiniMaxH3ImageToVideo" in h3_obj.text

            wan_obj = client.get(f"{base_url}/object_info/WanVideoSampler")
            wan_ready = wan_obj.status_code == 200 and "WanVideoSampler" in wan_obj.text

            qwen_obj = client.get(f"{base_url}/object_info/FxAiQwenImage21Edit")
            qwen_ready = qwen_obj.status_code == 200 and "FxAiQwenImage21Edit" in qwen_obj.text

            preferred = "minimax_h3" if h3_ready else ("wan22" if wan_ready else None)
            caps: list[str] = []
            if h3_ready:
                caps.append("MiniMax H3 音画同出电影视频")
            if wan_ready:
                caps.append("Wan2.2 14B")
            if qwen_ready:
                caps.append("Qwen-Image 2.1 生图/保脸")

            return {
                "online": True,
                "base_url": base_url,
                "minimax_h3_ready": h3_ready,
                "wan_nodes_ready": wan_ready or h3_ready,
                "qwen_image_ready": qwen_ready,
                "preferred_video_engine": preferred,
                "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
                "message": (
                    f"本机 ComfyUI 已就绪（{' + '.join(caps)}），可零云费真实扩散生成电影短剧！"
                    if caps
                    else "本机 ComfyUI 在线，但尚未安装 MiniMax H3 或 WanVideoWrapper 视频节点"
                ),
            }
    except Exception:
        return {
            "online": False,
            "base_url": base_url,
            "minimax_h3_ready": False,
            "wan_nodes_ready": False,
            "qwen_image_ready": False,
            "preferred_video_engine": None,
            "latency_ms": max(1, int((time.perf_counter() - t0) * 1000)),
            "message": f"本机 ComfyUI（{base_url}）未启动；启动本机 ComfyUI 即可零成本直出 MiniMax H3 / Wan2.2 真视频",
        }


def _poll_comfyui_prompt_outputs(
    client: httpx.Client,
    *,
    base_url: str,
    prompt_id: str,
    expect_kind: Literal["video", "image"],
    max_wait_s: float = 420.0,
) -> tuple[dict[str, Any] | None, str | None]:
    """轮询 ComfyUI /history/{prompt_id}，支持快速报错返回与 0.41 SaveVideo / SaveImage 产物提取。"""
    deadline = time.monotonic() + max_wait_s
    video_exts = (".mp4", ".webm", ".mov", ".mkv", ".gif")
    image_exts = (".png", ".jpg", ".jpeg", ".webp")
    while time.monotonic() < deadline:
        time.sleep(1.5)
        hr = client.get(f"{base_url}/history/{prompt_id}")
        if hr.status_code != 200:
            continue
        item = hr.json().get(prompt_id)
        if not item:
            continue

        status_obj = item.get("status") or {}
        if status_obj.get("status_str") == "error":
            msgs = status_obj.get("messages") or []
            err_detail = str(msgs[-1])[:360] if msgs else "ComfyUI 执行失败"
            return None, err_detail

        outputs = item.get("outputs") or {}
        for node_out in outputs.values():
            if not isinstance(node_out, dict):
                continue
            keys = ("videos", "gifs", "images") if expect_kind == "video" else ("images",)
            for key in keys:
                arr = node_out.get(key) or []
                for entry in arr:
                    fn = str(entry.get("filename") or "").lower()
                    if expect_kind == "video" and fn.endswith(video_exts):
                        return entry, None
                    if expect_kind == "image" and fn.endswith(image_exts):
                        return entry, None
        if status_obj.get("completed") is True:
            return None, "ComfyUI 任务已完成但未产出预期媒体文件"
    return None, f"ComfyUI 任务 {prompt_id} 超时（>{int(max_wait_s)}s）"


def execute_comfyui_image_generation(
    *,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager | None,
    prompt: str,
    negative_prompt: str,
    reference_image_path: Path | None,
    width: int,
    height: int,
    output_dir: Path,
    seed: int = 20260401,
    steps: int = 24,
    filename_prefix: str = "aivs4_qwen21",
    job_id: str | None = None,
) -> dict[str, Any]:
    """
    调用本机 ComfyUI `Qwen-Image 2.1` 真实生成高精角色定妆图或保脸一致性分镜首帧。
    执行前自动卸载 Ollama 显存并申请 RTX 4080 VRAM 独占锁。
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    readiness = probe_comfyui_video_readiness(settings)
    if not readiness["online"] or not readiness.get("qwen_image_ready"):
        return {
            "executed_live": False,
            "reason": "本机 ComfyUI Qwen-Image 2.1 节点未就绪",
            "output_image_path": None,
        }

    unload_local_ollama_vram()
    base_url = settings.comfyui_base_url.rstrip("/")
    lease = None
    if vram_arbiter is not None:
        lease = vram_arbiter.acquire_sync(model_family="comfyui_flux_fp8", job_id=job_id)

    try:
        with httpx.Client(timeout=30.0) as client:
            ref_name = None
            if reference_image_path and reference_image_path.is_file():
                with reference_image_path.open("rb") as f:
                    up = client.post(
                        f"{base_url}/upload/image",
                        files={"image": (reference_image_path.name, f, "image/png")},
                        data={"overwrite": "true"},
                    )
                    up.raise_for_status()
                    ref_name = up.json().get("name") or reference_image_path.name

            wf_graph = compile_qwen_image_21_workflow_graph(
                prompt=prompt,
                negative_prompt=negative_prompt,
                reference_image_filename=ref_name,
                width=width,
                height=height,
                steps=steps,
                seed=seed,
                filename_prefix=filename_prefix,
            )
            client_id = f"aivs4_img_{uuid.uuid4().hex[:8]}"
            sub = client.post(f"{base_url}/prompt", json={"prompt": wf_graph, "client_id": client_id})
            sub.raise_for_status()
            prompt_id = str(sub.json()["prompt_id"])

            img_meta, err = _poll_comfyui_prompt_outputs(
                client, base_url=base_url, prompt_id=prompt_id, expect_kind="image", max_wait_s=240.0
            )
            if err or not img_meta:
                return {"executed_live": False, "reason": err or "未产出图像", "output_image_path": None}

            dl = client.get(
                f"{base_url}/view",
                params={
                    "filename": img_meta["filename"],
                    "subfolder": img_meta.get("subfolder", ""),
                    "type": img_meta.get("type", "output"),
                },
                timeout=60.0,
            )
            dl.raise_for_status()
            out_png = output_dir / f"{filename_prefix}_{uuid.uuid4().hex[:6]}.png"
            out_png.write_bytes(dl.content)
            return {
                "executed_live": True,
                "reason": "本机 ComfyUI Qwen-Image 2.1 真实扩散生图完成",
                "model_name": "Qwen-Image-2.1-int8",
                "output_image_path": str(out_png.resolve()),
                "sha256": hashlib.sha256(dl.content).hexdigest(),
                "size_bytes": len(dl.content),
            }
    finally:
        if vram_arbiter is not None and lease is not None:
            vram_arbiter.release_sync(lease, post_cleanup=True)


def execute_comfyui_video_generation(
    *,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager | None,
    mode: ComfyVideoMode,
    prompt: str,
    negative_prompt: str,
    first_frame_path: Path | None,
    director3d_ref_path: Path | None,
    width: int,
    height: int,
    duration_s: float,
    output_dir: Path,
    seed: int = 20260401,
    job_id: str | None = None,
) -> dict[str, Any]:
    """
    通过本机 ComfyUI REST API 执行真实电影视频扩散生成：
    - 优先调用本机已装好的 **MiniMax H3（海螺 3.0 + 8 步 Turbo LoRA，音画同出电影级）**；
    - 若无 MiniMax H3 但具备 WanVideoSampler，自动切 **Wan2.2 14B FP8 + BlockSwap**；
    - 执行前自动卸载 Ollama 显存并申请 RTX 4080 VRAMLeaseManager 独占锁防 OOM。
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    readiness = probe_comfyui_video_readiness(settings)
    use_h3 = bool(readiness.get("minimax_h3_ready"))

    # 9:16 竖屏 480x832，16:9 横屏 832x480（32 倍数严格对齐）
    vid_w, vid_h = (480, 832) if height > width else (832, 480)

    if use_h3:
        # 24fps 下 73 帧=3.04s，90 帧=3.75s，107 帧=4.46s；控制在 73~90 帧兼顾表演完整度与 4080 速度
        raw_h3_frames = int(round(max(3.0, min(4.2, duration_s)) * 24))
        h3_frames = snap_h3_frame_count(raw_h3_frames)
        wf_graph = compile_minimax_h3_video_workflow_graph(
            mode=mode,
            prompt=prompt,
            first_frame_filename=first_frame_path.name if first_frame_path else None,
            width=vid_w,
            height=vid_h,
            num_frames=h3_frames,
            steps=8,
            seed=seed,
            filename_prefix=f"video/aivs4_h3_{mode}",
        )
        engine_tag = "comfyui_minimax_h3_live"
        model_label = f"MiniMax-H3-8step ({mode})"
    else:
        fps = 16
        num_frames = max(33, min(81, int(round(duration_s * fps))))
        wf_graph = compile_wan_video_workflow_graph(
            mode=mode,
            prompt=prompt,
            negative_prompt=negative_prompt,
            first_frame_filename=first_frame_path.name if first_frame_path else None,
            director3d_ref_filename=director3d_ref_path.name if director3d_ref_path else None,
            width=vid_w,
            height=vid_h,
            num_frames=num_frames,
            fps=fps,
            seed=seed,
        )
        engine_tag = "comfyui_wan_live"
        model_label = f"Wan2.2-14B-FP8 ({mode})"

    wf_file = output_dir / f"workflow_{mode}_{uuid.uuid4().hex[:8]}.json"
    wf_file.write_text(json.dumps(wf_graph, ensure_ascii=False, indent=2), encoding="utf-8")

    if not readiness["online"] or not readiness["wan_nodes_ready"]:
        return {
            "executed_live": False,
            "engine_tag": engine_tag,
            "model_label": model_label,
            "reason": readiness["message"],
            "workflow_json_path": str(wf_file.resolve()),
            "workflow_graph": wf_graph,
            "output_mp4_path": None,
        }

    unload_local_ollama_vram()
    base_url = settings.comfyui_base_url.rstrip("/")
    lease = None
    if vram_arbiter is not None:
        lease = vram_arbiter.acquire_sync(model_family="comfyui_flux_fp8", job_id=job_id)

    try:
        with httpx.Client(timeout=30.0) as client:
            if mode != "comfyui_t2v" and first_frame_path and first_frame_path.is_file():
                with first_frame_path.open("rb") as f:
                    up = client.post(
                        f"{base_url}/upload/image",
                        files={"image": (first_frame_path.name, f, "image/png")},
                        data={"overwrite": "true"},
                    )
                    up.raise_for_status()
                    uploaded_img_name = up.json().get("name") or first_frame_path.name
                if use_h3:
                    wf_graph["15"] = {"class_type": "LoadImage", "inputs": {"image": uploaded_img_name}}
                    wf_graph["5"]["inputs"]["first_frame"] = ["15", 0]
                else:
                    wf_graph["6"]["inputs"]["image"] = uploaded_img_name
                wf_file.write_text(json.dumps(wf_graph, ensure_ascii=False, indent=2), encoding="utf-8")

            client_id = f"aivs4_{uuid.uuid4().hex[:10]}"
            sub = client.post(f"{base_url}/prompt", json={"prompt": wf_graph, "client_id": client_id})
            sub.raise_for_status()
            prompt_id = str(sub.json()["prompt_id"])

            video_meta, err = _poll_comfyui_prompt_outputs(
                client, base_url=base_url, prompt_id=prompt_id, expect_kind="video", max_wait_s=480.0
            )
            if err or not video_meta:
                return {
                    "executed_live": False,
                    "engine_tag": engine_tag,
                    "model_label": model_label,
                    "reason": err or f"ComfyUI 任务 {prompt_id} 未返回视频产物",
                    "workflow_json_path": str(wf_file.resolve()),
                    "workflow_graph": wf_graph,
                    "output_mp4_path": None,
                }

            dl = client.get(
                f"{base_url}/view",
                params={
                    "filename": video_meta["filename"],
                    "subfolder": video_meta.get("subfolder", ""),
                    "type": video_meta.get("type", "output"),
                },
                timeout=90.0,
            )
            dl.raise_for_status()
            out_mp4 = output_dir / f"comfy_{engine_tag}_{uuid.uuid4().hex[:8]}.mp4"
            out_mp4.write_bytes(dl.content)
            return {
                "executed_live": True,
                "engine_tag": engine_tag,
                "model_label": model_label,
                "reason": f"本机 ComfyUI {model_label} 真实视频扩散渲染完成",
                "workflow_json_path": str(wf_file.resolve()),
                "workflow_graph": wf_graph,
                "output_mp4_path": str(out_mp4.resolve()),
                "sha256": hashlib.sha256(dl.content).hexdigest(),
                "size_bytes": len(dl.content),
            }
    finally:
        if vram_arbiter is not None and lease is not None:
            vram_arbiter.release_sync(lease, post_cleanup=True)
