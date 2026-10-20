#!/usr/bin/env python3
"""Inspect a rendered draft: codecs, duration, per-scene audio and boundary frames.

Needs ffmpeg/ffprobe and numpy (included in optional voice requirements).
This is signal QA, not a claim of human listening or visual approval.
"""
import argparse
import json
import subprocess
import wave
from pathlib import Path
import numpy as np
from presentation import load, media_path


def correlation(reference, actual):
    denominator=float(np.linalg.norm(reference)*np.linalg.norm(actual))
    if not np.isfinite(denominator) or denominator <= 0:
        raise ValueError('Silent, missing or nonfinite reference/rendered audio')
    score=float(np.dot(reference,actual)/denominator)
    if not np.isfinite(score):raise ValueError('Nonfinite audio correlation')
    return score


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('video',type=Path)
    p.add_argument('--props',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--frames',action='store_true')
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    story=load('story.json');props=json.loads(a.props.read_text())
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(a.video)],text=True))
    video=next(s for s in probe['streams'] if s['codec_type']=='video')
    audio=next(s for s in probe['streams'] if s['codec_type']=='audio')
    duration=float(probe['format']['duration'])
    if abs(duration-story['durationSeconds'])>.15:raise ValueError('Rendered duration differs from canonical timeline')
    if video['codec_name']!='h264' or audio['codec_name']!='aac':raise ValueError('Expected H.264/AAC delivery')
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(a.video),'-vn','-ac','1','-ar','24000','-f','f32le','-'])
    decoded=np.frombuffer(raw,dtype='<f4')
    report={'video':a.video.name,'duration_seconds':duration,'width':video['width'],'height':video['height'],'video_codec':video['codec_name'],'audio_codec':audio['codec_name'],'scenes':[],'boundary_frames':[],'limitations':'Gross scene/cue signal integrity and still extraction only. Short low-energy omissions can pass; not listening or visual approval.'}
    public=Path(__file__).resolve().parent/'public'
    for scene in story['scenes']:
        entry=props['narration'][str(scene['number'])]
        with wave.open(str(media_path(public,entry['src'])),'rb') as w:
            if w.getframerate()!=24000 or w.getnchannels()!=1 or w.getsampwidth()!=2:raise ValueError('Expected 24 kHz mono PCM16 narrator')
            expected=np.frombuffer(w.readframes(w.getnframes()),dtype='<i2').astype(np.float32)/32768
        start=round(scene['startSeconds']*24000)
        actual=decoded[start:start+len(expected)]
        if len(actual)!=len(expected):raise ValueError('Missing rendered narration tail')
        # AAC/resampling can quantize an integer scene boundary by one sample.
        # Permit at most two 24 kHz samples (83 microseconds), never a word/frame shift.
        candidates=[]
        for shift in range(-2,3):
            begin=start+shift
            if begin>=0 and begin+len(expected)<=len(decoded):
                candidate=decoded[begin:begin+len(expected)]
                candidates.append((correlation(expected,candidate),shift,candidate))
        corr,sample_shift,actual=max(candidates,key=lambda item:item[0])
        reference_rms=float(np.sqrt(np.mean(expected**2)));actual_rms=float(np.sqrt(np.mean(actual**2)))
        if corr<.97 or not .8<actual_rms/reference_rms<1.2:raise ValueError(f'Scene {scene["number"]} missing, shifted or altered audio: correlation {corr}')
        cue_results=[]
        for cue in props.get('narrationCues',{}).get(str(scene['number']),[]):
            lo=round(cue['startSeconds']*24000);hi=round(cue['endSeconds']*24000)
            x=expected[lo:hi];y=actual[lo:hi]
            score=correlation(x,y)
            if score<.97:raise ValueError(f'Cue audio mismatch: {cue["id"]}')
            cue_results.append({'id':cue['id'],'correlation':score})
        report['scenes'].append({'number':scene['number'],'correlation':corr,'reference_rms':reference_rms,'rendered_rms':actual_rms,'samples':len(expected),'alignment_shift_samples':sample_shift,'cues':cue_results})
        if a.frames:
            times=[max(0,scene['startSeconds']-.2),scene['startSeconds']+.2,scene['startSeconds']+scene['durationSeconds']/2]
            for i,t in enumerate(times):
                name=f'scene-{scene["number"]:02d}-{["before","after","middle"][i]}.jpg'
                subprocess.run(['ffmpeg','-v','error','-y','-ss',str(t),'-i',str(a.video),'-frames:v','1','-q:v','2',str(a.output/name)],check=True)
                report['boundary_frames'].append({'file':name,'seconds':t})
    if a.frames:
        extra=[('ending-hold.jpg',story['durationSeconds']-1),('ending-last.jpg',story['durationSeconds']-1/30)]
        for scene in story['scenes']:
            for index,clip in enumerate(props.get('clips',{}).get(str(scene['number']),[])):
                end=scene['startSeconds']+clip['offsetSeconds']+clip['durationSeconds']
                extra.append((f'media-{scene["number"]:02d}-{index+1:02d}-end.jpg',end-.1))
                if end<scene['startSeconds']+scene['durationSeconds']:
                    extra.append((f'media-{scene["number"]:02d}-{index+1:02d}-next.jpg',end+.1))
        for name,t in extra:
            subprocess.run(['ffmpeg','-v','error','-y','-ss',str(t),'-i',str(a.video),'-frames:v','1','-q:v','2',str(a.output/name)],check=True)
            report['boundary_frames'].append({'file':name,'seconds':t})
    (a.output/'qa.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'video':a.video.name,'duration':duration,'scenes':len(report['scenes']),'min_audio_correlation':min(s['correlation'] for s in report['scenes'])}))

if __name__=='__main__':main()
