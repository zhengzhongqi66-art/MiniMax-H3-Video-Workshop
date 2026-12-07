"""Per-segment timings, bounded external previews and H3 model bookkeeping."""
from contextlib import contextmanager
import copy
import logging
import time

import comfy.model_management as mm
from comfy.patcher_extension import WrappersMP

log = logging.getLogger(__name__)


def evict_dead_h3_models():
    """Remove dead patcher slots while keeping every live model registered."""
    slots = mm.current_loaded_models
    removed = 0
    for index in range(len(slots) - 1, -1, -1):
        slot = slots[index]
        try:
            if not slot.is_dead():
                continue
            model = slot.real_model()
            if type(model).__name__ != 'MiniMaxH3':
                continue
            # A dead slot has no patcher for ComfyUI to unload. The shared
            # module remains owned by the graph's live MODEL input.
            slots.pop(index)
            removed += 1
        except (AttributeError, TypeError):
            continue
    if removed:
        log.info('MiniMax H3 视频工坊 removed %d dead H3 model registration(s)', removed)
    return removed


class SegmentMonitor:
    def __init__(self, index, total, selflift, notify):
        self.index = index
        self.total = total
        self.selflift = selflift
        self.notify = notify
        self.timings = []
        self.sample_calls = 0
        self.low_finished = None

    def update(self, label):
        self.notify(f'片段 {self.index}/{self.total}：{label}')

    @contextmanager
    def stage(self, name, label):
        self.update(label)
        started = time.perf_counter()
        status = 'failed'
        try:
            yield
            status = 'complete'
        finally:
            elapsed = time.perf_counter() - started
            self.timings.append({'stage': name, 'seconds': round(elapsed, 3), 'status': status})
            log.info('MiniMax H3 视频工坊 segment %d/%d %s %.3fs (%s)',
                     self.index, self.total, name, elapsed, status)

    def sample(self, executor, noise, latent_image, sampler, sigmas, denoise_mask,
               callback, disable_pbar, seed, latent_shapes):
        self.sample_calls += 1
        phase = '采样'
        name = 'sample'
        if self.selflift:
            phase = '低清采样' if self.sample_calls == 1 else '高清采样'
            name = 'sample_low' if self.sample_calls == 1 else 'sample_high'
            if self.sample_calls == 2 and self.low_finished is not None:
                self.timings.append({'stage': 'lift',
                                     'seconds': round(time.perf_counter() - self.low_finished, 3),
                                     'status': 'complete'})

        def on_step(step, x0, x, total):
            if callback is not None:
                callback(step, x0, x, total)
            self.update(f'{phase} {step + 1}/{total}')

        evict_dead_h3_models()
        with self.stage(name, phase):
            result = executor(noise, latent_image, sampler, sigmas, denoise_mask,
                              on_step, disable_pbar, seed, latent_shapes=latent_shapes)
        if self.selflift and self.sample_calls == 1:
            self.low_finished = time.perf_counter()
            self.update('Latent 放大与高清准备')
        return result


def prepare_preview_model(model, monitor):
    """Clone preview settings for this run without editing the upstream node."""
    if not callable(getattr(model, 'add_wrapper_with_key', None)):
        return model
    prepared = model.clone()
    # ModelPatcher.clone copies the wrapper lists, but shares wrapper objects.
    # Only the known KJ preview wrapper is copied and bounded here.
    wrappers = prepared.wrappers.get(WrappersMP.OUTER_SAMPLE, {})
    if 'kj_preview_override' in wrappers:
        previews = []
        for wrapper in wrappers['kj_preview_override']:
            preview = copy.copy(wrapper)
            preview.preview_frames = min(int(preview.preview_frames), 16)
            preview.max_resolution = min(int(preview.max_resolution), 512)
            preview.preview_fps = min(int(preview.preview_fps), 12)
            preview.frames = []
            previews.append(preview)
        wrappers['kj_preview_override'] = previews
    prepared.add_wrapper_with_key(WrappersMP.OUTER_SAMPLE, 'h3_workshop_progress', monitor.sample)
    return prepared
