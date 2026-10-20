#!/usr/bin/env python3
"""Add an optional selectable English subtitle track without re-encoding."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from presentation import HERE, load, validate_cues, validate_cue_source
from edit_content import captions


def stream_hash(path,stream):
    return subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-map',stream,'-c','copy','-f','hash','-hash','sha256','-'],text=True).strip()


def verify_receipt(source,receipt):
    digest=hashlib.sha256(source.read_bytes()).hexdigest()
    if not any(r.get('filename')==source.name and r.get('sha256')==digest for r in receipt.get('renders',[])):
        raise ValueError('Film does not match the supplied render receipt')
    for name in ['data/story.json','data/narration-cues.json']:
        if receipt.get('source_sha256',{}).get(name)!=hashlib.sha256((HERE/name).read_bytes()).hexdigest():
            raise ValueError('Film receipt uses different story/cues; render current inputs before attaching captions')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--video',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--receipt',type=Path,required=True,help='Matching render-manifest.local.json from the current story/cues')
    a=p.parse_args();source=a.video.resolve();output=a.output.resolve()
    if not source.is_file() or source==output or output.exists() or output.with_suffix('.receipt.json').exists():
        raise ValueError('Use an existing local input and a distinct, new output file')
    if output.suffix.lower()!='.mp4':raise ValueError('Output must be MP4')
    story=load('story.json');manifest=load('narration-cues.json');validate_cues(story,manifest);validate_cue_source(manifest)
    verify_receipt(source,json.loads(a.receipt.read_text()))
    subtitle=HERE/'data/narration.srt'
    if subtitle.read_text()!=captions(story,manifest):
        raise ValueError('Captions are stale; run edit_content.py export-captions')
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(source)],text=True))
    if abs(float(probe['format']['duration'])-story['durationSeconds'])>.15:raise ValueError('Video duration differs from current story')
    for kind,codec in [('video','h264'),('audio','aac')]:
        if next(s for s in probe['streams'] if s['codec_type']==kind)['codec_name']!=codec:raise ValueError('Expected H.264/AAC source')
    before={s:stream_hash(source,s) for s in ['0:v:0','0:a:0']}
    output.parent.mkdir(parents=True,exist_ok=True)
    subprocess.run(['ffmpeg','-v','error','-nostdin','-n','-i',str(source),'-i',str(subtitle),'-map','0:v:0','-map','0:a:0','-map','1:0','-c:v','copy','-c:a','copy','-c:s','mov_text','-metadata:s:s:0','language=eng','-metadata:s:s:0','title=English narration','-disposition:s:0','0','-movflags','+faststart',str(output)],check=True)
    after={s:stream_hash(output,s) for s in before}
    output_probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(output)],text=True))
    subtitles=[s for s in output_probe['streams'] if s['codec_type']=='subtitle']
    if len(subtitles)!=1 or subtitles[0]['codec_name']!='mov_text':raise RuntimeError('Expected one selectable subtitle track')
    if before!=after:raise RuntimeError('Remux changed encoded audio/video streams; do not deliver')
    receipt={'source':source.name,'output':output.name,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'output_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'subtitle_sha256':hashlib.sha256(subtitle.read_bytes()).hexdigest(),'unchanged_stream_hashes':after,'subtitles_default':bool(subtitles[0].get('disposition',{}).get('default')),'limitations':'Player subtitle-track support and initial selection vary; this FFmpeg MP4 muxer may mark the first subtitle default despite disposition=0. Use the uncaptioned film plus SRT for guaranteed no embedded subtitle track.'}
    output.with_suffix('.receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(f'Added selectable English captions without changing encoded video/audio: {output}')


if __name__=='__main__':main()
