# TerraMind Tiny, frozen, on the Italian floods: results

Measured on 26 December 2026 with the [protocol](terramind-frozen-protocol.md) committed before any
score. **Verdict: NO-GO.** The pretrained model does not find more flood than the simple radar
threshold without adding false alarms. This is a measurement on floods that already happened, not a
forecast.

## Independent labels, leave one activation out

148.9 km² of flood; 22.1 km² without EMSR664.

| Method | CSI | POD | FAR | false km² | CSI without EMSR664 | FAR without EMSR664 |
|---|---|---|---|---|---|---|
| **A** threshold, not dark before, minimum size | **0.228** | 0.309 | **0.535** | 52.8 | 0.215 | 0.245 |
| **B** radar features, no model | 0.210 | 0.463 | 0.722 | 178.9 | **0.228** | 0.257 |
| **C** B plus TerraMind, `S1GRD` input (primary) | 0.225 | 0.451 | 0.689 | 148.8 | 0.198 | 0.300 |
| **C** with `S1RTC` input | 0.214 | 0.451 | 0.711 | 165.4 | 0.190 | 0.225 |
| D TerraMind alone, `S1GRD` input | 0.187 | 0.443 | 0.756 | 204.1 | 0.149 | 0.499 |
| D with `S1RTC` input | 0.193 | 0.360 | 0.707 | 129.5 | 0.160 | 0.592 |

A gives the same CSI, POD and FAR as notebook 07.

## The four conditions, C against A

| Condition | `S1GRD` | `S1RTC` |
|---|---|---|
| CSI at least 0.05 higher | no (−0.003) | no (−0.014) |
| FAR not higher | no | no |
| better in at least half of the activations | no | no |
| still so without EMSR664 | no | no |

The two inputs agree, so the unit question does not change the verdict.

## CSI by activation, independent labels

| Activation | A | B | C (`S1GRD`) | C (`S1RTC`) |
|---|---|---|---|---|
| EMSR664 | 0.230 | 0.209 | 0.228 | 0.216 |
| EMSR705 | 0.159 | 0.133 | 0.090 | 0.078 |
| EMSR762 | 0.268 | 0.326 | 0.303 | 0.303 |
| EMSR795 | 0.182 | 0.026 | 0.000 | 0.000 |
| EMSR800 | 0.035 | 0.014 | 0.000 | 0.000 |
| EMSR843 | 0.098 | 0.056 | 0.000 | 0.000 |

## Cost

The 16-tile smoke test took 4.1 s and 1.15 GiB, under the limits of 15 minutes and 2 GiB. All 245
tiles, one at a time on CPU, took 8 s per input; scoring took 13 s and 1.8 GiB. No GPU, no
processing unit, no money.

## What this does not say

- It says nothing about fine-tuning, nor about 10 m images, the resolution the model was trained on.
  Ours are 40 m, and neither of its two radar products.
- Only one linear probe was tried. A different head could do better, but trying heads until
  one wins on these eight activations would prove nothing.
- EMSR664 holds about 85 % of the independent flood.

## Run it again

```bash
python -m benchmarks.terramind embed DATA CACHE WEIGHTS --modality S1GRD
python -m benchmarks.terramind score DATA CACHE --modality S1GRD
```

`DATA` is the `ems-data` artifact of the notebooks, `WEIGHTS` the file named in the protocol, and
the environment needs `terratorch==1.2.17`. Neither is a dependency of this library.

Contains modified Copernicus Sentinel data and Copernicus Emergency Management Service
information, © European Union.
