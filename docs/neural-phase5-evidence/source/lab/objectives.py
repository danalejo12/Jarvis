"""Optional response-prefix supervision and base-model KL preservation."""
from __future__ import annotations


def response_token_weights(labels: list[int], prefix_weight: float = 1, prefix_tokens: int = 6) -> list[float]:
    if not 1 <= prefix_weight <= 8 or not 1 <= prefix_tokens <= 16:
        raise ValueError("Response weighting outside conservative limits.")
    supervised = 0
    weights = []
    for label in labels:
        if label == -100:
            weights.append(0)
        else:
            supervised += 1
            weights.append(prefix_weight if supervised <= prefix_tokens else 1)
    return weights


def anchored_objective(logits, labels, reference_logits=None, *, prefix_weight: float = 1,
                       prefix_tokens: int = 6, kl_weight: float = 0):
    import torch
    import torch.nn.functional as functional
    response_token_weights([], prefix_weight, prefix_tokens)
    if not 0 <= kl_weight <= 0.5:
        raise ValueError("KL coefficient outside conservative limits.")
    if logits.shape[:2] != labels.shape or labels.shape[1] < 2:
        raise ValueError("Invalid causal-label shape.")
    shifted = logits[:, :-1].float()
    targets = labels[:, 1:].contiguous()
    mask = targets.ne(-100)
    if not mask.any():
        raise ValueError("No supervised response tokens.")
    positions = mask.long().cumsum(-1)
    weights = torch.where(positions.le(prefix_tokens), prefix_weight, 1.0) * mask
    per_token = functional.cross_entropy(shifted.reshape(-1, shifted.shape[-1]), targets.reshape(-1),
                                          reduction="none", ignore_index=-100).reshape(targets.shape)
    ce = (per_token * weights).sum() / weights.sum()
    kl = ce.new_zeros(())
    if kl_weight:
        if reference_logits is None or reference_logits.shape != logits.shape:
            raise ValueError("A matching frozen reference is required for KL.")
        reference_logp = functional.log_softmax(reference_logits[:, :-1].detach().float(), dim=-1)
        candidate_logp = functional.log_softmax(shifted, dim=-1)
        per_token_kl = functional.kl_div(candidate_logp, reference_logp, reduction="none", log_target=True).sum(-1)
        kl = ((per_token_kl * mask).sum() / mask.sum()).clamp_min(0)
    loss = ce + kl_weight * kl
    if not torch.isfinite(loss):
        raise ValueError("Non-finite anchored objective.")
    return loss, {"cross_entropy": float(ce.detach()), "kl": float(kl.detach())}
