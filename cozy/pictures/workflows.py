"""The three picture recipes as ComfyUI API graphs, plus the model table with each model's licence (read on its own Hugging Face
model card 10-20-2026). Every model here is Apache-2.0: pictures made with them are Joe's to sell (the licence puts no limit on
the OUTPUT; Apache-2.0 covers the weights)."""

MODELS = {
    "draft": dict(
        label="Z-Image Turbo (fast drafts)", unet="z_image_turbo_bf16.safetensors", clip="qwen_3_4b_fp8_mixed.safetensors",
        clip_type="lumina2", vae="z_image_ae.safetensors", steps=9, cfg=1.0, sampler="res_multistep", scheduler="simple", shift=3.0,
        licence="Apache-2.0", source="Tongyi-MAI/Z-Image-Turbo (ComfyUI repack Comfy-Org/z_image_turbo, Apache-2.0)",
        encoder_licence="Qwen3-4B, Apache-2.0", ok_to_sell=True),
    "final": dict(
        label="Qwen-Image 2512 (full quality)", unet="qwen_image_2512_fp8_e4m3fn.safetensors",
        clip="qwen_2.5_vl_7b_fp8_scaled.safetensors", clip_type="qwen_image", vae="qwen_image_vae.safetensors", steps=30, cfg=4.0,
        sampler="euler", scheduler="simple", shift=3.1,
        licence="Apache-2.0", source="Qwen/Qwen-Image-2512 (ComfyUI repack Comfy-Org/Qwen-Image_ComfyUI, Apache-2.0)",
        encoder_licence="Qwen2.5-VL-7B-Instruct, Apache-2.0", ok_to_sell=True),
    "edit": dict(
        label="Qwen-Image-Edit 2511 (photo / sketch edits)", unet="qwen_image_edit_2511_fp8mixed.safetensors",
        clip="qwen_2.5_vl_7b_fp8_scaled.safetensors", clip_type="qwen_image", vae="qwen_image_vae.safetensors", steps=30, cfg=4.0,
        sampler="euler", scheduler="simple", shift=3.1,
        licence="Apache-2.0", source="Qwen/Qwen-Image-Edit-2511 (Apache-2.0)",
        encoder_licence="Qwen2.5-VL-7B-Instruct, Apache-2.0", ok_to_sell=True),
}

# picture shapes; sizes are the models' own trained sizes (multiples of 16)
ASPECTS = {
    "16:9": dict(draft=(1344, 768), final=(1664, 928)),
    "1:1": dict(draft=(1024, 1024), final=(1328, 1328)),
    "4:3": dict(draft=(1152, 864), final=(1472, 1104)),
    "3:4": dict(draft=(864, 1152), final=(1104, 1472)),
    "9:16": dict(draft=(768, 1344), final=(928, 1664)),
    "3:1": dict(draft=(1536, 512), final=(1920, 640)),
}

NEGATIVE = ("blurry, low resolution, jpeg artifacts, watermark, signature, text, letters, logo, frame border, cropped, "
            "distorted, deformed, extra limbs, oversaturated, noisy")


def _loaders(m, g):
    g["1"] = dict(class_type="UNETLoader", inputs=dict(unet_name=m["unet"], weight_dtype="default"))
    g["2"] = dict(class_type="CLIPLoader", inputs=dict(clip_name=m["clip"], type=m["clip_type"], device="default"))
    g["3"] = dict(class_type="VAELoader", inputs=dict(vae_name=m["vae"]))
    g["4"] = dict(class_type="ModelSamplingAuraFlow", inputs=dict(model=["1", 0], shift=m["shift"]))


def text_to_image(kind, prompt, seed, aspect="16:9", negative=NEGATIVE, steps=None, prefix="cozy"):
    """kind 'draft' (Z-Image Turbo) or 'final' (Qwen-Image 2512)"""
    m = MODELS[kind]
    w, h = ASPECTS[aspect][kind]
    g = {}
    _loaders(m, g)
    g["5"] = dict(class_type="CLIPTextEncode", inputs=dict(clip=["2", 0], text=prompt))
    if kind == "draft":                                       # a turbo model runs at cfg 1: the negative is zeroed out
        g["6"] = dict(class_type="ConditioningZeroOut", inputs=dict(conditioning=["5", 0]))
    else:
        g["6"] = dict(class_type="CLIPTextEncode", inputs=dict(clip=["2", 0], text=negative or " "))
    g["7"] = dict(class_type="EmptySD3LatentImage", inputs=dict(width=w, height=h, batch_size=1))
    g["8"] = dict(class_type="KSampler", inputs=dict(model=["4", 0], positive=["5", 0], negative=["6", 0], latent_image=["7", 0],
                                                     seed=int(seed), steps=int(steps or m["steps"]), cfg=m["cfg"],
                                                     sampler_name=m["sampler"], scheduler=m["scheduler"], denoise=1.0))
    g["9"] = dict(class_type="VAEDecode", inputs=dict(samples=["8", 0], vae=["3", 0]))
    g["10"] = dict(class_type="SaveImage", inputs=dict(images=["9", 0], filename_prefix=prefix))
    return g


def edit(prompt, images, seed, megapixels=1.0, steps=None, prefix="cozy_edit"):
    """Qwen-Image-Edit 2511: 1 to 3 uploaded pictures (ComfyUI input names) + what to do with them"""
    if not 1 <= len(images) <= 3:
        raise ValueError("an edit takes 1 to 3 pictures")
    m = MODELS["edit"]
    g = {}
    _loaders(m, g)
    g["5"] = dict(class_type="CFGNorm", inputs=dict(model=["4", 0], strength=1.0))
    pos = dict(clip=["2", 0], prompt=prompt, vae=["3", 0])
    neg = dict(clip=["2", 0], prompt=" ", vae=["3", 0])
    for i, name in enumerate(images, 1):
        g[f"2{i}"] = dict(class_type="LoadImage", inputs=dict(image=name))
        g[f"3{i}"] = dict(class_type="ImageScaleToTotalPixels", inputs=dict(image=[f"2{i}", 0], upscale_method="lanczos",
                                                                           megapixels=float(megapixels), resolution_steps=16))
        pos[f"image{i}"] = neg[f"image{i}"] = [f"3{i}", 0]
    g["6"] = dict(class_type="TextEncodeQwenImageEditPlus", inputs=pos)
    g["7"] = dict(class_type="TextEncodeQwenImageEditPlus", inputs=neg)
    g["8"] = dict(class_type="VAEEncode", inputs=dict(pixels=["31", 0], vae=["3", 0]))
    g["9"] = dict(class_type="KSampler", inputs=dict(model=["5", 0], positive=["6", 0], negative=["7", 0], latent_image=["8", 0],
                                                     seed=int(seed), steps=int(steps or m["steps"]), cfg=m["cfg"],
                                                     sampler_name=m["sampler"], scheduler=m["scheduler"], denoise=1.0))
    g["10"] = dict(class_type="VAEDecode", inputs=dict(samples=["9", 0], vae=["3", 0]))
    g["11"] = dict(class_type="SaveImage", inputs=dict(images=["10", 0], filename_prefix=prefix))
    return g
