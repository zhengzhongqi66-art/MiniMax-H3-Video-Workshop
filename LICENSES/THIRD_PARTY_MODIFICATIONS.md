# Third-party runtime and modifications

The bundled AV runtime is derived from Songssx/ComfyUI-MiniMaxH3-TimelineDirector,
commit 050226d37d25e20d878b47bdf92c8f912afccdaa, under GPL-3.0.
Original copyright, license and SelfLift notices are preserved in LICENSES/
and vendor/av_runtime/selflift_runtime/NOTICE.md.

Modifications in this distribution:

- Use the internal package namespace vendor/av_runtime and a separate public
  node registration to coexist with the upstream plugin.
- Namespace HTTP route prefixes and the upload subdirectory for this fork.
- Extend the video reference-spec helper with an optional explicit
  referenceOrder list. Without it, upstream chronological ordering is retained.
- Add separate project, material, execution, caching and output adapters under
  workbench/, including reference image/video canvas handling.
- Implement the independent segment editor, prompt-mention and atomic-token
  interaction, clipboard scope and composition handling under web/workbench/.
- Retain the upstream audio selection, trimming, zero-mask locking, padding,
  guide placement and AV continuation algorithms.

The editor also draws on the interface behavior of
AIMixer/ComfyUI_MiniMaxH3_Director at
commit e3cdb7508244c2e41cce6467fee34a732c3eddb1 (Apache-2.0).
Source attribution and original license texts are retained in LICENSES/.

The 2D H3 latent resizer adapts the inference network and temporal windows
from LBH-123-AI/Comfyui_Minimax_h3_latent_Upscaler, commit
f34cadb19f10fee7e36091b690cac39b4eb40573 (MIT, see LBH-123-AI-MIT.txt).
The integration adds checkpoint detection, continuation-aware splitting
and ComfyUI model management. No model weights are distributed.
