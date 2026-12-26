# Estimate: pretrained EO models on the Italian floods

Issue [#32](https://github.com/agent-engineering-studio/copernicus-ems/issues/32),
part of [limen#713](https://github.com/agent-engineering-studio/limen/issues/713).
Written 11 December 2026.

!!! warning "A study, not a purchase order"
    Nothing here has been run on a real model. No model was downloaded, no GPU
    rented, no processing unit (PU) spent. The throughputs below are
    **assumptions** derived from parameter counts; the first step of the plan
    measures them. This page authorises **no purchase**: every PU and every
    paid GPU hour needs its own go-ahead.

**Update, 26 December 2026.** The frozen probe was run: NO-GO, see
[the results](terramind-frozen-results.md). By the plan below, fine-tuning stays NO-GO.

**The question.** Does a pretrained Earth-observation (EO) model find the
water the radar thresholds of the notebooks miss, and what would finding out
cost?

**The answer, in short.**

| Step | Where | Cost | Verdict |
|---|---|---|---|
| Frozen encoder, embeddings once, a linear probe | CPU, this machine | 0 PU, 0 €, minutes to an hour | **GO**, as a measurement, once a one-off model download (hundreds of MB to ~1.3 GB) is approved |
| Fine-tuning (encoder trained) | rented or free GPU | 0 PU, ~$3–7 rented on 40 m data | **NO-GO now**: only if the frozen probe shows a signal across folds |
| Finer grid (20 m, 10 m) | CDSE + GPU | 749 / 2994 PU | **NO-GO now**: only after the 40 m gate |

## What we have

All of it is in the data directory of the notebooks, already paid for
(about 187 PU, [notebooks/README.md](https://github.com/agent-engineering-studio/copernicus-ems/blob/main/notebooks/README.md)):

- **Labels.** Every Italian flood mapped by Copernicus EMS since 2023 with a
  close Sentinel-1 pass: 8 activations (EMSR659, 664, 705, 762, 795, 800,
  843, 855), 24 maps, tri-state rasters from `copernicus_ems.ml.rasterize`
  (flooded, dry, not observed).
- **Images.** 23 Sentinel-1 images at 40 m plus a pre-event pass of the same
  relative orbit for each pair (`pairs --reference`): chips with five bands,
  `VV, VH, VV_pre, VH_pre, dataMask`, in **linear power**
  (`GAMMA0_ELLIPSOID`).
- **Chips.** 404 chips of 128 px; about 1 % of observed pixels flooded.
- **The split that matters.** 8 of the 24 maps were drawn on the *same*
  Sentinel-1 image the detectors see (`made_from` lists Sentinel-1): those
  scores partly measure agreement with the analyst's reading of the same
  pixels. Only the other 16, the **independent** labels, are a test. EMSR664
  holds about 85 % of the independent flood.
- **The baseline to beat** (notebook 07, leave one activation out, any map of
  the radar image, independent labels): **CSI 0.228, POD 0.309, FAR 0.535,
  bias 0.66**. Its POD is low: a useful model must find more water without
  raising FAR.
- **Where the files are.** The `ems-data` artifact of workflow run
  41853533004 (about 175 MB). GitHub keeps it 90 days, until about
  **2 February 2027**; after that, rebuilding it costs the ~187 PU again
  unless the Actions cache still holds it.

## Which model

| Model | Sentinel-1? | Size | Native input | Licence |
|---|---|---|---|---|
| [TerraMind 1.0](https://huggingface.co/ibm-esa-geospatial/TerraMind-1.0-base) tiny / small / base / large | yes, `S1GRD` and `S1RTC` | tiny ~5 M, small ~20 M (secondary source); base: 768-wide tokens, ViT-B class, ~86 M (inferred, not on the card) | 10 m, 224 px in the examples, 16 px patches, pretrained on ~9 M samples of 264 px ([paper](https://arxiv.org/html/2504.11171v4)) | Apache-2.0 ([card](https://huggingface.co/ibm-esa-geospatial/TerraMind-1.0-tiny)) |
| [Clay v1.5](https://clay-foundation.github.io/model/release-notes/specification.html) | yes, 2 bands | encoder 311 M (~1.25 GB on disk), 632 M with decoder and teacher | 256 px, 8 px patches | Apache-2.0, code and weights ([HF](https://huggingface.co/made-with-clay/Clay)) |
| [Prithvi-EO-2.0](https://huggingface.co/ibm-nasa-geospatial/Prithvi-EO-2.0-300M) | **no**: six optical HLS bands | 300 M / 600 M | HLS, 30 m | Apache-2.0 |

Prithvi is out for these chips: it needs cloud-free optical images near each
flood, and clouds already ruled out EMSR762 in notebook 06. **TerraMind is
first choice**, the base model for the measurement and tiny/small for
anything trained on CPU. Clay is the fallback; I found no published
Sentinel-1 flood segmentation for it.

**Is a frozen encoder a fair test?** Yes, and it is the published protocol.
The TerraMind paper reports PANGAEA results "with a frozen encoder and an
UperNet head": base model, Sen1Floods11, Sentinel-1 alone, **mIoU 80.39**
(Table 7); with TiM tuning, Sentinel-1 water IoU **68.00** (Table 8). Neither
number compares with our 0.228: 10 m, a different label set, all surface
water, random rather than leave-one-flood-out splits.

The licences allow all of this, commercial use included; the data carry
their own credits (EMS products © European Union, Copernicus Emergency
Management Service; Sentinel-1 is Copernicus open data). TerraTorch's licence
was not checked here.

## Compute, memory and cost

Assumptions, stated once so they can be replaced by measurements:

- A ViT forward pass costs about **2 × parameters × tokens** FLOP (attention
  is small at 196 tokens). TerraMind base: 2 × 86 M × 196 ≈ **34 GFLOP per
  chip**. Clay v1.5 at 256 px, patch 8 (1024 tokens): 2 × 311 M × 1024 ≈
  **640 GFLOP**.
- A training step costs about **3 ×** a forward pass (forward + backward).
- A CPU delivers **100–300 GFLOP/s** in float32 PyTorch, a server or a recent
  laptop. Not measured.
- GPUs as in the issue: **20 images/s on a T4, 60 on an RTX 4090**,
  for a training step of the base model, 16-bit. Not measured.
- Chips at 40 m are resampled from 128 to 224 px; each token then covers
  about 9 × 9 pixels of 40 m, **~370 m on a side**.

### Frozen encoder: embeddings once, on CPU

| Model | Forward passes | Time on CPU | Memory | Download |
|---|---:|---:|---:|---|
| TerraMind base, 40 m | 404 chips × 2 (event, pre-event) = 808 | **1.5–5 min** | weights 0.35 GB fp32, < 1 GB in all | ~0.35 GB (from 86 M × 4 B; file size not checked) |
| TerraMind base, 10 m (~2100 chips) | ~4200 | 8–24 min | the same | the same |
| Clay v1.5 encoder, 40 m | 808 | 30–90 min | ~1.3 GB weights, ~2–3 GB in all | ~1.25 GB |

Embeddings at four depths for an UperNet-style head take
4 × 196 × 768 × 4 B ≈ 2.4 MB per chip, **about 1 GB for the 404 chips**:
they fit on disk and in memory, so a small head can then be trained on
cached features, on CPU, with no GPU and no new pass through the encoder.
That is still training, of a head of thousands to a few million parameters,
not of the encoder; a linear probe like the one below is the minimum.

### Fine-tuning: the encoder trained

The issue's plan: 8 folds × 100 epochs × 3 variants × ~350 training chips ≈
**840,000 image-steps**, no early stopping.

| Where | Model | Throughput | Time | Cost |
|---|---|---:|---:|---|
| CPU | TerraMind base | 100 GFLOP per step at 100–300 GFLOP/s: 1–3 steps/s | **80–240 h** | impractical |
| CPU | TerraMind tiny (~5 M) | ~17 × cheaper than base | **5–14 h** | 0 €, possible overnight |
| T4-class GPU, free tier | TerraMind base | 20 img/s | ~12 h | 0 € on [Kaggle](https://aicreditmart.com/ai-credits-providers/kaggle-free-gpu-tpu-30-hours-week-access-guide-2026/) (~30 GPU h a week, sessions of 9–12 h: secondary sources that disagree, not checked against Kaggle's own pages) |
| RTX 4090, rented | TerraMind base | 60 img/s | ~4 h | $1.4–3.6 at [RunPod](https://www.runpod.io/pricing) ($0.34/h community, $0.89/h secure, December 2026); **~$3–7** with twice the time for failed runs |
| 20 m data | base | | ~5 h on a 4090 | 749 PU + ~$2–5 |
| 10 m data | base | | ~20 h on a 4090 | 2994 PU + ~$7–18 |

PU are the dry-run estimates of `pairs --reference` from the issue, against a
quota of 10,000 PU a month. Fine-tuning memory: weights, gradients and two
Adam moments are about 4 × 0.35 GB ≈ 1.4 GB plus activations; batch 8 at
16 bit fits a 16 GB T4.

Engineering: 2–4 days (loader, config, folds, notebook) for fine-tuning; about
one day for the frozen probe, since the harness below already exists.

## The harness: offline, no model

[`benchmarks/frozen_probe.py`](https://github.com/agent-engineering-studio/copernicus-ems/blob/main/benchmarks/frozen_probe.py)
fixes the protocol before any model is downloaded, so the run cannot be tuned
after the fact:

- `Embedder`: any callable with a `patch` that maps `(N, C, H, W)` images to
  `(N, H/patch, W/patch, D)` patch embeddings. A TerraMind wrapper satisfies it
  in the notebook; the library does not import torch.
- `BandStatsEmbedder`: the stub, the mean and spread of each band per patch.
  It stands in for the encoder in the tests and is the floor a real encoder
  must clear on the same folds.
- `leave_one_activation_out`: a closed-form ridge regression from patch
  embeddings to the flooded share of the observed pixels, trained on every
  other activation, scored inside the observation mask with the
  `copernicus_ems.ml.Scores` contingency table, independent and same-image
  labels apart.
- `gate`: **GO** only when the pooled independent CSI beats 0.228 by a margin
  (0.05 by default) **and** at least half of the folds with independent flood
  beat 0.228, so EMSR664 cannot carry it alone; **not-measured** when no fold
  has independent flood, never a zero.

```bash
uv run pytest tests/test_frozen_probe.py   # synthetic chips, no network
```

What the tests show: dark synthetic water passes the gate, uninformative
embeddings fail it, one good fold among bad ones fails it. What they do not
show: anything about TerraMind or the real floods.

A patch-level probe predicts at the resolution of a token (~370 m at 40 m),
coarser than the threshold baseline's pixels. It answers *do the embeddings
carry the flood?*, not *is this a better flood map?*. If it passes, the next
step is a head on cached multi-depth features, then, only then, fine-tuning.

## Plan, with a stop at each gate

1. **Measure on CPU (0 PU, 0 €).** Download TerraMind base once (needs a
   go-ahead), embed the 404 chips and their pre-event passes, run the probe
   and the stub on the same folds. Replace the assumed CPU throughput with the
   measured one.
2. **Gate 1.** Continue only if the probe beats the stub clearly and moves
   toward 0.228 across folds. A probe below the stub is a NO-GO for the model
   on these data.
3. **Head on cached features (CPU).** Same folds, same gate as `gate()`:
   independent CSI ≥ 0.278 and half the folds above 0.228.
4. **Fine-tuning, free tier first.** Only after gate 3, one fold for a few
   epochs to measure the GPU throughput, then the plan of the issue.
5. **Finer grid.** 20 m (749 PU) only if 40 m passes; 10 m only if 20 m shows
   resolution matters.

## Risks

- **Scale.** TerraMind learned at 10 m; at 40 m a patch covers 16 times the
  ground. A poor result at 40 m does not rule the model out (step 5 exists for
  that), and a good one is not yet a map.
- **Backscatter units.** Our chips are linear `GAMMA0_ELLIPSOID`; TerraMind's
  `S1GRD` statistics are in dB from its own GRD processing. Convert to dB and
  compare the distributions before embedding.
- **The pre-event pass.** `S1GRD` is two bands. An `Embedder` wrapper can embed
  both passes and concatenate them for the probe; fine-tuning needs a design
  choice (for example two passes through the encoder).
- **Little data.** About 400 chips, ~1 % flooded, one flood dominant. A
  linear probe has few parameters; a fine-tuned encoder has millions and can
  overfit. Folds will differ widely.
- **Noisy labels.** Notebooks 06 and 07 show EMS maps that disagree; a better
  model can score worse against them.
- **The data expire.** The `ems-data` artifact goes at the start of February
  2027; the measurement of step 1 should run before then or the data be copied
  somewhere durable.
- **Estimates.** Every time above rests on an assumed throughput, and two
  model sizes on a secondary source or an inference.

## What this means for Limen

Limen runs no training and no torch in its application, and its flood score
is a **forecast**: a model segmenting the water a satellite already saw is not
an input to it. Even a GO here would reach Limen only as **better observed
truth** for verifying forecasts (more of the flood found, fewer misses
counted as false alarms), produced offline in a notebook and loaded as data,
the way EMS maps are now. Limen changes nothing to adopt this page.

## Verdict

- **Frozen TerraMind on CPU, 40 m chips: GO as a measurement**, at 0 PU and
  0 €, once the one-off download is approved and before the data expire.
- **Fine-tuning on a GPU: NO-GO for now.** Cheap ($3–7 rented, or free), but
  400 noisy chips at a quarter of the model's resolution give it a low prior
  of beating 0.228 across folds, and nothing yet says the embeddings carry the
  signal. Reopen after gate 3.
- **20 m and 10 m imagery: NO-GO for now.** 749 and 2994 PU buy nothing until
  40 m passes.
