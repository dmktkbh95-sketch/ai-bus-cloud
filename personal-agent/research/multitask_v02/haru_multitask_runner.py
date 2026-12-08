from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from disjoint_dataset import INTENT_VOCAB, SLOT_VOCAB
from split_protocol import build_splits, validate_splits, lr_multiplier, bio_spans


@dataclass
class Config:
    vocab_size: int = 256
    max_len: int = 128
    d_model: int = 128
    n_layers: int = 4
    n_heads: int = 4
    d_ff: int = 384
    dropout: float = 0.1
    n_intents: int = len(INTENT_VOCAB)
    n_slot_labels: int = len(SLOT_VOCAB)
    w_intent: float = 1.0
    w_slot: float = 1.0
    w_abstain: float = 1.0
    lr: float = 3e-4
    batch_size: int = 8
    epochs: int = 20
    warmup_ratio: float = 0.05
    weight_decay: float = 0.1
    grad_clip: float = 1.0
    seed: int = 42


class ByteTokenizer:
    def __init__(self, max_len: int) -> None:
        self.max_len = max_len

    def encode(self, text: str) -> List[int]:
        return list(text.encode("utf-8"))[: self.max_len]


class RMSNorm(nn.Module):
    def __init__(self, d: int, eps: float = 1e-6) -> None:
        super().__init__()
        self.eps = eps
        self.g = nn.Parameter(torch.ones(d))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.g * x / x.pow(2).mean(-1, keepdim=True).add(self.eps).sqrt()


class Block(nn.Module):
    def __init__(self, c: Config) -> None:
        super().__init__()
        self.n1 = RMSNorm(c.d_model)
        self.n2 = RMSNorm(c.d_model)
        self.qkv = nn.Linear(c.d_model, 3 * c.d_model, bias=False)
        self.o = nn.Linear(c.d_model, c.d_model, bias=False)
        self.w1 = nn.Linear(c.d_model, c.d_ff, bias=False)
        self.w3 = nn.Linear(c.d_model, c.d_ff, bias=False)
        self.w2 = nn.Linear(c.d_ff, c.d_model, bias=False)
        self.h = c.n_heads
        self.d = c.d_model
        self.drop = nn.Dropout(c.dropout)

    def forward(self, x: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        B, T, C = x.shape
        h = self.n1(x)
        q, k, v = self.qkv(h).chunk(3, dim=-1)
        q, k, v = [t.view(B, T, self.h, -1).transpose(1, 2) for t in (q, k, v)]
        attn = F.scaled_dot_product_attention(q, k, v, attn_mask=mask)
        attn = attn.transpose(1, 2).contiguous().view(B, T, C)
        x = x + self.drop(self.o(attn))
        h = self.n2(x)
        x = x + self.drop(self.w2(F.silu(self.w1(h)) * self.w3(h)))
        return x


class MultiTaskModel(nn.Module):
    def __init__(self, c: Config) -> None:
        super().__init__()
        self.c = c
        self.emb = nn.Embedding(c.vocab_size, c.d_model)
        self.blocks = nn.ModuleList([Block(c) for _ in range(c.n_layers)])
        self.norm = RMSNorm(c.d_model)
        self.head_intent = nn.Linear(c.d_model, c.n_intents)
        self.head_slot = nn.Linear(c.d_model, c.n_slot_labels)
        self.head_abstain = nn.Linear(c.d_model, 1)

    def forward(self, ids: torch.Tensor, attn_mask: torch.Tensor | None = None) -> Dict[str, torch.Tensor]:
        B, T = ids.shape
        if attn_mask is None:
            attn_mask = torch.ones(B, T, device=ids.device)
        x = self.emb(ids)
        causal = torch.full((T, T), float("-inf"), device=ids.device).triu(1)
        for blk in self.blocks:
            x = blk(x, causal)
        x = self.norm(x)
        m = attn_mask.unsqueeze(-1).float()
        pooled = (x * m).sum(1) / m.sum(1).clamp(min=1.0)
        return {
            "intent": self.head_intent(pooled),
            "slot": self.head_slot(x),
            "abstain": self.head_abstain(pooled).squeeze(-1),
        }


class MTDataset(Dataset):
    def __init__(self, rows: list[dict], tok: ByteTokenizer) -> None:
        self.rows = rows
        self.tok = tok

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict:
        r = self.rows[i]
        ids = self.tok.encode(r["text"])
        slot = r["slots"][: len(ids)]
        slot = slot + [0] * (len(ids) - len(slot))
        return {
            "ids": ids,
            "slots": slot,
            "intent": r["intent"],
            "answerable": int(r["answerable"]),
        }


def collate(batch: list[dict], pad_id: int = 0, pad_slot: int = -100) -> Dict[str, torch.Tensor]:
    T = max(len(b["ids"]) for b in batch)
    out: Dict[str, list] = {"ids": [], "attn": [], "slots": [], "intent": [], "answerable": []}
    for b in batch:
        n = len(b["ids"])
        pad = T - n
        out["ids"].append(b["ids"] + [pad_id] * pad)
        out["attn"].append([1] * n + [0] * pad)
        out["slots"].append(b["slots"] + [pad_slot] * pad)
        out["intent"].append(b["intent"])
        out["answerable"].append(b["answerable"])
    return {k: torch.tensor(v) for k, v in out.items()}


def evaluate(model: MultiTaskModel, loader: DataLoader, device: torch.device) -> Dict[str, float]:
    model.eval()
    tot = {"i": 0, "s": 0, "s_tok": 0, "a": 0, "n": 0, "tp": 0, "pred": 0, "gold": 0, "wrong_answerable": 0, "unanswerable": 0}
    with torch.no_grad():
        for batch in loader:
            ids = batch["ids"].to(device)
            attn = batch["attn"].to(device)
            out = model(ids, attn)
            i_hat = out["intent"].argmax(-1).cpu()
            s_hat = out["slot"].argmax(-1).cpu()
            a_hat = (out["abstain"].sigmoid() > 0.5).long().cpu()
            mask = batch["slots"] != -100
            tot["i"] += int((i_hat == batch["intent"]).sum().item())
            tot["s_tok"] += int(mask.sum().item())
            tot["s"] += int(((s_hat == batch["slots"]) & mask).sum().item())
            tot["a"] += int((a_hat == batch["answerable"]).sum().item())
            tot["n"] += int(len(batch["intent"]))
            should_decline = batch["answerable"] == 0
            tot["unanswerable"] += int(should_decline.sum().item())
            tot["wrong_answerable"] += int(((a_hat == 1) & should_decline).sum().item())
            for yhat, y, valid in zip(s_hat, batch["slots"], mask):
                pred = bio_spans(yhat[valid].tolist())
                gold = bio_spans(y[valid].tolist())
                tot["tp"] += len(pred & gold)
                tot["pred"] += len(pred)
                tot["gold"] += len(gold)
    return {
        "intent_acc": round(tot["i"] / max(tot["n"], 1), 4),
        "slot_byte_acc_including_O": round(tot["s"] / max(tot["s_tok"], 1), 4),
        "slot_span_f1": round(2 * tot["tp"] / max(tot["pred"] + tot["gold"], 1), 4),
        "answerability_accuracy_at_0_5": round(tot["a"] / max(tot["n"], 1), 4),
        "false_answerable": tot["wrong_answerable"],
        "unanswerable_total": tot["unanswerable"],
    }


def run_experiment(c: Config | None = None, out_dir: str = "artifacts") -> Dict[str, object]:
    cfg = c or Config()
    torch.manual_seed(cfg.seed)
    random.seed(cfg.seed)
    device = torch.device("cpu")

    splits = build_splits()
    split_report = validate_splits(splits, max_bytes=cfg.max_len)
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    tok = ByteTokenizer(cfg.max_len)
    def loader(fold, shuffle=False):
        return DataLoader(MTDataset(splits[fold], tok), batch_size=cfg.batch_size,
                          shuffle=shuffle, collate_fn=collate)
    dl_tr = loader("train", True)
    dl_va = loader("val")
    dl_te = loader("test")

    model = MultiTaskModel(cfg).to(device)
    param_count = sum(p.numel() for p in model.parameters())
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay, betas=(0.9, 0.95))
    steps_per_ep = max(1, len(dl_tr))
    total_steps = steps_per_ep * cfg.epochs
    warm = max(1, int(total_steps * cfg.warmup_ratio))

    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: lr_multiplier(s, total_steps, warm))
    lr_trace = []

    last_loss = 0.0
    for _ in range(cfg.epochs):
        model.train()
        running = 0.0
        nb = 0
        for batch in dl_tr:
            ids = batch["ids"].to(device)
            attn = batch["attn"].to(device)
            out = model(ids, attn)
            li = F.cross_entropy(out["intent"], batch["intent"].to(device))
            ls = F.cross_entropy(out["slot"].transpose(1, 2), batch["slots"].to(device), ignore_index=-100)
            la = F.binary_cross_entropy_with_logits(out["abstain"], batch["answerable"].float().to(device))
            loss = cfg.w_intent * li + cfg.w_slot * ls + cfg.w_abstain * la
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), cfg.grad_clip)
            lr_trace.append(float(opt.param_groups[0]['lr']))
            opt.step()
            sched.step()
            running += float(loss.item())
            nb += 1
        last_loss = round(running / max(nb, 1), 4)

    va_m = evaluate(model, dl_va, device)
    te_m = evaluate(model, dl_te, device)

    report = {
        "status": "SYNTHETIC_SKELETON_DISJOINT_ONLY",
        "params": param_count,
        "split": split_report,
        "optimizer_lr_min": min(lr_trace),
        "optimizer_lr_peak": max(lr_trace),
        "optimizer_learning_rates": lr_trace,
        "final_train_loss": last_loss,
        "val_metrics": va_m,
        "test_metrics_disjoint": te_m,
        "config": asdict(cfg),
    }
    (out_path / "disjoint_baseline_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print("DISJOINT_MT_V01_PASS", json.dumps(run_experiment(), ensure_ascii=False))
