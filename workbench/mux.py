"""Stream AV runtime's concatenated frame order on one exact 24 fps clock."""
from fractions import Fraction
import av
import numpy as np
from comfy import model_management as mm

def assemble(paths,audio,target,expected_frames):
    rate=int(audio['sample_rate']);wave=audio['waveform'][0].detach().float().cpu().numpy()
    expected_samples=round(expected_frames/24*rate)
    if wave.shape[-1]<expected_samples:raise ValueError('Merged soundtrack is shorter than the frame timeline')
    wave=np.ascontiguousarray(wave[...,:expected_samples])
    layout={1:'mono',2:'stereo'}.get(wave.shape[0])
    if layout is None:raise ValueError('Unsupported soundtrack channel count')
    count=0
    with av.open(str(target),'w',format='mp4') as output:
        video=None
        sound=output.add_stream('aac',rate=rate,layout=layout)
        for path in paths:
            with av.open(str(path)) as source:
                for frame in source.decode(video=0):
                    mm.throw_exception_if_processing_interrupted()
                    if video is None:
                        video=output.add_stream('libx264',rate=24)
                        video.width=frame.width;video.height=frame.height;video.pix_fmt='yuv420p'
                        video.options={'crf':'19'}
                    # Do not splice packet PTS/DTS (B-frame reorder changes chunk origins).
                    frame=frame.reformat(format='yuv420p');frame.pts=count;frame.time_base=Fraction(1,24)
                    frame.pict_type=av.video.frame.PictureType.NONE
                    for packet in video.encode(frame):output.mux(packet)
                    count+=1
        if count!=expected_frames:raise ValueError(f'Frame timeline mismatch: {count} != {expected_frames}')
        for packet in video.encode():output.mux(packet)
        for begin in range(0,expected_samples,4096):
            frame=av.AudioFrame.from_ndarray(wave[:,begin:begin+4096],format='fltp',layout=layout)
            frame.sample_rate=rate;frame.pts=begin;frame.time_base=Fraction(1,rate)
            for packet in sound.encode(frame):output.mux(packet)
        for packet in sound.encode():output.mux(packet)
    with av.open(str(target)) as source:
        times=[Fraction(f.pts)*f.time_base for f in source.decode(video=0)]
        if len(times)!=expected_frames or any(t!=Fraction(i,24) for i,t in enumerate(times)):
            raise RuntimeError('Exported video is not an exact continuous 24 fps timeline')
    return {'frames':count,'fps':24,'duration':count/24,'audio_samples':expected_samples,'sample_rate':rate,'timestamps_verified':True}
