#!/usr/bin/env python3
"""Tower C: Personal 12-Year Session Item2Vec (Skip-Gram with Negative Sampling on M1 MPS/CPU).

Trains dense 64-D artist & album embeddings directly from Finn's 12-year 30-minute
listening sessions (188,472 deduplicated listens) so we capture WHICH artists/albums
Finn naturally transitions between in the same mood/context.

Pure PyTorch SGNS (no gensim dependency conflicts on Python 3.12 arm64!), trains in ~5–10s on M1!
"""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import torch
import torch.nn as nn
import torch.nn.functional as F
from rich.console import Console

console = Console()

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "sonic_lake.duckdb"
ML_DIR = ROOT / "data" / "ml"
OUT_PATH = ML_DIR / "tower_c_item2vec.parquet"


class SGNS(nn.Module):
    def __init__(self, vocab_size: int, dim: int = 64) -> None:
        super().__init__()
        self.in_emb = nn.Embedding(vocab_size, dim)
        self.out_emb = nn.Embedding(vocab_size, dim)
        nn.init.uniform_(self.in_emb.weight, -0.5 / dim, 0.5 / dim)
        nn.init.zeros_(self.out_emb.weight)

    def forward(self, centers: torch.Tensor, pos: torch.Tensor, negs: torch.Tensor) -> torch.Tensor:
        v = self.in_emb(centers)            # [B, D]
        u_pos = self.out_emb(pos)           # [B, D]
        u_neg = self.out_emb(negs)          # [B, K, D]
        pos_score = (v * u_pos).sum(dim=1)
        neg_score = torch.bmm(u_neg, v.unsqueeze(2)).squeeze(2)
        loss = -F.logsigmoid(pos_score).mean() - F.logsigmoid(-neg_score).sum(dim=1).mean()
        return loss


def load_sessions(con: duckdb.DuckDBPyConnection, max_year: int | None = None, min_count: int = 4) -> tuple[list[list[str]], dict[str, str]]:
    """Extract consecutive artist transitions inside each 30-min listening session (collapsing same-artist runs)."""
    yr_clause = f"and listen_year <= {int(max_year)}" if max_year else ""
    rows = con.execute(f"""
        select session_id, artist_norm, artist
        from main_silver.int_listening_sessions
        where artist_norm is not null and artist_norm != '' {yr_clause}
        order by session_id, session_pos
    """).fetchall()

    sessions: list[list[str]] = []
    labels: dict[str, str] = {}
    cur_sid = None
    cur_seq: list[str] = []

    for sid, anorm, aname in rows:
        labels.setdefault(anorm, aname)
        if sid != cur_sid:
            if len(cur_seq) >= 2:
                sessions.append(cur_seq)
            cur_sid = sid
            cur_seq = [anorm]
        else:
            # Collapse back-to-back tracks by same artist so sessions represent artist-to-artist flow!
            if not cur_seq or cur_seq[-1] != anorm:
                cur_seq.append(anorm)
    if len(cur_seq) >= 2:
        sessions.append(cur_seq)

    counts = Counter(a for seq in sessions for a in seq)
    valid = {a for a, c in counts.items() if c >= min_count}
    filtered = [[a for a in seq if a in valid] for seq in sessions]
    filtered = [seq for seq in filtered if len(seq) >= 2]
    return filtered, labels


def train_item2vec(
    sessions: list[list[str]],
    dim: int = 64,
    window: int = 4,
    epochs: int = 12,
    neg_k: int = 5,
    batch_size: int = 2048,
    seed: int = 42,
) -> tuple[list[str], np.ndarray]:
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)

    counts = Counter(a for seq in sessions for a in seq)
    vocab = [a for a, _ in counts.most_common()]
    a2i = {a: i for i, a in enumerate(vocab)}

    # Build positive (center, context) pairs
    centers_list: list[int] = []
    pos_list: list[int] = []
    for seq in sessions:
        idxs = [a2i[a] for a in seq]
        n = len(idxs)
        for i in range(n):
            c = idxs[i]
            lo = max(0, i - window)
            hi = min(n, i + window + 1)
            for j in range(lo, hi):
                if i != j and idxs[j] != c:
                    centers_list.append(c)
                    pos_list.append(idxs[j])

    centers_arr = np.array(centers_list, dtype=np.int64)
    pos_arr = np.array(pos_list, dtype=np.int64)
    n_pairs = len(centers_arr)
    console.print(f"  Training Item2Vec: vocab={len(vocab):,} artists | sessions={len(sessions):,} | pairs={n_pairs:,}")

    # Unigram^0.75 negative sampling distribution
    freqs = np.array([counts[a] for a in vocab], dtype=np.float64)
    probs = freqs ** 0.75
    probs /= probs.sum()

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    model = SGNS(len(vocab), dim=dim).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=0.015)

    for ep in range(1, epochs + 1):
        perm = rng.permutation(n_pairs)
        total_loss = 0.0
        steps = 0
        for start in range(0, n_pairs, batch_size):
            sl = perm[start : start + batch_size]
            b = len(sl)
            c_t = torch.from_numpy(centers_arr[sl]).to(device)
            p_t = torch.from_numpy(pos_arr[sl]).to(device)
            neg_np = rng.choice(len(vocab), size=(b, neg_k), p=probs)
            n_t = torch.from_numpy(neg_np).to(device)

            opt.zero_grad()
            loss = model(c_t, p_t, n_t)
            loss.backward()
            opt.step()
            total_loss += float(loss.item())
            steps += 1
        if ep in (1, epochs // 2, epochs):
            console.print(f"    epoch {ep:>2d}/{epochs} | loss={total_loss / max(steps, 1):.4f} ({device.type})")

    emb = model.in_emb.weight.detach().cpu().numpy().astype(np.float32)
    # L2 normalize for instant cosine similarity via dot product
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    emb = emb / np.maximum(norms, 1e-8)
    return vocab, emb


def main() -> None:
    parser = argparse.ArgumentParser(description="Tower C: Train 12-Year Session Item2Vec on M1")
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--epochs", type=int, default=14)
    parser.add_argument("--min-count", type=int, default=4)
    parser.add_argument("--max-year", type=int, default=None)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args()

    ML_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    sessions, labels = load_sessions(con, max_year=args.max_year, min_count=args.min_count)
    con.close()

    vocab, emb = train_item2vec(sessions, dim=args.dim, epochs=args.epochs)
    rows = [
        {"artist_norm": a, "artist_label": labels.get(a, a), "vec": emb[i].tolist()}
        for i, a in enumerate(vocab)
    ]
    pq.write_table(pa.Table.from_pylist(rows), args.out, compression="zstd")
    console.print(f"[green]✓[/green] Saved [bold]{len(rows):,}[/bold] {args.dim}-D Session Item2Vec artist vectors -> {args.out}")

    # Sanity-check neighbors for 3 signature Finn artists!
    v2i = {a: i for i, a in enumerate(vocab)}
    for seed in ("the saddest landscape", "foxing", "wishy"):
        if seed in v2i:
            sims = emb @ emb[v2i[seed]]
            top_idx = np.argsort(-sims)[1:7]
            nbrs = ", ".join(f"{labels.get(vocab[j], vocab[j])} ({sims[j]:.2f})" for j in top_idx)
            console.print(f"  [cyan]{labels.get(seed, seed)}[/cyan] session neighbors: {nbrs}")


if __name__ == "__main__":
    main()
