"""CPU media inputs for the native T8 node, in the same order as H3 references."""
from fractions import Fraction


def segment_media(project, segment, external=None):
    from comfy_api.latest import InputImpl, Types
    from .media import safe_file
    import numpy as np
    import torch
    from PIL import Image, ImageOps

    images = {}
    videos = {}
    for value in (external or {}).get('ref_images', {}).values():
        images[f'reference_image_{len(images)}'] = value.detach().cpu()
    for value in (external or {}).get('ref_videos', {}).values():
        videos[f'reference_video_{len(videos)}'] = InputImpl.VideoFromComponents(
            Types.VideoComponents(images=value.detach().cpu(), frame_rate=Fraction(24, 1)))
    assets = {a['id']: a for a in (project or {}).get('assets', [])}
    assignments = {r['asset_id']: r for r in segment.get('assignments', [])}
    for record in segment.get('reference_map', []):
        kind = record['kind']
        if kind not in ('image', 'video'):
            continue  # T8 has no raw audio socket; configured SpeechReference is passed separately.
        target = images if kind == 'image' else videos
        if record['ordinal'] != len(target) + 1:
            raise ValueError('T8 参考素材顺序与本段 H3 编号不一致，已停止。')
        asset = assets[record['asset_id']]
        path = safe_file(asset['file'])
        if kind == 'image':
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source).convert('RGB')
                image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                value = torch.from_numpy(np.array(image).astype(np.float32) / 255)[None]
            images[f'reference_image_{len(images)}'] = value
        else:
            ref = assignments[asset['id']]
            source_in = float(ref.get('source_in', 0))
            duration = segment['frames'] / 24
            available = max(0, float(asset.get('duration') or duration) - source_in)
            clip = float(ref['source_out']) - source_in if ref.get('source_out') is not None else min(available, duration)
            remaining = min(clip, duration - ref.get('start_frame', 0) / 24) - 15 * record['part']
            videos[f'reference_video_{len(videos)}'] = InputImpl.VideoFromFile(
                str(path), start_time=source_in + 15 * record['part'], duration=min(15, remaining))
    return {'reference_images': images or None, 'reference_videos': videos or None}
