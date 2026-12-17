"""Run frozen ingredient-list diagnostics with local VLM or legacy baselines."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import resource
import sys
from urllib.request import Request, urlopen
from time import perf_counter

from PIL import Image, ImageOps

PROMPT = (
    "List only food ingredients visibly present in this photograph. Include all distinct clearly "
    "identifiable foods. For packaging, use readable text, not an illustration. Do not infer recipe "
    "contents or seasoning. Unclear items should be unknown. Equipment is not food. Return only a "
    'JSON array such as [{"name":"carrot","state":"raw"},{"name":"unknown","state":"unknown"}]. '
    'State must be raw, cooked, packaged, or unknown. Use short English ingredient names. Return [] when there is no food.'
)

FOOD_STATE_PROMPT = PROMPT + (
    " For this evaluation, a live animal, aquarium animal, empty shell, decorative or carved "
    "object, or ingredient pictured on a package is not food present. Only assign raw to a "
    "clearly identifiable ingredient in a form available for cooking. Do not assign raw to "
    "food served as a finished dish or to ingredients inferred from a dish."
)


def provider(args):
    if args.model == "siglip":
        from backend.app.vision.runtime import load_provider

        os.environ["COOKWHAT_VISION_MANIFEST"] = str(args.weights.resolve())
        os.environ["COOKWHAT_VISION_THREADS"] = "2"
        beta = load_provider()
        if args.device == "cuda":
            import onnxruntime as ort
            import torch
            from backend.app.vision.providers.siglip2 import session

            ort.preload_dlls()
            config = json.loads(args.weights.read_text())
            beta.encoder.model = session(args.weights.parent / config["weights"], 2,
                                        providers=(("CUDAExecutionProvider", {"use_tf32": "0"}), "CPUExecutionProvider"))
            if beta.encoder.model.get_providers()[0] != "CUDAExecutionProvider":
                raise RuntimeError("CUDA ONNX provider unavailable")
            torch.cuda.synchronize()
        return lambda image: (beta.recognize_with_progress(image, lambda _: None, lambda: False), None)
    if args.model == "smol":
        def infer(image):
            with io.BytesIO() as data:
                image.save(data, format="PNG")
                payload = base64.b64encode(data.getvalue()).decode()
            request = Request(args.url + "/v1/chat/completions",
                              data=json.dumps({"messages":[{"role":"user","content":[
                                  {"type":"image_url","image_url":{"url":"data:image/png;base64,"+payload}},
                                  {"type":"text","text":PROMPT}]}],
                                  "max_tokens":192,"temperature":0,"cache_prompt":False}).encode(),
                              headers={"Content-Type":"application/json"})
            with urlopen(request, timeout=180) as response:
                raw = json.load(response)["choices"][0]["message"]["content"]
            return parse(raw), raw

        return infer
    import torch

    if args.model == "dino":
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        classes = json.loads(args.classes.read_text())
        prompt = ". ".join(classes) + "."
        processor = AutoProcessor.from_pretrained(args.weights, local_files_only=True)
        model = AutoModelForZeroShotObjectDetection.from_pretrained(
            args.weights, local_files_only=True).to(args.device).eval()

        @torch.inference_mode()
        def infer(image, record=None):
            names = record.get("localization_prompts") if record else None
            text = ". ".join(names) + "." if names else prompt
            inputs = processor(images=image, text=text, return_tensors="pt").to(args.device)
            result = processor.post_process_grounded_object_detection(
                model(**inputs), inputs.input_ids, threshold=.30, text_threshold=.28,
                target_sizes=[(image.height, image.width)])[0]
            return ([{"name": name, "score": float(score), "bbox_xyxy": box.tolist()}
                     for name, score, box in zip(result["text_labels"], result["scores"].cpu(),
                                                  result["boxes"].cpu(), strict=True)], None)

        return infer
    from transformers import AutoModelForImageTextToText, AutoProcessor, BitsAndBytesConfig, Qwen3VLForConditionalGeneration

    processor = AutoProcessor.from_pretrained(args.weights, local_files_only=True)
    model_options = {"device_map": {"": args.device}, "dtype": torch.bfloat16,
                     "attn_implementation": "sdpa", "local_files_only": True}
    if args.nf4:
        model_options["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16)
    architecture = Qwen3VLForConditionalGeneration if args.model == 'qwen' else AutoModelForImageTextToText
    model = architecture.from_pretrained(args.weights, **model_options).eval()

    @torch.inference_mode()
    def infer(image):
        messages = [{"role": "user", "content": [{"type": "image", "image": image},
                                                  {"type": "text", "text": FOOD_STATE_PROMPT if args.food_state else PROMPT}]}]
        tensor = processor.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                               return_dict=True, return_tensors="pt").to(args.device)
        output = model.generate(**tensor, max_new_tokens=192, do_sample=False)
        text = processor.decode(output[0, tensor.input_ids.shape[1]:], skip_special_tokens=True)
        return parse(text), text

    return infer


def parse(text):
    try:
        result = json.loads(text[text.index("["):text.rindex("]") + 1])
        if isinstance(result, list) and all(isinstance(item, dict) for item in result):
            return result
        if isinstance(result, list) and all(isinstance(item, str) for item in result):
            return [{"name": item} for item in result]
    except ValueError:
        pass
    return []


def recover_journal(path, expected):
    """Retry a torn final append, preserving and validating committed results."""
    done = set()
    if not path.exists():
        return done
    with path.open("rb+") as stream:
        while True:
            offset = stream.tell()
            line = stream.readline()
            if not line:
                break
            if not line.endswith(b"\n"):
                stream.truncate(offset)
                stream.flush()
                os.fsync(stream.fileno())
                break
            row = json.loads(line)
            if expected.get(row["id"]) != row["sha256"] or row["id"] in done:
                raise ValueError(f"{path}: inconsistent persisted image {row['id']}")
            done.add(row["id"])
    return done


def run(args):
    with args.roster.open() as stream:
        roster = list(map(json.loads, stream))
    expected = {r["id"]:r["sha256"] for r in roster}
    if len(expected)!=len(roster) or len(set(expected.values()))!=len(roster):
        raise ValueError("Duplicate image identity in teacher roster")
    done = recover_journal(args.output, expected)
    if len(done)==len(roster):
        return
    start = perf_counter()
    model = provider(args)
    load_seconds = perf_counter() - start
    torch = sys.modules.get("torch")
    with args.output.open("a", buffering=1) as output:
        for record in roster:
            if record["id"] in done:
                continue
            path = args.roster.parent / record["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
                raise ValueError(f"Image changed: {path}")
            tick = perf_counter()
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert("RGB")
                image.thumbnail((768, 768), Image.Resampling.LANCZOS)
                predictions, raw = model(image, record) if args.model == "dino" else model(image)
            if args.device == "cuda":
                torch.cuda.synchronize()
            row = {"id": record["id"], "sha256": record["sha256"], "raw": raw, "predictions": predictions,
                   "image_size": image.size, "seconds": perf_counter() - tick, "load_seconds": load_seconds,
                   "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
                   "cuda_peak_reserved_mib": torch.cuda.max_memory_reserved() / 2**20 if args.device == "cuda" else None}
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
            output.flush()
            os.fsync(output.fileno())
            print(record["id"], round(row["seconds"], 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=("siglip", "dino", "qwen", "smol", "internvl"))
    for name in ("weights", "roster", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--classes", type=Path)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--nf4", action="store_true")
    parser.add_argument("--food-state", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:18295")
    run(parser.parse_args())
