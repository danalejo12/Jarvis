"""Edición local de fotografías y edición generativa opcional, con permiso."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import hashlib
import math
import os
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.file_policy import FileAccessPolicy


def _local_ai_only() -> bool:
    return (
        os.getenv("LLM_PROVIDER", "").strip().lower() == "ollama"
        and os.getenv("OLLAMA_ALLOW_EXTERNAL_FALLBACK", "false").strip().lower() != "true"
    )


def image_ai_configured() -> bool:
    """A stale API key never enables remote images in a local-only runtime."""
    return not _local_ai_only() and bool(os.getenv("OPENAI_API_KEY"))


class EditarImagenTool(Tool):
    name = "editar_imagen"
    description = "Edita fotos: tamaño con Lanczos, giro bicúbico, recorte y ajustes de brillo, contraste, exposición, saturación, nitidez y temperatura; o edición generativa con IA de alta calidad, máscara opcional y tamaño elegido. Conserva el original, transparencia y perfil de color en ajustes locales; guarda PNG y receta verificable. IA requiere OpenAI y aprobación por transferencia y costo."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "ruta": {"type": "string"},
            "operacion": {"type": "string", "enum": ["redimensionar", "rotar", "recortar", "ajustar", "ia"]},
            "ancho": {"type": "integer"}, "alto": {"type": "integer"},
            "grados": {"type": "number"},
            "recorte": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4, "description": "[izquierda, arriba, derecha, abajo] en píxeles"},
            "brillo": {"type": "number", "description": "0.1 a 3; default 1"},
            "contraste": {"type": "number", "description": "0.1 a 3; default 1"},
            "exposicion": {"type": "number", "minimum": -3, "maximum": 3, "description": "Pasos EV para ajustes locales."},
            "saturacion": {"type": "number", "minimum": 0, "maximum": 3},
            "nitidez": {"type": "number", "minimum": 0, "maximum": 3},
            "temperatura": {"type": "number", "minimum": -100, "maximum": 100},
            "prompt": {"type": "string", "description": "Instrucción de edición generativa"},
            "mascara": {"type": "string", "description": "PNG con canal alfa, mismo tamaño que la foto. Áreas transparentes indican dónde editar con IA."},
            "calidad": {"type": "string", "enum": ["low", "medium", "high"], "description": "Default high para IA."},
            "tamano": {"type": "string", "enum": ["auto", "1024x1024", "1536x1024", "1024x1536", "2048x2048", "3840x2160", "2160x3840"]},
        },
        "required": ["ruta", "operacion"],
    }

    def __init__(self, policy: FileAccessPolicy, workspace: Path) -> None:
        self._policy = policy
        self._workspace = workspace

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        return RiskLevel.HIGH if parameters.get("operacion") == "ia" else RiskLevel.MEDIUM

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        details = f"Imagen: {parameters.get('ruta')}\nOperación: {parameters.get('operacion')}\nSe conserva el original y se crea un PNG nuevo."
        if parameters.get("operacion") == "ia":
            details += "\nLa foto y el prompt se enviarán a OpenAI. Puede generar cargos de API; no se ejecuta sin aprobación.\nPrompt: " + str(parameters.get("prompt", ""))
            details += f"\nCalidad: {parameters.get('calidad', 'high')}\nTamaño: {parameters.get('tamano', 'auto')}\nMáscara: {parameters.get('mascara', 'ninguna')}"
        return details

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            source = self._policy.resolve(str(kwargs.get("ruta", "")))
            if not source.is_file() or source.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("Imagen inexistente o superior a 20 MB.")
            # Validar imagen antes de cualquier transferencia o escritura.
            await asyncio.to_thread(self._validate, source)
            destination = self._policy.resolve(str(self._workspace / "imagenes" / f"editada-{uuid.uuid4().hex}.png"))
            operation = kwargs.get("operacion")
            if operation == "ia":
                if _local_ai_only():
                    return ToolResult(False, error="La edición generativa remota está desactivada en el modo de IA local. Puedes redimensionar, recortar, rotar y ajustar imágenes localmente.")
                if not os.getenv("OPENAI_API_KEY"):
                    return ToolResult(False, error="La edición con IA requiere OPENAI_API_KEY y acceso a un modelo de imágenes. Puedes usar las operaciones locales sin ese servicio.")
                prompt = str(kwargs.get("prompt", "")).strip()
                if not prompt or len(prompt) > 8000:
                    raise ValueError("Se requiere un prompt de 1 a 8000 caracteres.")
                quality, size = kwargs.get("calidad", "high"), kwargs.get("tamano", "auto")
                if quality not in {"low", "medium", "high"} or size not in self.input_schema["properties"]["tamano"]["enum"]:
                    raise ValueError("Calidad o tamaño de IA inválido.")
                model = os.getenv("IMAGE_EDIT_MODEL", "gpt-image-2.5-sunburst")
                extra: dict[str, Any] = {"quality": quality, "output_format": "png"}
                if model in {"gpt-image-1", "gpt-image-1.5"}:
                    extra["input_fidelity"] = "high"
                    if size not in {"auto", "1024x1024", "1536x1024", "1024x1536"}:
                        raise ValueError("El modelo configurado admite hasta 1536x1024/1024x1536; elige un tamaño compatible.")
                mask_data = None
                if kwargs.get("mascara"):
                    mask_path = self._policy.resolve(str(kwargs["mascara"]))
                    if not mask_path.is_file() or mask_path.stat().st_size > 20 * 1024 * 1024:
                        raise ValueError("Máscara inexistente o demasiado grande.")
                    with Image.open(source) as original, Image.open(mask_path) as mask:
                        if mask.format != "PNG" or "A" not in mask.getbands() or mask.size != original.size:
                            raise ValueError("La máscara debe ser PNG con alfa y dimensiones iguales al original.")
                        mask.verify()
                    mask_data = mask_path.read_bytes()
                    extra["mask"] = ("mask.png", mask_data, "image/png")
                from openai import AsyncOpenAI
                async with AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=180, max_retries=0) as client:
                    with source.open("rb") as image:
                        result = await client.images.edit(model=model, image=image, prompt=prompt, n=1, size=size, **extra)
                if not result.data or not result.data[0].b64_json:
                    raise ValueError("El proveedor no devolvió una imagen.")
                data = base64.b64decode(result.data[0].b64_json, validate=True)
                if len(data) > 20 * 1024 * 1024:
                    raise ValueError("La imagen generada supera 20 MB.")
                await asyncio.to_thread(self._save_bytes, data, destination)
            else:
                await asyncio.to_thread(self._edit_local, source, destination, kwargs)
            recipe = {"original_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                      "resultado_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
                      "operacion": operation,
                      "parametros": {key: value for key, value in kwargs.items()
                                     if key in self.input_schema["properties"] and key not in {"ruta", "prompt", "mascara"}}}
            if operation == "ia":
                recipe.update({"modelo": model, "calidad": quality, "tamano": size})
            destination.with_suffix(".json").write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding="utf-8")
            return ToolResult(True, output=f"Original conservado, sin cambios.\nImagen editada: {destination}")
        except (ValueError, OSError) as exc:
            return ToolResult(False, error=str(exc))
        except Exception as exc:
            return ToolResult(False, error=f"No se pudo completar la edición ({type(exc).__name__}). Verifica permisos, conexión, cuota y modelo configurado; no se generó un resultado válido.")

    @staticmethod
    def _validate(source: Path) -> None:
        with Image.open(source) as image:
            if image.format not in {"PNG", "JPEG", "WEBP", "GIF"} or image.width * image.height > 25_000_000:
                raise ValueError("Formato o tamaño de imagen no permitido.")
            image.verify()

    @staticmethod
    def _save_bytes(data: bytes, destination: Path) -> None:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 25_000_000:
                raise ValueError("Imagen demasiado grande.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            image.convert("RGBA").save(destination, format="PNG")

    @staticmethod
    def _edit_local(source: Path, destination: Path, parameters: dict[str, Any]) -> None:
        with Image.open(source) as original:
            image = ImageOps.exif_transpose(original).convert("RGBA")
            profile = original.info.get("icc_profile")
            operation = parameters.get("operacion")
            if operation == "redimensionar":
                width = int(parameters.get("ancho", image.width))
                height = int(parameters.get("alto", round(image.height * width / image.width)))
                if not 1 <= width <= 8192 or not 1 <= height <= 8192 or width * height > 25_000_000:
                    raise ValueError("Dimensiones fuera del límite de 25 millones de píxeles.")
                image = image.resize((width, height), Image.Resampling.LANCZOS)
            elif operation == "rotar":
                angle = float(parameters.get("grados", 90))
                if not math.isfinite(angle):
                    raise ValueError("Ángulo inválido.")
                image = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
            elif operation == "recortar":
                box = tuple(int(v) for v in parameters.get("recorte", []))
                if len(box) != 4 or not (0 <= box[0] < box[2] <= image.width and 0 <= box[1] < box[3] <= image.height):
                    raise ValueError("Recorte inválido o fuera de la imagen.")
                image = image.crop(box)
            elif operation == "ajustar":
                brightness, contrast = float(parameters.get("brillo", 1)), float(parameters.get("contraste", 1))
                if not 0.1 <= brightness <= 3 or not 0.1 <= contrast <= 3:
                    raise ValueError("Brillo y contraste deben estar entre 0.1 y 3.")
                image = ImageEnhance.Brightness(image).enhance(brightness)
                image = ImageEnhance.Contrast(image).enhance(contrast)
                exposure = float(parameters.get("exposicion", 0))
                saturation = float(parameters.get("saturacion", 1))
                sharpness = float(parameters.get("nitidez", 1))
                temperature = float(parameters.get("temperatura", 0))
                if not (-3 <= exposure <= 3 and 0 <= saturation <= 3 and 0 <= sharpness <= 3 and -100 <= temperature <= 100):
                    raise ValueError("Exposición, saturación, nitidez o temperatura fuera de rango.")
                alpha = image.getchannel("A")
                rgb = image.convert("RGB")
                if exposure:
                    rgb = rgb.point([min(255, round(v * 2 ** exposure)) for v in range(256)] * 3)
                if temperature:
                    red, green, blue = rgb.split()
                    shift = round(temperature * 0.3)
                    red = red.point([max(0, min(255, v + shift)) for v in range(256)])
                    blue = blue.point([max(0, min(255, v - shift)) for v in range(256)])
                    rgb = Image.merge("RGB", (red, green, blue))
                rgb = ImageEnhance.Color(rgb).enhance(saturation)
                rgb = ImageEnhance.Sharpness(rgb).enhance(sharpness)
                image = rgb.convert("RGBA")
                image.putalpha(alpha)
            else:
                raise ValueError("Operación de edición no soportada.")
            if image.width * image.height > 25_000_000:
                raise ValueError("Imagen editada demasiado grande.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            image.save(destination, format="PNG", icc_profile=profile)
