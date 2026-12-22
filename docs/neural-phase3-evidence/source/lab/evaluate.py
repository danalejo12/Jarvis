"""Evaluate the same fixed tasks with HF base or locally trained PEFT adapter."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import hashlib
from pathlib import Path

from app.interfaces.llm_provider import LLMProvider, LLMResponse
from app.learning.evaluation import compare, evaluate
from lab.resources import resource_report
from lab.train import load_config


class AdapterProvider(LLMProvider):
    def __init__(self, config: dict, adapter: Path | None = None) -> None:
        os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
        if config["device"] == "cuda" and "cuda_visible_devices" in config:
            os.environ["CUDA_VISIBLE_DEVICES"] = str(config["cuda_visible_devices"])
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch = torch
        torch.manual_seed(config.get("evaluation_seed", 123))
        torch.use_deterministic_algorithms(True)
        precision = config.get("precision", "float32")
        dtype = {"float32": torch.float32, "float16": torch.float16, "bfloat16": torch.bfloat16}[precision]
        if config["device"] == "cuda":
            if not torch.cuda.is_available():
                raise RuntimeError("CUDA no disponible para evaluación.")
            torch.cuda.manual_seed_all(config.get("evaluation_seed", 123))
            torch.backends.cuda.matmul.allow_tf32 = False
            torch.backends.cudnn.allow_tf32 = False
        self.tokenizer = AutoTokenizer.from_pretrained(config["base_model"], revision=config["revision"],
                                                       local_files_only=True, trust_remote_code=False)
        self.model = AutoModelForCausalLM.from_pretrained(config["base_model"], revision=config["revision"],
                    local_files_only=True, trust_remote_code=False, torch_dtype=dtype)
        if adapter is not None:
            from peft import PeftModel
            adapter_config = json.loads((adapter / "adapter_config.json").read_text())
            if adapter_config["base_model_name_or_path"] != config["base_model"]:
                raise ValueError("El adaptador no corresponde al modelo base.")
            self.model = PeftModel.from_pretrained(self.model, str(adapter.resolve()), local_files_only=True)
        self.model.to(config["device"]).eval()
        self.device = config["device"]
        self.torch.set_num_threads(4)
        self.max_new_tokens = config.get("evaluation_max_new_tokens", 64)
        self.last_generation: dict = {}
        self.conditions = {"base_model": config["base_model"], "revision": config["revision"],
                           "device": self.device, "precision": precision, "torch": torch.__version__,
                           "max_new_tokens": self.max_new_tokens, "do_sample": False,
                           "seed": config.get("evaluation_seed", 123), "enable_thinking": False,
                           "max_time_seconds": 60, "tf32": False,
                           "tokenizer_sha256": hashlib.sha256(self.tokenizer.backend_tokenizer.to_str().encode()).hexdigest(),
                           "gpu": torch.cuda.get_device_name(0) if self.device == "cuda" else None}

    async def generate(self, messages, tools=None) -> LLMResponse:
        wire = [{"role": m.role, "content": m.content} for m in messages]
        text = self.tokenizer.apply_chat_template(wire, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        inputs = self.tokenizer(text, return_tensors="pt").to(self.device)
        with self.torch.inference_mode():
            output = self.model.generate(**inputs, max_new_tokens=self.max_new_tokens, do_sample=False,
                                         max_time=60, pad_token_id=self.tokenizer.eos_token_id)
        tokens = output[0, inputs.input_ids.shape[1]:]
        answer = self.tokenizer.decode(tokens, skip_special_tokens=True)
        self.last_generation = {"prompt_tokens": inputs.input_ids.shape[1], "completion_tokens": len(tokens),
                                "hit_token_limit": len(tokens) >= self.max_new_tokens,
                                "tensor_device": str(output.device)}
        return LLMResponse(answer)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("lab/qwen3_lora.json"))
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    config = load_config(args.config)
    report = resource_report(args.output.parent, config)
    if not report["permitted"]:
        raise SystemExit(json.dumps(report))
    if args.output.exists():
        raise SystemExit("El informe de salida ya existe; elige otro nombre.")
    provider = AdapterProvider(config, args.adapter)
    version = config["base_model"] + "@" + config["revision"] + (":" + str(args.adapter) if args.adapter else ":base")
    result = asyncio.run(evaluate(provider, model_version=version, output=args.output))
    result["resources"] = report
    if args.baseline:
        result["comparison"] = compare(json.loads(args.baseline.read_text(encoding="utf-8")), result)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "results"}, indent=2))


if __name__ == "__main__":
    main()
