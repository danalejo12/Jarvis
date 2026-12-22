"""Supervised Qwen LoRA/QLoRA with resource gates and real gradient updates.

Run in an isolated environment: python -m lab.train --help.
No model downloads unless --allow-download is passed. No deployment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import time
from contextlib import nullcontext
from pathlib import Path

from app.learning.datasets import read_dataset
from lab.resources import ResourceMonitor, resource_report


def load_config(path: Path) -> dict:
    config = json.loads(path.read_text(encoding="utf-8"))
    if config["base_model"] != "Qwen/Qwen3-0.6B" or len(config["revision"]) != 40:
        raise ValueError("Este primer experimento requiere Qwen3-0.6B y un commit HF fijo de 40 caracteres.")
    if config["device"] not in {"cpu", "cuda"} or (config["quantize_4bit"] and config["device"] != "cuda"):
        raise ValueError("QLoRA requiere CUDA; CPU usa LoRA sin cuantización.")
    if (config["microbatch"] != 1 or not 16 <= config["max_length"] <= 256
            or not 1 <= config["gradient_accumulation"] <= 32 or not 1 <= config["steps"] <= 100
            or not 1 <= config["lora_rank"] <= 8 or not 0 < config["learning_rate"] <= 0.001
            or not 1 <= config["max_run_seconds"] <= 7200 or not 0 < config["max_output_gib"] <= 2):
        raise ValueError("Configuración fuera de los límites conservadores.")
    if config["min_ram_free_gib"] < (3 if config["device"] == "cuda" else 6):
        raise ValueError("No se puede deshabilitar el mínimo conservador de RAM.")
    if config.get("precision", "float32" if config["device"] == "cpu" else "bfloat16") not in {"float32", "float16", "bfloat16"}:
        raise ValueError("Precisión desconocida.")
    if (not 0 <= config.get("base_kl_weight", 0) <= 0.5
            or not 1 <= config.get("code_prefix_weight", 1) <= 8
            or not 1 <= config.get("code_prefix_tokens", 6) <= 16):
        raise ValueError("Objetivo de conservación fuera de límites.")
    return config


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("lab/qwen3_lora.json"))
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/neural/experiment-001"))
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    config = load_config(args.config)
    args.output.mkdir(parents=True, exist_ok=True)
    report = resource_report(args.output, config)
    (args.output / "preflight.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if args.preflight:
        return
    if not report["permitted"]:
        raise SystemExit("Entrenamiento bloqueado por recursos; consulta preflight.json.")
    if args.dataset is None:
        parser.error("--dataset es obligatorio para entrenar")
    if (args.output / "adapter").exists() or (args.output / "metrics.jsonl").exists():
        raise SystemExit("Usa un directorio de experimento nuevo para conservar los anteriores.")
    try:
        train(config, args.dataset, args.output, allow_download=args.allow_download)
    except Exception as exc:
        # Persist only the error class; provider/filesystem exceptions may contain secrets.
        reason = "cuda_out_of_memory" if "out of memory" in str(exc).lower() else str(exc)[:600]
        (args.output / "failure.json").write_text(json.dumps({"error": type(exc).__name__, "reason": reason,
                                                              "promoted": False}), encoding="utf-8")
        raise


def train(config: dict, dataset: Path, output: Path, *, allow_download: bool = False) -> None:
    monitor = ResourceMonitor()
    try:
        with monitor:
            _train(config, dataset, output, allow_download=allow_download)
    finally:
        summary = monitor.summary()
        import sys
        torch = sys.modules.get("torch")
        if config["device"] == "cuda" and torch is not None and torch.cuda.is_available():
            summary["torch_peak_allocated_bytes"] = torch.cuda.max_memory_allocated()
            summary["torch_peak_reserved_bytes"] = torch.cuda.max_memory_reserved()
        (output / "resources.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


def _train(config: dict, dataset: Path, output: Path, *, allow_download: bool = False) -> None:
    # Heavy libraries only enter this separate process after the lightweight gate.
    os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
    if config["device"] == "cuda" and "cuda_visible_devices" in config:
        os.environ["CUDA_VISIBLE_DEVICES"] = str(config["cuda_visible_devices"])
    import torch
    from peft import LoraConfig, get_peft_model, get_peft_model_state_dict, prepare_model_for_kbit_training, set_peft_model_state_dict
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    manifest, rows = read_dataset(dataset)
    seed = config["seed"]
    random.seed(seed)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(max(1, min(4, os.cpu_count() or 1)))
    device = config["device"]
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("El PyTorch instalado no ofrece CUDA; usa CPU o un entorno CUDA separado.")
    precision = config.get("precision", "float32" if device == "cpu" else "bfloat16")
    dtype = {"float32": torch.float32, "float16": torch.float16, "bfloat16": torch.bfloat16}[precision]
    if device == "cuda":
        if precision == "bfloat16" and not torch.cuda.is_bf16_supported():
            raise RuntimeError("Este dispositivo no admite BF16; prepara otra configuración antes de evaluar.")
        torch.cuda.manual_seed_all(seed)
        torch.cuda.reset_peak_memory_stats()
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
    autocast = lambda: torch.autocast(device_type="cuda", dtype=dtype) if device == "cuda" and dtype != torch.float32 else nullcontext()
    scaler = torch.amp.GradScaler("cuda", enabled=device == "cuda" and dtype == torch.float16)
    common = {"revision": config["revision"], "local_files_only": not allow_download, "trust_remote_code": False}
    tokenizer = AutoTokenizer.from_pretrained(config["base_model"], **common)
    kwargs = {"torch_dtype": dtype}
    if config["quantize_4bit"]:
        kwargs.update(quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                      bnb_4bit_compute_dtype=dtype, bnb_4bit_use_double_quant=True), device_map={"": 0})
    base = AutoModelForCausalLM.from_pretrained(config["base_model"], **common, **kwargs)
    if config["quantize_4bit"]:
        base = prepare_model_for_kbit_training(base)
    else:
        base.to(device)
    base.config.use_cache = False
    model = get_peft_model(base, LoraConfig(task_type="CAUSAL_LM", r=config["lora_rank"],
                          lora_alpha=config["lora_alpha"], target_modules=["q_proj", "v_proj"], lora_dropout=0.05))
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    trainable = [p for p in model.parameters() if p.requires_grad]
    parameter_details = [{"name": name, "shape": list(p.shape), "elements": p.numel(), "dtype": str(p.dtype)}
                         for name, p in model.named_parameters() if p.requires_grad]
    if not parameter_details or any("lora_" not in p["name"] for p in parameter_details):
        raise RuntimeError("El experimento solo permite entrenar parámetros LoRA.")
    (output / "trainable-parameters.json").write_text(json.dumps(parameter_details, indent=2), encoding="utf-8")
    optimizer = torch.optim.AdamW(trainable, lr=config["learning_rate"])

    def batch(row: dict) -> dict:
        user = [{"role": "user", "content": row["prompt"]}]
        prefix = tokenizer.apply_chat_template(user, tokenize=True, add_generation_prompt=True, enable_thinking=False)
        full = tokenizer.apply_chat_template(user + [{"role": "assistant", "content": row["response"]}],
                                              tokenize=True, enable_thinking=False)
        if full[:len(prefix)] != prefix or len(prefix) >= config["max_length"] - 1:
            raise ValueError("Plantilla o longitud incompatible: no quedan tokens de respuesta para entrenar.")
        if len(full) > config["max_length"]:
            raise ValueError("Ejemplo demasiado largo: reduce el texto, no trunques silenciosamente su respuesta.")
        ids = torch.tensor([full], device=device)
        labels = ids.clone()
        labels[:, :len(prefix)] = -100
        return {"input_ids": ids, "attention_mask": torch.ones_like(ids), "labels": labels}

    def training_loss(values: dict, *, is_code: bool = False):
        coefficient = config.get("base_kl_weight", 0)
        prefix_weight = config.get("code_prefix_weight", 1) if is_code else 1
        if coefficient == 0 and prefix_weight == 1:
            with autocast():
                loss = model(**values).loss
            return loss, {"cross_entropy": float(loss.detach()), "kl": 0.0}
        from lab.objectives import anchored_objective
        reference = None
        if coefficient:
            was_training = model.training
            try:
                model.eval()
                with model.disable_adapter(), torch.no_grad(), autocast():
                    reference = model(input_ids=values["input_ids"], attention_mask=values["attention_mask"]).logits
            finally:
                model.train(was_training)
        with autocast():
            logits = model(input_ids=values["input_ids"], attention_mask=values["attention_mask"]).logits
        return anchored_objective(logits, values["labels"], reference, prefix_weight=prefix_weight,
                                  prefix_tokens=config.get("code_prefix_tokens", 6), kl_weight=coefficient)

    for row in rows["train"] + rows["validation"]:
        batch(row)  # fail before taking any training step
    started = time.monotonic()
    # Worst configured sequence length, forward + backward + optimizer state.
    original = {k: v.detach().cpu().clone() for k, v in get_peft_model_state_dict(model).items()}
    cpu_rng = torch.get_rng_state()
    cuda_rng = torch.cuda.get_rng_state() if device == "cuda" else None
    probe_ids = torch.full((1, config["max_length"]), tokenizer.eos_token_id, device=device, dtype=torch.long)
    model.train()
    probe_loss, _ = training_loss({"input_ids": probe_ids, "attention_mask": torch.ones_like(probe_ids),
                                  "labels": probe_ids}, is_code=True)
    if not torch.isfinite(probe_loss):
        raise RuntimeError("La prueba de memoria produjo pérdida no finita.")
    scaler.scale(probe_loss).backward()
    scaler.step(optimizer)
    scaler.update()
    optimizer.zero_grad(set_to_none=True)
    set_peft_model_state_dict(model, original)
    optimizer.state.clear()
    torch.set_rng_state(cpu_rng)
    if cuda_rng is not None:
        torch.cuda.set_rng_state(cuda_rng)
        torch.cuda.synchronize()
    del original, probe_loss, probe_ids
    if device == "cuda":
        torch.cuda.empty_cache()
    scaler = torch.amp.GradScaler("cuda", enabled=device == "cuda" and dtype == torch.float16)
    # Initial free-memory requirements apply BEFORE loading weights. After
    # the worst-length probe, require operational reserve rather than 3 GiB
    # still unused on a 4 GiB card.
    operating_limits = {**config, "min_ram_free_gib": 1, "min_vram_free_gib": 0.25}
    post_probe = resource_report(output, operating_limits)
    post_probe["actual_probe_passed"] = True
    post_probe["cuda_peak_bytes"] = torch.cuda.max_memory_allocated() if device == "cuda" else None
    (output / "memory_probe.json").write_text(json.dumps(post_probe, indent=2), encoding="utf-8")
    if not post_probe["permitted"]:
        raise RuntimeError("La prueba real dejó recursos insuficientes; no se inicia el entrenamiento.")
    (output / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (output / "dataset.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    initial_digest = hashlib.sha256(b"".join(p.detach().cpu().float().numpy().tobytes() for p in trainable)).hexdigest()
    order = list(rows["train"])
    data_rng = random.Random(seed)
    seen = 0
    with (output / "metrics.jsonl").open("x", encoding="utf-8") as metrics:
        for step in range(config["steps"]):
            resources = resource_report(output, operating_limits)
            size = sum(p.stat().st_size for p in output.rglob("*") if p.is_file())
            if (not resources["permitted"] or size > config["max_output_gib"] * 2**30
                    or time.monotonic() - started > config["max_run_seconds"]):
                raise RuntimeError("Límite de recursos o duración durante entrenamiento.")
            model.train()
            train_loss = 0.0
            cross_entropy = kl_divergence = 0.0
            for micro in range(config["gradient_accumulation"]):
                if time.monotonic() - started > config["max_run_seconds"]:
                    raise RuntimeError("Tiempo máximo de entrenamiento alcanzado.")
                if seen % len(order) == 0:
                    data_rng.shuffle(order)
                row = order[seen % len(order)]
                seen += 1
                loss, objective = training_loss(batch(row), is_code=row["response"].lstrip().startswith("def "))
                if not torch.isfinite(loss):
                    raise ValueError("Pérdida no finita; candidato descartado.")
                scaler.scale(loss / config["gradient_accumulation"]).backward()
                train_loss += loss.item() / config["gradient_accumulation"]
                cross_entropy += objective["cross_entropy"] / config["gradient_accumulation"]
                kl_divergence += objective["kl"] / config["gradient_accumulation"]
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(trainable, 1.0, error_if_nonfinite=True)
            previous_scale = scaler.get_scale()
            scaler.step(optimizer)
            scaler.update()
            if scaler.get_scale() < previous_scale:
                raise RuntimeError("Overflow FP16; experimento detenido, no promover.")
            optimizer.zero_grad(set_to_none=True)
            model.eval()
            val_loss = None
            if (step + 1) % config.get("validation_every", 1) == 0 or step + 1 == config["steps"]:
                with torch.no_grad(), autocast():
                    val_loss = sum(model(**batch(row)).loss.item() for row in rows["validation"]) / len(rows["validation"])
            metric = {"step": step + 1, "train_loss": train_loss, "validation_loss": val_loss,
                      "train_cross_entropy": cross_entropy, "train_kl": kl_divergence,
                      "elapsed_seconds": time.monotonic() - started}
            metrics.write(json.dumps(metric) + "\n")
            metrics.flush()
            print(json.dumps(metric), flush=True)
            if (step + 1) % config.get("checkpoint_every", 2) == 0:
                model.save_pretrained(output / f"checkpoint-{step + 1}", safe_serialization=True)
    final_digest = hashlib.sha256(b"".join(p.detach().cpu().float().numpy().tobytes() for p in trainable)).hexdigest()
    if initial_digest == final_digest:
        raise RuntimeError("No se detectó cambio de pesos LoRA.")
    model.save_pretrained(output / "adapter", safe_serialization=True)
    tokenizer.save_pretrained(output / "adapter")
    (output / "result.json").write_text(json.dumps({"weights_changed": True, "initial_sha256": initial_digest,
         "final_sha256": final_digest, "steps": config["steps"], "promoted": False,
         "quality_improved": None, "requires_independent_evaluation": True,
         "device": device, "precision": precision, "seed": seed, "torch": torch.__version__,
         "trainable_parameters": sum(p.numel() for p in trainable), "trainable_tensors": len(trainable),
         "total_parameters": sum(p.numel() for p in model.parameters()), "examples_seen": seen,
         "training_seconds_including_probe": time.monotonic() - started,
         "dataset_version": manifest["version"], "base_model": config["base_model"], "revision": config["revision"]}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
